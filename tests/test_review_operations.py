"""Review transaction, operation ID, stale-card check and persistent Undo
(#1748, T20-T22).

Scenarios (see docs/multi-user-release/PLAN.md):
  E  lost response: the same op_id twice = one review, second answer replayed
  F  fault injection at every write step: nothing is stored
  G  two tabs: a stale card_version is rejected with the current card
  D  two accounts: Alice's Undo never touches Ben's database
plus Undo that survives a restart, walks back, is scoped per client_session and
is refused after a newer review of the same card.

Isolation: database.core.DB_PATH is patched to a tmp file (NOT database.DB_PATH).
No network, no AI.
"""
import json
from datetime import timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import account_context
import database
import database.core
import routes.review
import routes.utils
import srs

CATS = ("listening", "reading", "creating")


# ---------------------------------------------------------------------------
# Fixture / helpers
# ---------------------------------------------------------------------------

def _now_iso(minutes: float = 0) -> str:
    from datetime import datetime
    return (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")


class Env:
    def __init__(self):
        self.app = FastAPI()
        self.app.include_router(routes.review.router)
        self.client = TestClient(self.app)
        self.root = database.get_or_create_deck("Root")
        self.leaf = {c: database.get_or_create_deck(c, parent_id=self.root, category=c)
                     for c in CATS}
        self.spawned: list[dict] = []

    # -- data -----------------------------------------------------------------
    def add_card(self, word="你好", category="reading", state="new", due=None,
                 word_id=None, **cols) -> int:
        if due is None:
            due = (_now_iso(-1) if state in ("learning", "relearn")
                   else database.anki_today().isoformat())
        if word_id is None:
            word_id = database.insert_word({"word_zh": word, "lang": "zh", "pinyin": "pin",
                                            "definition": "def"})
        cid = database.insert_card(word_id, category, self.leaf[category], state=state, due=due)
        if cols:
            self.set_cols(cid, **cols)
        return cid

    def word_id(self, cid) -> int:
        return database.get_card(cid)["word_id"]

    def review_card(self, word="复习", category="reading", **cols) -> int:
        today = database.anki_today()
        base = dict(interval=20, stability=20.0, difficulty=5.0, repetitions=5,
                    last_review=(today - timedelta(days=20)).isoformat())
        base.update(cols)
        return self.add_card(word, category, "review", due=today.isoformat(), **base)

    def set_cols(self, cid, **cols):
        conn = database.get_db()
        try:
            conn.execute(
                f"UPDATE cards SET {', '.join(k + '=?' for k in cols)} WHERE id=?",
                (*cols.values(), cid))
            conn.commit()
        finally:
            conn.close()

    def set_preset(self, **fields):
        pid = database.get_preset_for_deck(self.leaf["reading"])["id"]
        database.update_preset(pid, fields)

    # -- reads ----------------------------------------------------------------
    def table(self, name) -> list[dict]:
        conn = database.get_db()
        try:
            return [dict(r) for r in conn.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall()]
        finally:
            conn.close()

    def state(self, tables=("cards", "review_log", "review_operations",
                            "conj_review_log", "conj_patterns")) -> dict:
        return {t: self.table(t) for t in tables}

    def card(self, cid) -> dict:
        return next(r for r in self.table("cards") if r["id"] == cid)

    def logs(self, cid=None) -> list[dict]:
        return [r for r in self.table("review_log") if cid is None or r["card_id"] == cid]

    def ops(self) -> list[dict]:
        return self.table("review_operations")

    # -- http -----------------------------------------------------------------
    def post(self, cid, rating, **params):
        return self.client.post("/api/review",
                                params={"card_id": cid, "rating": rating, **params})

    def review(self, cid, rating, **params) -> dict:
        r = self.post(cid, rating, **params)
        assert r.status_code == 200, r.text
        return r.json()

    def undo(self, **params):
        return self.client.post("/api/review/undo", params=params)

    def served(self, category="reading") -> dict:
        r = self.client.get(f"/api/today/{self.leaf[category]}/{category}")
        assert r.status_code == 200, r.text
        return r.json()["card"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "ops.db"))
    database.init_db()
    routes.utils.queue_mgr.invalidate()
    monkeypatch.setattr(srs, "_fuzz_interval", lambda interval: interval)
    database.set_app_setting("again_regen_enabled", "0")
    e = Env()
    monkeypatch.setattr(routes.review, "_spawn_again_regen",
                        lambda card: e.spawned.append(card))
    yield e
    routes.utils.queue_mgr.invalidate()


# ---------------------------------------------------------------------------
# E. Lost response: the same op_id twice
# ---------------------------------------------------------------------------

def test_same_op_id_twice_is_one_review_and_the_second_answer_is_replayed(env):
    cid = env.add_card("丢", "reading", "new")
    other = env.add_card("另", "reading", "new")

    first = env.review(cid, 3, op_id="op-lost-0001", client_session="tab1")
    state_after_first = env.state(("cards", "review_log"))
    second = env.review(cid, 3, op_id="op-lost-0001", client_session="tab1")

    assert "replayed" not in first
    assert second["replayed"] is True
    assert len(env.logs(cid)) == 1
    assert env.state(("cards", "review_log")) == state_after_first  # nothing changed
    assert second["transition"] == first["transition"]
    assert len(env.ops()) == 1
    # the retried request gets a usable next card, not the one just rated
    assert second["next_card"] is not None and second["next_card"]["id"] == other
    assert {"new", "learning", "review", "by_cat"} <= set(second["counts"])


def test_replay_keeps_the_conjugation_part_of_the_answer(env):
    cid = env.add_card("丢二", "reading", "new")
    env.add_card("另二", "reading", "new")
    first = env.review(cid, 3, op_id="op-conj-0001")
    again = env.review(cid, 3, op_id="op-conj-0001")
    assert again["conj"] == first["conj"]


def test_same_op_id_with_a_different_rating_is_a_conflict(env):
    cid = env.add_card("冲", "reading", "new")
    env.review(cid, 3, op_id="op-conflict-1")
    r = env.post(cid, 1, op_id="op-conflict-1")
    assert r.status_code == 409
    assert r.json()["detail"] == "op_id_conflict"
    assert len(env.logs(cid)) == 1


def test_same_op_id_for_a_different_card_is_a_conflict(env):
    a = env.add_card("甲", "reading", "new")
    b = env.add_card("乙", "reading", "new")
    env.review(a, 3, op_id="op-conflict-2")
    r = env.post(b, 3, op_id="op-conflict-2")
    assert r.status_code == 409
    assert r.json()["detail"] == "op_id_conflict"
    assert env.logs(b) == []


@pytest.mark.parametrize("bad", ["short", "has space 12345", "x" * 65, "über-länge-1"])
def test_malformed_op_id_is_rejected(env, bad):
    cid = env.add_card("坏", "reading", "new")
    r = env.post(cid, 3, op_id=bad)
    assert r.status_code == 400
    assert env.logs() == []


def test_malformed_client_session_is_rejected(env):
    cid = env.add_card("坏二", "reading", "new")
    assert env.post(cid, 3, client_session="not ok!").status_code == 400
    assert env.undo(client_session="not ok!").status_code == 400
    assert env.logs() == []


def test_unknown_card_is_404_and_stores_nothing(env):
    r = env.post(99999, 3, op_id="op-nocard-001")
    assert r.status_code == 404
    assert env.ops() == []


def test_review_without_op_id_is_still_undoable(env):
    cid = env.add_card("无", "reading", "new")
    before = env.card(cid)
    env.review(cid, 3)
    assert len(env.ops()) == 1
    assert env.undo().status_code == 200
    assert env.card(cid) == before


# ---------------------------------------------------------------------------
# F. Fault injection: a failure at any write step stores nothing
# ---------------------------------------------------------------------------

def _boom(*a, **k):
    raise RuntimeError("injected failure")


def _setup_rich_review(env):
    """A review card with a new sibling: the review writes the card, a log row,
    the note, repulses the sibling's due date and buries it."""
    cid = env.review_card("链", "reading", next_note="old note")
    sib = env.add_card("链", "listening", "new", word_id=env.word_id(cid))
    return cid, sib


@pytest.mark.parametrize("target", [
    "set_card_note",            # note
    "update_card",              # card
    "insert_review",            # log
    "apply_sibling_repulsion",  # siblings
    "bury_siblings",            # bury
    "insert_review_operation",  # the operation row itself
])
def test_failure_at_any_write_step_leaves_the_database_unchanged(env, monkeypatch, target):
    cid, sib = _setup_rich_review(env)
    before = env.state()

    monkeypatch.setattr(database, target, _boom)
    r = TestClient(env.app, raise_server_exceptions=False).post(
        "/api/review",
        params={"card_id": cid, "rating": 3, "next_note": "new note", "op_id": "op-fault-0001"})

    assert r.status_code >= 500
    assert env.state() == before


def test_positive_control_the_rich_review_really_writes_everything(env):
    """Guards the fault-injection test above: without a failure the same request
    changes the card, the log, the note and the sibling."""
    cid, sib = _setup_rich_review(env)
    before = env.state()
    env.review(cid, 3, next_note="new note", op_id="op-fault-0002")
    after = env.state()
    assert after["cards"] != before["cards"]
    assert len(after["review_log"]) == 1 and len(after["review_operations"]) == 1
    assert env.card(cid)["next_note"] == "new note"
    assert env.card(sib)["buried_until"] == database.anki_today().isoformat()
    assert env.card(sib)["due"] != before["cards"][1]["due"]  # repulsion moved it


def test_failure_in_the_conjugation_step_stores_nothing_of_it_but_keeps_the_review(env, monkeypatch):
    cid = env.add_card("共", "reading", "new")
    env.add_card("轭", "reading", "new")

    def failing_record(card_before, ok, sentence_id):
        # partial write first, then the failure: the savepoint must undo the write
        database.add_conj_log("es", "reg:test", "recog", True, "2026-01-01",
                              card_id=card_before["id"])
        raise RuntimeError("conjugation exploded")

    monkeypatch.setattr(routes.review, "_record_conjugation", failing_record)
    resp = env.review(cid, 3, conj_ok=1, sentence_id=1, op_id="op-conjfail-01")

    assert resp["conj"] is None
    assert "conjugation exploded" in resp["conj_error"]
    assert len(env.logs(cid)) == 1                      # the vocabulary review is saved
    assert env.card(cid)["state"] == "learning"
    assert env.table("conj_review_log") == []           # the partial conj write is gone
    assert len(env.ops()) == 1
    # a replay returns the same story
    again = env.review(cid, 3, conj_ok=1, sentence_id=1, op_id="op-conjfail-01")
    assert again["replayed"] is True and "conjugation exploded" in again["conj_error"]


def test_no_queue_update_and_no_regeneration_when_the_transaction_fails(env, monkeypatch):
    env.set_preset(learning_leech_threshold=99)
    database.set_app_setting("again_regen_enabled", "1")
    cid = env.add_card("败", "reading", "new")
    calls = []
    monkeypatch.setattr(routes.utils.queue_mgr, "after_review",
                        lambda *a, **k: calls.append(a))
    monkeypatch.setattr(database, "insert_review", _boom)
    r = TestClient(env.app, raise_server_exceptions=False).post(
        "/api/review", params={"card_id": cid, "rating": 1})
    assert r.status_code >= 500
    assert calls == []
    assert env.spawned == []


def test_regeneration_runs_after_a_committed_again(env):
    database.set_app_setting("again_regen_enabled", "1")
    cid = env.add_card("再", "reading", "new")
    env.review(cid, 1)
    assert [c["id"] for c in env.spawned] == [cid]


# ---------------------------------------------------------------------------
# G. Two tabs: stale card_version
# ---------------------------------------------------------------------------

def test_stale_card_version_is_rejected_with_the_current_card(env):
    cid = env.add_card("旧", "reading", "new")
    env.add_card("新", "reading", "new")
    seen = env.served()
    assert seen["id"] == cid
    version = seen["version"]
    assert version

    # tab A rates the card
    env.review(cid, 3, card_version=version, op_id="op-tab-a-0001")
    log_rows = len(env.logs())
    state = env.state()

    # tab B still holds the old card and rates it too
    r = env.post(cid, 4, card_version=version, op_id="op-tab-b-0001")

    assert r.status_code == 409
    body = r.json()
    assert body["detail"] == "stale_card"
    assert body["card"]["id"] == cid
    assert body["card"]["version"] != version
    assert body["card"]["version"] == database.card_version(database.get_card(cid))
    assert body["card"]["state"] == "learning"
    assert len(env.logs()) == log_rows
    assert env.state() == state  # nothing was written, not even an operation row


def test_retry_of_an_answered_op_is_a_replay_not_stale(env):
    cid = env.add_card("重试", "reading", "new")
    env.add_card("另一个", "reading", "new")
    version = env.served()["version"]
    env.review(cid, 3, card_version=version, op_id="op-retry-9001")
    again = env.post(cid, 3, card_version=version, op_id="op-retry-9001")
    assert again.status_code == 200
    assert again.json()["replayed"] is True
    assert len(env.logs(cid)) == 1


def test_matching_card_version_is_accepted(env):
    cid = env.add_card("对", "reading", "new")
    version = env.served()["version"]
    assert env.post(cid, 3, card_version=version).status_code == 200


def test_without_card_version_there_is_no_check(env):
    cid = env.add_card("无检查", "reading", "new")
    env.review(cid, 3)
    env.review(cid, 3)  # scripts / offline sync: two ratings, no version, no complaint
    assert len(env.logs(cid)) == 2


def test_version_changes_when_the_scheduling_state_changes(env):
    cid = env.add_card("变", "reading", "new")
    v1 = database.card_version(database.get_card(cid))
    assert v1 == database.card_version(database.get_card(cid))  # deterministic
    env.review(cid, 3)
    assert database.card_version(database.get_card(cid)) != v1


def test_every_served_card_carries_a_version(env):
    cid = env.add_card("版", "reading", "new")
    env.add_card("本", "reading", "new")
    env.add_card("三", "creating", "new")

    assert env.served()["version"]
    mixed = env.client.get(f"/api/today-mixed/{env.root}").json()["card"]
    assert mixed["version"]
    unfinished = env.client.get("/api/today-unfinished").json()["card"]
    if unfinished is not None:
        assert unfinished["version"]

    resp = env.review(cid, 3)
    assert resp["next_card"]["version"]

    undone = env.undo().json()
    assert undone["card"]["version"] == database.card_version(database.get_card(cid))

    requeued = env.client.post("/api/review/requeue", params={"card_id": cid})
    assert requeued.status_code == 200
    nxt = requeued.json()["next_card"]
    assert nxt is None or nxt["version"]


# ---------------------------------------------------------------------------
# Persistent Undo
# ---------------------------------------------------------------------------

def test_undo_survives_a_restart(env):
    cid = env.add_card("存", "reading", "new")
    before = env.card(cid)
    env.review(cid, 3, op_id="op-persist-01", client_session="tab1")

    # "Restart": no module state may carry the Undo record
    assert not hasattr(routes.review, "_undo_stack")
    routes.utils.queue_mgr.clear_all()
    fresh = TestClient(env.app)

    r = fresh.post("/api/review/undo", params={"client_session": "tab1"})
    assert r.status_code == 200, r.text
    assert env.card(cid) == before
    assert env.logs(cid) == []
    assert r.json()["stack_size"] == 0


def test_repeated_undo_walks_back_and_reports_the_rest(env):
    a = env.add_card("一", "reading", "new")
    b = env.add_card("二", "reading", "new")
    c = env.add_card("三", "reading", "new")
    start = env.state(("cards", "review_log"))
    for n, cid in enumerate((a, b, c)):
        env.review(cid, 3, op_id=f"op-walk-000{n}")

    order = []
    for expected_left in (2, 1, 0):
        r = env.undo()
        assert r.status_code == 200, r.text
        order.append(r.json()["card"]["id"])
        assert r.json()["stack_size"] == expected_left
    assert order == [c, b, a]
    assert env.state(("cards", "review_log")) == start

    r = env.undo()
    assert r.status_code == 404
    assert "Nothing to undo" in r.json()["detail"]


def test_an_operation_is_undone_only_once(env):
    cid = env.add_card("一次", "reading", "new")
    env.review(cid, 3, op_id="op-once-00001")
    assert env.undo().status_code == 200
    assert env.undo().status_code == 404
    assert [o["undone_at"] is not None for o in env.ops()] == [True]


def test_undo_is_refused_after_a_newer_review_of_the_same_card(env):
    cid = env.add_card("新", "reading", "new")
    env.review(cid, 3, op_id="op-first-0001", client_session="tab1")
    env.review(cid, 3, op_id="op-second-001", client_session="tab2")
    state = env.state(("cards", "review_log"))

    r = env.undo(client_session="tab1")
    assert r.status_code == 409
    assert r.json()["detail"] == "card_changed"
    assert env.state(("cards", "review_log")) == state

    # Review finding D4: the refused operation is closed ('skipped'), so it
    # does not block older Undos of tab1. The newer review can still be undone;
    # tab1's first review then stays (its Undo was refused once, on purpose).
    assert env.undo(client_session="tab2").status_code == 200
    assert env.undo(client_session="tab1").status_code == 404
    assert len(env.logs(cid)) == 1


def test_undo_is_scoped_per_client_session(env):
    a = env.add_card("甲", "reading", "new")
    b = env.add_card("乙", "reading", "new")
    before_a = env.card(a)
    before_b = env.card(b)
    env.review(a, 3, op_id="op-sess-a-001", client_session="tab-a")
    env.review(b, 3, op_id="op-sess-b-001", client_session="tab-b")

    r = env.undo(client_session="tab-a")
    assert r.status_code == 200
    assert r.json()["card"]["id"] == a
    assert r.json()["stack_size"] == 0          # tab-a has nothing left ...
    assert env.card(a) == before_a
    assert env.card(b) != before_b              # ... and tab-b's review is untouched
    assert env.undo(client_session="tab-a").status_code == 404
    assert env.undo(client_session="tab-never").status_code == 404

    assert env.undo(client_session="tab-b").status_code == 200
    assert env.card(b) == before_b


def test_undo_without_a_session_takes_the_newest_of_the_account(env):
    a = env.add_card("甲二", "reading", "new")
    b = env.add_card("乙二", "reading", "new")
    env.review(a, 3, op_id="op-acct-a-0001", client_session="tab-a")
    env.review(b, 3, op_id="op-acct-b-0001", client_session="tab-b")
    r = env.undo()
    assert r.json()["card"]["id"] == b
    assert r.json()["stack_size"] == 1


def test_undo_restores_the_card_completely_including_markers_note_and_siblings(env):
    env.set_preset(learning_leech_threshold=2)
    cid = env.add_card("全", "reading", "learning", step_index=0, learning_again_count=1,
                       next_note="old note")
    sib = env.add_card("全", "listening", "new", word_id=env.word_id(cid))
    before = env.state(("cards", "review_log", "conj_review_log", "conj_patterns"))

    env.review(cid, 1, next_note="new note", op_id="op-full-00001")
    mid = env.card(cid)
    assert mid["state"] == "suspended" and mid["is_leech"] == 1      # leech suspension
    assert mid["learning_again_count"] == 2
    assert mid["next_note"] == "new note"

    assert env.undo().status_code == 200
    assert env.state(("cards", "review_log", "conj_review_log", "conj_patterns")) == before
    after = env.card(cid)
    assert (after["is_leech"], after["leeched_at"], after["pre_suspend_state"]) == (0, None, None)
    assert after["learning_again_count"] == 1 and after["next_note"] == "old note"
    assert env.card(sib)["buried_until"] is None


def test_undo_restores_sibling_due_and_buried_until(env):
    cid = env.review_card("斥", "reading")
    sib = env.add_card("斥", "listening", "new", word_id=env.word_id(cid))
    before = env.card(sib)

    env.review(cid, 3, op_id="op-sib-000001")
    moved = env.card(sib)
    assert moved["due"] != before["due"] and moved["buried_until"] is not None

    assert env.undo().status_code == 200
    assert env.card(sib) == before


def test_undo_leaves_a_sibling_alone_that_was_changed_again_since(env):
    cid = env.review_card("斥三", "reading")
    sib = env.add_card("斥三", "listening", "new", word_id=env.word_id(cid))
    env.review(cid, 3, op_id="op-sib-000002")
    env.set_cols(sib, due="2099-01-01")   # changed by something else after the review

    assert env.undo().status_code == 200
    assert env.card(sib)["due"] == "2099-01-01"
    assert env.card(sib)["buried_until"] is None  # the burying was still undone


def test_undo_of_a_deleted_card_closes_the_operation_instead_of_blocking(env):
    a = env.add_card("留", "reading", "new")
    b = env.add_card("删", "reading", "new")
    env.review(a, 3, op_id="op-del-0000001")
    env.review(b, 3, op_id="op-del-0000002")
    conn = database.get_db()
    conn.execute("DELETE FROM cards WHERE id = ?", (b,))
    conn.commit()
    conn.close()

    r = env.undo()
    assert r.status_code == 409 and r.json()["detail"] == "card_deleted"
    assert env.undo().status_code == 200  # the older operation is reachable again


def test_conj_undo_keeps_the_pattern_when_another_session_rated_it_later(env, monkeypatch):
    import conj_patterns

    def fake_record(card_before, ok, sentence_id):
        return conj_patterns.record("es", "reg:test", "recog", ok, card_id=card_before["id"])

    monkeypatch.setattr(routes.review, "_record_conjugation", fake_record)
    a = env.add_card("变甲", "reading", "new")
    b = env.add_card("变乙", "reading", "new")
    before_a = env.card(a)
    env.review(a, 3, conj_ok=1, sentence_id=1, op_id="op-conj-tab-01", client_session="tab1")
    env.review(b, 1, conj_ok=0, sentence_id=1, op_id="op-conj-tab-02", client_session="tab2")
    state_before = env.table("conj_patterns")
    assert len(env.table("conj_review_log")) == 2 and len(state_before) == 1

    r = env.undo(client_session="tab1")
    assert r.status_code == 200, r.text
    assert env.card(a) == before_a                       # card-level undo still done
    assert env.table("conj_patterns") == state_before    # pattern state untouched
    assert len(env.table("conj_review_log")) == 2        # both log rows kept


def test_undo_after_suspend_is_refused_and_the_card_stays_suspended(env):
    cid = env.add_card("停", "reading", "new")
    env.review(cid, 3, op_id="op-susp-00001")
    database.toggle_card_suspension(cid)
    assert env.card(cid)["state"] == "suspended"

    r = env.undo()
    assert r.status_code == 409 and r.json()["detail"] == "card_changed"
    assert env.card(cid)["state"] == "suspended"
    assert len(env.logs(cid)) == 1


def test_undo_after_reset_card_is_refused_and_the_reset_is_kept(env):
    cid = env.review_card("置", "reading")
    env.review(cid, 3, op_id="op-reset-0001")
    database.reset_card(cid)
    reset = env.card(cid)

    r = env.undo()
    assert r.status_code == 409 and r.json()["detail"] == "card_changed"
    assert env.card(cid) == reset


def test_after_card_changed_the_next_undo_reaches_the_older_operation(env):
    a = env.add_card("旧操作", "reading", "new")
    b = env.add_card("新操作", "reading", "new")
    before_a = env.card(a)
    env.review(a, 3, op_id="op-walk-on-001", client_session="tab1")
    env.review(b, 3, op_id="op-walk-on-002", client_session="tab1")
    database.toggle_card_suspension(b)

    r = env.undo(client_session="tab1")
    assert r.status_code == 409 and r.json()["detail"] == "card_changed"
    ops = {o["op_id"]: o for o in env.ops()}
    assert ops["op-walk-on-002"]["undone_at"] is not None
    assert ops["op-walk-on-002"]["undo_outcome"] == "skipped"

    r = env.undo(client_session="tab1")
    assert r.status_code == 200, r.text
    assert r.json()["card"]["id"] == a
    assert env.card(a) == before_a
    assert env.undo(client_session="tab1").status_code == 404


def test_replay_of_an_undone_op_is_a_409_op_undone(env):
    cid = env.add_card("撤", "reading", "new")
    env.review(cid, 3, op_id="op-undone-001")
    assert env.undo().status_code == 200
    state = env.state()

    r = env.post(cid, 3, op_id="op-undone-001")
    assert r.status_code == 409 and r.json()["detail"] == "op_undone"
    assert env.state() == state


def test_replay_of_a_skipped_op_still_replays(env):
    cid = env.add_card("跳", "reading", "new")
    env.add_card("另跳", "reading", "new")
    env.review(cid, 3, op_id="op-skipped-001")
    database.toggle_card_suspension(cid)
    assert env.undo().status_code == 409                 # closed as 'skipped'
    assert env.ops()[0]["undo_outcome"] == "skipped"

    r = env.post(cid, 3, op_id="op-skipped-001")
    assert r.status_code == 200, r.text
    assert r.json()["replayed"] is True


def test_init_db_adds_undo_outcome_to_an_old_review_operations_table(tmp_path, monkeypatch):
    import sqlite3
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE review_operations (
        op_id TEXT PRIMARY KEY, card_id INTEGER NOT NULL, log_id INTEGER,
        client_session TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')),
        response_json TEXT NOT NULL, undo_json TEXT NOT NULL, undone_at TEXT)""")
    conn.commit()
    conn.close()

    monkeypatch.setattr(database.core, "DB_PATH", path)
    database.init_db()
    database.init_db()  # idempotent

    conn = database.get_db()
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(review_operations)")}
    finally:
        conn.close()
    assert "undo_outcome" in cols


def test_undo_invalidates_the_queue(env):
    cid = env.add_card("队", "reading", "new")
    assert env.served()["id"] == cid
    env.review(cid, 3)
    assert env.served() is None            # learning, due in minutes
    assert env.undo().status_code == 200
    assert env.served()["id"] == cid


# ---------------------------------------------------------------------------
# Purge
# ---------------------------------------------------------------------------

def test_only_the_newest_200_operations_are_kept(env):
    cid = env.add_card("清", "reading", "new")
    for i in range(205):
        database.insert_review_operation(f"op-purge-{i:05d}", cid, None, "tab1",
                                         {"transition": {}}, {"rating": 3})
    ids = [o["op_id"] for o in env.ops()]
    assert len(ids) == 200
    assert "op-purge-00004" not in ids and "op-purge-00005" in ids
    assert "op-purge-00204" in ids
    assert database.MAX_REVIEW_OPERATIONS == 200


def test_a_review_purges_old_operations_too(env, monkeypatch):
    monkeypatch.setattr(database.review_ops, "MAX_REVIEW_OPERATIONS", 3)
    cid = env.add_card("清二", "reading", "new")
    for n in range(5):
        env.review(cid, 3, op_id=f"op-keep-0000{n}")
    assert [o["op_id"] for o in env.ops()] == [f"op-keep-0000{n}" for n in (2, 3, 4)]


# ---------------------------------------------------------------------------
# D. Two accounts: Undo never crosses databases
# ---------------------------------------------------------------------------

def _account(tmp_path, name) -> account_context.Account:
    root = tmp_path / "users" / name
    return account_context.Account(id=name, db_path=str(root / "srs.db"), files_root=str(root))


def _setup_account(acct) -> int:
    """Initialise the account's own database and give it one new card (id 1)."""
    with account_context.use(acct):
        database.init_db()
        root = database.get_or_create_deck("Root")
        leaf = database.get_or_create_deck("reading", parent_id=root, category="reading")
        wid = database.insert_word({"word_zh": "同", "lang": "zh", "pinyin": "p",
                                    "definition": "d"})
        return database.insert_card(wid, "reading", leaf, state="new",
                                    due=database.anki_today().isoformat())


def _card_in(acct, cid) -> dict:
    with account_context.use(acct):
        return database.get_card_row(cid)


def _ops_in(acct) -> list[dict]:
    with account_context.use(acct):
        conn = database.get_db()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM review_operations").fetchall()]
        finally:
            conn.close()


def test_two_accounts_have_separate_operations_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "unused.db"))
    monkeypatch.setattr(srs, "_fuzz_interval", lambda interval: interval)
    monkeypatch.setattr(routes.review, "_spawn_again_regen", lambda card: None)
    alice, ben = _account(tmp_path, "alice"), _account(tmp_path, "ben")
    a_card, b_card = _setup_account(alice), _setup_account(ben)
    assert a_card == b_card == 1                       # the ids collide on purpose
    ben_before = _card_in(ben, b_card)

    with account_context.use(alice):
        resp = routes.review.submit_review(card_id=a_card, rating=3,
                                           op_id="shared-op-0001", client_session="s1")
    assert "replayed" not in resp
    with account_context.use(ben):
        # Ben's database has never seen this op_id: a fresh review, not a replay
        resp = routes.review.submit_review(card_id=b_card, rating=4,
                                           op_id="shared-op-0001", client_session="s1")
    assert "replayed" not in resp
    ben_reviewed = _card_in(ben, b_card)
    assert ben_reviewed != ben_before

    with account_context.use(alice):
        undone = routes.review.undo_review(client_session="s1")
        assert undone["card"]["id"] == a_card and undone["stack_size"] == 0
        with pytest.raises(HTTPException) as nothing:
            routes.review.undo_review(client_session="s1")
        assert nothing.value.status_code == 404

    # Ben's card, review log and operation are exactly as after his own review
    assert _card_in(ben, b_card) == ben_reviewed
    ben_ops = _ops_in(ben)
    assert len(ben_ops) == 1 and ben_ops[0]["undone_at"] is None
    with account_context.use(ben):
        assert database.get_newest_review_log_id(b_card) is not None
    assert [o["undone_at"] is not None for o in _ops_in(alice)] == [True]

    # and Ben's own Undo works on his own data only
    with account_context.use(ben):
        routes.review.undo_review(client_session="s1")
    assert _card_in(ben, b_card) == ben_before
    assert [o["undone_at"] is not None for o in _ops_in(ben)] == [True]


def test_undo_without_an_account_in_multi_user_mode_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "unused.db"))
    monkeypatch.setenv("MULTI_USER", "1")
    with pytest.raises(account_context.NoAccountError):
        routes.review.undo_review()
    with pytest.raises(account_context.NoAccountError):
        routes.review.submit_review(card_id=1, rating=3)


# ---------------------------------------------------------------------------
# Stored undo record is plain JSON
# ---------------------------------------------------------------------------

def test_the_undo_record_is_stored_as_json_with_the_pre_review_card(env):
    cid = env.add_card("存二", "reading", "new", next_note="keep")
    env.review(cid, 3, op_id="op-json-00001", client_session="tab1")
    op = env.ops()[0]
    undo = json.loads(op["undo_json"])
    assert op["card_id"] == cid and op["client_session"] == "tab1"
    assert op["log_id"] == env.logs(cid)[0]["id"]
    assert undo["rating"] == 3
    assert undo["card_row"]["state"] == "new" and undo["card_row"]["next_note"] == "keep"
    assert "transition" in json.loads(op["response_json"])
