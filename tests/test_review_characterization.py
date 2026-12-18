"""Characterization tests for the review write path (#1748, T01).

These tests pin the CURRENT, INTENDED behaviour of POST /api/review,
POST /api/review/undo and POST /api/review/requeue before the write path is
refactored into one transaction with retry protection and a persistent Undo.

What is pinned here:
  * each rating on a new / learning / review / relearn card: one review_log row,
    the card fields srs computes, the response shape
  * scheduling golden values (computed with the real fsrs/srs functions) and
    simple ordering invariants
  * sibling burying (preset flags), sibling repulsion
  * leech suspension
  * next_note handling
  * Undo (card fields, review_log row, siblings' buried_until, stacking, 404)
  * conjugation rating saved with a review and reverted by Undo
  * queue behaviour after a review, same-day learning, requeue

KNOWN DEFECTS are strict xfail tests that assert the CORRECT behaviour. When the
refactor fixes a defect its test XPASSes and, being strict, fails the run: that
is the signal to delete the xfail marker.

Isolation: database.core.DB_PATH is patched to a tmp file (NOT database.DB_PATH,
which is only a copy). No network, no AI: the Again-regeneration spawn is stubbed
and the interval fuzz is replaced by the identity function.
"""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import database
import database.core
import fsrs
import lexicon
import routes.review
import routes.utils
import srs

W = fsrs.DEFAULT_WEIGHTS
DR = 0.9
MX = 36500
CATS = ("listening", "reading", "creating")

# Columns Undo restores (see routes/review.py undo_review).
RESTORED_COLS = ("state", "due", "step_index", "interval", "ease", "repetitions",
                 "lapses", "probation", "stability", "difficulty", "last_review")
# Columns compared after a rating.
RATED_COLS = RESTORED_COLS + ("learning_again_count",)
LEECH_COLS = ("is_leech", "leeched_at", "pre_suspend_state")


# ---------------------------------------------------------------------------
# Fixture / helpers
# ---------------------------------------------------------------------------

def _now_iso(minutes: float = 0) -> str:
    return (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")


class Env:
    """A temp database with Root > listening/reading/creating leaf decks and a
    TestClient on an app that only has the review router."""

    def __init__(self, app, client, spawned):
        self.app = app
        self.client = client
        self.spawned = spawned
        self.root = database.get_or_create_deck("Root")
        self.leaf = {c: database.get_or_create_deck(c, parent_id=self.root, category=c)
                     for c in CATS}

    # -- data setup ---------------------------------------------------------
    def add_card(self, word="你好", category="reading", state="new", due=None,
                 lang="zh", **cols) -> int:
        if due is None:
            due = (_now_iso(-1) if state in ("learning", "relearn")
                   else database.anki_today().isoformat())
        wid = database.insert_word({"word_zh": word, "lang": lang, "pinyin": "pin",
                                    "definition": "def"})
        cid = database.insert_card(wid, category, self.leaf[category], state=state, due=due)
        if cols:
            self.set_cols(cid, **cols)
        return cid

    def set_cols(self, cid, **cols):
        conn = database.get_db()
        try:
            conn.execute(
                f"UPDATE cards SET {', '.join(k + '=?' for k in cols)} WHERE id=?",
                (*cols.values(), cid))
            conn.commit()
        finally:
            conn.close()

    def set_deck_bury(self, mode: str):
        conn = database.get_db()
        try:
            conn.execute("UPDATE decks SET bury_quick_mode = ?", (mode,))
            conn.commit()
        finally:
            conn.close()

    def preset_id(self) -> int:
        return database.get_preset_for_deck(self.leaf["reading"])["id"]

    def set_preset(self, **fields):
        database.update_preset(self.preset_id(), fields)

    # -- reads ---------------------------------------------------------------
    def sched(self, cid, cols=RATED_COLS) -> dict:
        conn = database.get_db()
        try:
            row = conn.execute(f"SELECT {', '.join(cols)} FROM cards WHERE id=?",
                               (cid,)).fetchone()
        finally:
            conn.close()
        return dict(row)

    def logs(self, cid=None) -> list[dict]:
        conn = database.get_db()
        try:
            if cid is None:
                rows = conn.execute("SELECT * FROM review_log ORDER BY id").fetchall()
            else:
                rows = conn.execute("SELECT * FROM review_log WHERE card_id=? ORDER BY id",
                                    (cid,)).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    # -- HTTP ----------------------------------------------------------------
    def review(self, cid, rating, **params) -> dict:
        r = self.client.post("/api/review", params={"card_id": cid, "rating": rating, **params})
        assert r.status_code == 200, r.text
        return r.json()

    def undo(self):
        return self.client.post("/api/review/undo")

    def today_card(self, category="reading"):
        r = self.client.get(f"/api/today/{self.leaf[category]}/{category}")
        assert r.status_code == 200, r.text
        return r.json()["card"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "review.db"))
    database.init_db()
    routes.utils.queue_mgr.invalidate()
    routes.review._undo_stack.clear()

    spawned: list[dict] = []
    monkeypatch.setattr(routes.review, "_spawn_again_regen", lambda card: spawned.append(card))
    monkeypatch.setattr(srs, "_fuzz_interval", lambda interval: interval)
    database.set_app_setting("again_regen_enabled", "0")

    app = FastAPI()
    app.include_router(routes.review.router)
    yield Env(app, TestClient(app), spawned)

    routes.utils.queue_mgr.invalidate()
    routes.review._undo_stack.clear()


def _make_card(env: Env, state: str, word: str = "词", category: str = "reading") -> int:
    """A card in `state` with fixed FSRS memory, so expected values are computable."""
    today = database.anki_today()
    if state == "new":
        return env.add_card(word, category, "new")
    if state == "learning":
        return env.add_card(word, category, "learning", step_index=1,
                            stability=2.0, difficulty=5.0)
    if state == "review":
        return env.add_card(word, category, "review", due=today.isoformat(),
                            interval=20, stability=20.0, difficulty=5.0,
                            last_review=(today - timedelta(days=20)).isoformat(),
                            repetitions=5)
    if state == "relearn":
        return env.add_card(word, category, "relearn", step_index=0, interval=5,
                            stability=3.0, difficulty=6.0, lapses=1, repetitions=4,
                            last_review=(today - timedelta(days=5)).isoformat())
    raise AssertionError(state)


def _days(stability: float) -> int:
    return fsrs.next_interval(stability, DR, MX)


def _short(stability: float, rating: int) -> float:
    return fsrs.next_short_term_stability(W, stability, rating)


# init_db() seeds "Anki Default" as the default preset: learning steps
# "11m 10m" and leech_threshold 8 (not the column defaults "1 10" and 3).
FIRST_STEP_MIN = 11
SEEDED_LEECH_THRESHOLD = 8


def _changes(state: str, rating: int, today) -> dict:
    """Fields that differ from the starting card (see _make_card) after `rating`,
    derived from the fsrs functions directly. "due" is ("date", iso) or
    ("in_min", minutes). Fuzz is the identity (fixture)."""
    td = today.isoformat()
    tomorrow = ("date", (today + timedelta(days=1)).isoformat())

    def after(days):
        return ("date", (today + timedelta(days=days)).isoformat())

    if state == "new":
        s, d = fsrs.init_stability(W, rating), fsrs.init_difficulty(W, rating)
        if rating == 1:
            return dict(state="learning", stability=s, difficulty=d,
                        learning_again_count=1, due=("in_min", FIRST_STEP_MIN))
        if rating == 2:
            return dict(state="learning", stability=s, difficulty=d, due=tomorrow)
        if rating == 3:
            return dict(state="learning", step_index=1, stability=s, difficulty=d,
                        due=("in_min", 10))
        ivl = _days(s)
        return dict(state="learning", probation=1, repetitions=1, interval=ivl,
                    stability=s, difficulty=d, last_review=td, due=after(ivl))

    if state == "learning":  # step 1 (last step), S=2.0 D=5.0
        s0, d0 = 2.0, 5.0
        if rating == 1:
            return dict(step_index=0, stability=_short(s0, 1),
                        difficulty=fsrs.next_difficulty(W, d0, 1),
                        learning_again_count=1, due=("in_min", FIRST_STEP_MIN))
        if rating == 2:
            return dict(stability=_short(s0, 2), difficulty=fsrs.next_difficulty(W, d0, 2),
                        due=tomorrow)
        if rating == 3:
            ivl = _days(s0)
            return dict(probation=1, step_index=0, repetitions=1, interval=ivl,
                        last_review=td, due=after(ivl))
        s = _short(s0, 4)
        ivl = _days(s)
        return dict(probation=1, step_index=0, repetitions=1, interval=ivl,
                    stability=s, last_review=td, due=after(ivl))

    if state == "review":  # interval 20, S=20 D=5, last review 20 days ago
        s0, d0, el = 20.0, 5.0, 20
        new_s, new_d = fsrs.review_state(W, d0, s0, el, rating)
        if rating == 1:
            return dict(state="relearn", step_index=0, lapses=1,
                        interval=max(1, _days(new_s)), stability=new_s, difficulty=new_d,
                        last_review=td, due=("in_min", 10))
        ivl = max(1, fsrs.review_intervals(W, d0, s0, el, DR, MX)[rating])
        return dict(interval=ivl, repetitions=6, stability=new_s, difficulty=new_d,
                    last_review=td, due=after(ivl))

    if state == "relearn":  # one relearn step, S=3.0 D=6.0, interval 5
        s0, d0 = 3.0, 6.0
        if rating == 1:
            return dict(step_index=0, stability=_short(s0, 1),
                        difficulty=fsrs.next_difficulty(W, d0, 1),
                        learning_again_count=1, due=("in_min", 10))
        if rating == 2:
            return dict(stability=_short(s0, 2), difficulty=fsrs.next_difficulty(W, d0, 2),
                        due=tomorrow)
        if rating == 3:
            ivl = max(1, _days(s0))
            return dict(probation=1, interval=ivl, repetitions=5, last_review=td,
                        due=after(ivl))
        s = _short(s0, 4)
        ivl = max(1, _days(s))
        return dict(probation=1, interval=ivl, repetitions=5, stability=s,
                    last_review=td, due=after(ivl))
    raise AssertionError(state)


def _assert_due(actual: str, spec, t0: datetime, t1: datetime):
    kind, val = spec
    if kind == "date":
        assert actual == val
        return
    assert "T" in actual, f"expected a same-day datetime, got {actual!r}"
    dt = datetime.fromisoformat(actual)
    slack = timedelta(seconds=3)
    assert t0 + timedelta(minutes=val) - slack <= dt <= t1 + timedelta(minutes=val) + slack


# ---------------------------------------------------------------------------
# 1. Every rating on every starting state
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("state", ["new", "learning", "review", "relearn"])
@pytest.mark.parametrize("rating", [1, 2, 3, 4])
def test_rating_updates_card_logs_once_and_returns_shape(env, state, rating):
    cid = _make_card(env, state)
    before = env.sched(cid)
    today = database.anki_today()
    changes = _changes(state, rating, today)
    due_spec = changes.pop("due")

    t0 = datetime.now()
    resp = env.review(cid, rating, duration_ms=777, user_response="typed")
    t1 = datetime.now()

    after = env.sched(cid)
    expected = {**before, **changes}
    for col in RATED_COLS:
        if col == "due":
            continue
        if col in ("stability", "difficulty"):
            assert after[col] == pytest.approx(expected[col], rel=1e-9), col
        else:
            assert after[col] == expected[col], col
    _assert_due(after["due"], due_spec, t0, t1)

    logs = env.logs(cid)
    assert len(logs) == 1
    assert logs[0]["rating"] == rating
    assert logs[0]["state"] == state
    assert logs[0]["last_interval"] == before["interval"]
    assert logs[0]["duration_ms"] == 777
    assert logs[0]["user_response"] == "typed"

    assert {"next_card", "counts", "transition", "conj"} <= set(resp)
    assert {"new", "learning", "review", "by_cat"} <= set(resp["counts"])
    assert resp["conj"] is None
    to_state = expected["state"]
    tr = resp["transition"]
    assert tr["from"] == state and tr["to"] == to_state
    assert tr["changed"] == (state != to_state)
    assert tr["leech"] is False
    assert tr["learned"] == (to_state == "review" and expected["interval"] >= 4)


def test_rating_response_next_card_is_a_full_card_with_buttons(env):
    env.add_card("甲", "reading", "new")
    env.add_card("乙", "reading", "new")
    first = env.today_card()
    resp = env.review(first["id"], 3)
    nxt = resp["next_card"]
    assert nxt is not None and nxt["id"] != first["id"]
    assert set(nxt["intervals"]) == {"1", "2", "3", "4"}
    assert "fsrs" in nxt


def test_again_triggers_regeneration_only_when_switch_is_on(env):
    cid = env.add_card("再", "reading", "new")
    env.review(cid, 1)
    assert env.spawned == []  # switch off (fixture default)

    database.set_app_setting("again_regen_enabled", "1")
    env.review(cid, 3)
    assert env.spawned == []  # only Again regenerates
    env.review(cid, 1)
    assert [c["id"] for c in env.spawned] == [cid]


# ---------------------------------------------------------------------------
# 2. Scheduling golden values and invariants
# ---------------------------------------------------------------------------

def test_golden_initial_stability_and_intervals_at_90_percent_retention():
    # FSRS-5 default weights: initial stability per rating is w[0..3];
    # at R=0.9 the interval equals the (rounded, >=1) stability.
    assert [fsrs.init_stability(W, r) for r in (1, 2, 3, 4)] == W[:4]
    assert fsrs.next_interval(W[0], DR, MX) == 1
    assert fsrs.next_interval(W[1], DR, MX) == 1
    assert fsrs.next_interval(W[2], DR, MX) == 3
    assert fsrs.next_interval(W[3], DR, MX) == 16


def test_golden_new_card_easy_graduates_with_16_day_interval(env):
    cid = env.add_card("易", "reading", "new")
    env.review(cid, 4)
    row = env.sched(cid)
    assert row["interval"] == 16
    assert row["stability"] == pytest.approx(W[3])
    assert row["due"] == (database.anki_today() + timedelta(days=16)).isoformat()


def test_golden_preview_labels_for_new_card():
    card = {"state": "new", "step_index": 0, "interval": 0, "ease": 2.5,
            "learning_steps": "1 10", "relearning_steps": "10", "minimum_interval": 1,
            "graduating_interval": 1, "easy_interval": 4}
    assert srs.preview_intervals(card) == {1: "1m", 2: "1d", 3: "10m", 4: "16d"}


def test_golden_preview_and_explain_for_review_card_match_fsrs():
    today = database.anki_today()
    card = {"state": "review", "step_index": 0, "interval": 20, "ease": 2.5,
            "learning_steps": "1 10", "relearning_steps": "10", "minimum_interval": 1,
            "stability": 20.0, "difficulty": 5.0,
            "last_review": (today - timedelta(days=20)).isoformat()}
    ivs = fsrs.review_intervals(W, 5.0, 20.0, 20, DR, MX)
    assert srs.preview_intervals(card) == {
        1: "10m", 2: srs._fmt_day(ivs[2]), 3: srs._fmt_day(ivs[3]), 4: srs._fmt_day(ivs[4])}

    info = srs.explain_card(card)
    assert info["elapsed_days"] == 20
    assert info["retrievability"] == pytest.approx(fsrs.retrievability(20, 20.0))
    for r in (1, 2, 3, 4):
        new_s, new_d = fsrs.review_state(W, 5.0, 20.0, 20, r)
        entry = info["ratings"][str(r)]
        assert entry["stability"] == round(new_s, 2)
        assert entry["difficulty"] == round(new_d, 2)
    # Again <= Hard <= Good <= Easy; Hard <= Good < Easy is enforced by fsrs
    ivl = [info["ratings"][str(r)]["interval"] for r in (1, 2, 3, 4)]
    assert ivl[0] <= ivl[1] <= ivl[2] < ivl[3]


def test_review_card_stored_intervals_are_ordered_by_rating(env):
    stored = {}
    for rating in (1, 2, 3, 4):
        cid = _make_card(env, "review", word=f"序{rating}")
        env.review(cid, rating)
        stored[rating] = env.sched(cid)["interval"]
    assert stored[1] <= stored[2] <= stored[3] < stored[4]


def test_fuzz_delta_golden_values():
    assert srs._fuzz_delta(1) == 0
    assert srs._fuzz_delta(4) == 1
    assert srs._fuzz_delta(10) == 2
    assert srs._fuzz_delta(20) == 3
    assert srs._fuzz_delta(100) == 5


# ---------------------------------------------------------------------------
# 3. Siblings: burying, repulsion
# ---------------------------------------------------------------------------

def _bury_cases():
    kind = {"new": 0, "review": 1, "learning": 2, "relearn": 2}
    cases = []
    for sib in ("new", "review", "learning", "relearn"):
        cases.append(("all", (0, 0, 0), sib, True))
        cases.append(("none", (1, 1, 1), sib, False))  # custom flags ignored
        for i in range(3):
            flags = tuple(1 if j == i else 0 for j in range(3))
            cases.append(("custom", flags, sib, kind[sib] == i))
    return cases


@pytest.mark.parametrize("mode,flags,sib_state,buried", _bury_cases())
def test_sibling_burying_follows_preset_flags(env, mode, flags, sib_state, buried):
    word = "埋"
    reviewed = env.add_card(word, "reading", "new")
    sib = _make_card(env, sib_state, word=word, category="listening")
    env.set_deck_bury(mode)
    env.set_preset(bury_new_siblings=flags[0], bury_review_siblings=flags[1],
                   bury_interday_siblings=flags[2])

    env.review(reviewed, 3)

    today = database.anki_today().isoformat()
    got = env.sched(sib, ("buried_until",))["buried_until"]
    assert got == (today if buried else None)
    assert env.sched(reviewed, ("buried_until",))["buried_until"] is None


def test_repulsion_pushes_too_close_review_sibling_only(env):
    env.set_deck_bury("none")
    today = database.anki_today()
    reviewed = _make_card(env, "review", word="斥")
    near = env.add_card("斥", "listening", "review", due=(today + timedelta(days=1)).isoformat(),
                        interval=5)
    far_due = (today + timedelta(days=60)).isoformat()
    far = env.add_card("斥", "creating", "review", due=far_due, interval=60)

    env.review(reviewed, 3)

    ivl = env.sched(reviewed, ("interval",))["interval"]
    assert ivl > 3  # repulsion only applies above sibling_separation (default 3)
    eff = max(3, int(ivl * 0.2))
    assert env.sched(near, ("due",))["due"] == (today + timedelta(days=eff)).isoformat()
    assert env.sched(far, ("due",))["due"] == far_due


def test_repulsion_does_not_touch_learning_or_relearn_siblings(env):
    env.set_deck_bury("none")
    today = database.anki_today()
    reviewed = _make_card(env, "review", word="学")
    tomorrow = (today + timedelta(days=1)).isoformat()
    learning = env.add_card("学", "listening", "learning", due=tomorrow, step_index=0)
    relearn = env.add_card("学", "creating", "relearn", due=tomorrow, step_index=0)

    env.review(reviewed, 3)

    assert env.sched(learning, ("due",))["due"] == tomorrow
    assert env.sched(relearn, ("due",))["due"] == tomorrow


def test_repulsion_inactive_while_interval_is_within_separation(env):
    env.set_deck_bury("none")
    today = database.anki_today()
    tomorrow = (today + timedelta(days=1)).isoformat()
    reviewed = env.add_card("早", "reading", "new")
    sib = env.add_card("早", "listening", "review", due=tomorrow, interval=5)

    env.review(reviewed, 3)  # new -> learning, interval 0

    assert env.sched(sib, ("due",))["due"] == tomorrow


# ---------------------------------------------------------------------------
# 4. Leech suspension
# ---------------------------------------------------------------------------

def test_repeated_again_in_learning_suspends_leech(env):
    env.set_preset(learning_leech_threshold=2)
    cid = env.add_card("蛭", "reading", "new")

    first = env.review(cid, 1)
    assert env.sched(cid, ("state", "is_leech"))["state"] == "learning"
    assert first["transition"]["leech"] is False

    second = env.review(cid, 1)
    row = env.sched(cid, ("state", "learning_again_count") + LEECH_COLS)
    assert row["state"] == "suspended"
    assert row["learning_again_count"] == 2
    assert row["is_leech"] == 1
    assert row["leeched_at"] is not None
    assert row["pre_suspend_state"] == "learning"
    assert second["transition"]["leech"] is True
    assert second["transition"]["to"] == "suspended"
    assert second["next_card"] is None
    assert [l["rating"] for l in env.logs(cid)] == [1, 1]


def test_learning_leech_can_be_switched_off(env):
    env.set_preset(learning_leech_threshold=1, enable_learning_leech=0)
    cid = env.add_card("蛭二", "reading", "new")
    env.review(cid, 1)
    env.review(cid, 1)
    row = env.sched(cid, ("state", "is_leech"))
    assert row["state"] == "learning" and row["is_leech"] == 0


def test_review_lapse_over_threshold_suspends_leech(env):
    cid = _make_card(env, "review", word="蛭三")
    env.set_cols(cid, lapses=SEEDED_LEECH_THRESHOLD - 1)

    resp = env.review(cid, 1)

    row = env.sched(cid, ("state", "lapses") + LEECH_COLS)
    assert row["state"] == "suspended" and row["lapses"] == SEEDED_LEECH_THRESHOLD
    assert row["is_leech"] == 1 and row["leeched_at"] is not None
    assert row["pre_suspend_state"] == "review"
    assert resp["transition"]["leech"] is True


# ---------------------------------------------------------------------------
# 5. next_note
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("param,expected", [
    (None, "old note"),     # not sent: leave the note alone
    ("", None),             # empty: clear
    ("fresh note", "fresh note"),
])
def test_next_note_handling(env, param, expected):
    cid = env.add_card("注", "reading", "new", next_note="old note")
    params = {} if param is None else {"next_note": param}
    env.review(cid, 3, **params)
    assert env.sched(cid, ("next_note",))["next_note"] == expected


# ---------------------------------------------------------------------------
# 6. Undo
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("state", ["new", "learning", "review", "relearn"])
@pytest.mark.parametrize("rating", [1, 2, 3, 4])
def test_undo_restores_card_and_removes_exactly_one_log_row(env, state, rating):
    cid = _make_card(env, state)
    other = _make_card(env, "review", word="旁", category="creating")
    env.review(other, 3)  # an unrelated earlier review must survive
    before = env.sched(cid, RESTORED_COLS)
    assert len(env.logs()) == 1

    env.review(cid, rating)
    assert len(env.logs()) == 2
    r = env.undo()
    assert r.status_code == 200, r.text

    assert env.sched(cid, RESTORED_COLS) == before
    assert env.logs(cid) == []
    assert len(env.logs()) == 1
    body = r.json()
    assert body["card"]["id"] == cid and body["card"]["state"] == state
    assert body["stack_size"] == 1
    assert "counts" in body


def test_undo_restores_siblings_buried_until(env):
    word = "埋二"
    reviewed = env.add_card(word, "reading", "new")
    fresh = env.add_card(word, "listening", "new")
    today = database.anki_today().isoformat()
    already = env.add_card(word, "creating", "new", buried_until=today)

    env.review(reviewed, 3)
    assert env.sched(fresh, ("buried_until",))["buried_until"] == today

    assert env.undo().status_code == 200
    assert env.sched(fresh, ("buried_until",))["buried_until"] is None
    assert env.sched(already, ("buried_until",))["buried_until"] == today


def test_several_undos_work_in_reverse_order(env):
    cid = env.add_card("连", "reading", "new")
    snaps = [env.sched(cid, RESTORED_COLS)]
    for rating in (3, 3, 2):
        env.review(cid, rating)
        snaps.append(env.sched(cid, RESTORED_COLS))
    assert len(env.logs(cid)) == 3

    for k in range(3):
        r = env.undo()
        assert r.status_code == 200, r.text
        remaining = 2 - k
        assert env.sched(cid, RESTORED_COLS) == snaps[remaining]
        assert len(env.logs(cid)) == remaining
        assert r.json()["stack_size"] == remaining

    assert env.undo().status_code == 404


def test_undo_with_nothing_to_undo_is_404(env):
    r = env.undo()
    assert r.status_code == 404
    assert "Nothing to undo" in r.json()["detail"]


def test_undo_puts_card_back_in_the_queue(env):
    cid = env.add_card("回", "reading", "new")
    assert env.today_card()["id"] == cid
    env.review(cid, 3)  # learning, due in 10 minutes: not served now
    assert env.today_card() is None
    assert env.undo().status_code == 200
    served = env.today_card()
    assert served is not None and served["id"] == cid and served["state"] == "new"


def test_undo_of_leech_suspension_restores_state(env):
    env.set_preset(learning_leech_threshold=2)
    cid = env.add_card("蛭四", "reading", "learning", learning_again_count=1,
                       step_index=0)
    env.review(cid, 1)
    assert env.sched(cid, ("state",))["state"] == "suspended"
    assert env.undo().status_code == 200
    assert env.sched(cid, ("state",))["state"] == "learning"


# ---------------------------------------------------------------------------
# 7. Conjugation rating saved with a review, reverted by Undo
# ---------------------------------------------------------------------------

def _verb(lemma, rank=10):
    return {"r": rank, "p": "v", "en": lemma}


SMALL_LEXICON = {
    "lemmas": {"hablar": _verb("to speak")},
    "forms": {},
    "verbs": {
        "hablo": [["hablar", "ind_pres", "1s"]],
        "hablas": [["hablar", "ind_pres", "2s"]],
        "habla": [["hablar", "ind_pres", "3s"]],
        "hablamos": [["hablar", "ind_pres", "1p"]],
        "habláis": [["hablar", "ind_pres", "2p"]],
        "hablan": [["hablar", "ind_pres", "3p"]],
        "hablé": [["hablar", "ind_pret", "1s"]],
        "hablaste": [["hablar", "ind_pret", "2s"]],
        "habló": [["hablar", "ind_pret", "3s"]],
        "hablaba": [["hablar", "ind_impf", "1s"], ["hablar", "ind_impf", "3s"]],
        "hablabas": [["hablar", "ind_impf", "2s"]],
    },
}


@pytest.fixture
def small_lex():
    lexicon.inject("es", SMALL_LEXICON)
    yield
    lexicon.clear_cache()


@pytest.mark.parametrize("ok,conj_state", [(1, "review"), (0, "learning")])
def test_conjugation_rating_saved_with_review_and_reverted_by_undo(env, small_lex, ok, conj_state):
    cid = env.add_card("hablar", "reading", "new", lang="es", due=database.anki_today().isoformat())
    story_id = database.create_story(
        database.anki_today().isoformat(), "reading", env.leaf["reading"],
        [{"position": 1, "sentence_zh": "Yo hablo mucho.",
          "word_ids": [database.get_card(cid)["word_id"]],
          "verb_slot": "ind_pres:1s", "grammar_hint": "Presente · 1. Sg."}], lang="es")
    sentence = database.get_story_sentences(story_id)[0]
    before = env.sched(cid, RESTORED_COLS)

    resp = env.review(cid, 3, conj_ok=ok, sentence_id=sentence["id"])

    conj = resp["conj"]
    assert conj["pattern"] == "reg:ind_pres:ar"
    assert conj["mode"] == "recog" and conj["ok"] is bool(ok)
    assert "undo" not in conj
    stats = database.conj_log_stats("es")
    assert stats[("reg:ind_pres:ar", "recog")]["total"] == 1
    assert stats[("reg:ind_pres:ar", "recog")]["correct"] == ok
    assert database.get_conj_state("es", "reg:ind_pres:ar", "recog")["state"] == conj_state
    assert len(env.logs(cid)) == 1

    assert env.undo().status_code == 200
    assert database.conj_log_stats("es") == {}
    assert database.get_conj_state("es", "reg:ind_pres:ar", "recog") is None
    assert env.logs(cid) == []
    assert env.sched(cid, RESTORED_COLS) == before


# ---------------------------------------------------------------------------
# 8. Queue
# ---------------------------------------------------------------------------

def test_next_card_after_a_review_is_a_different_card(env):
    a = env.add_card("一", "reading", "new")
    b = env.add_card("二", "reading", "new")
    first = env.today_card()
    assert first["id"] in (a, b)
    resp = env.review(first["id"], 3)
    assert resp["next_card"] is not None
    assert resp["next_card"]["id"] == (b if first["id"] == a else a)


def test_same_day_learning_card_comes_back_later(env):
    env.add_card("甲", "reading", "new")
    env.add_card("乙", "reading", "new")
    first = env.today_card()["id"]

    # Again: due in about a minute, so the other card is served meanwhile
    resp = env.review(first, 1)
    other = resp["next_card"]["id"]
    assert other != first
    # Easy on the other card graduates it to a future day: nothing is due now
    assert env.review(other, 4)["next_card"] is None

    # A minute later (simulated by moving its due into the past) it is served again
    env.set_cols(first, due=_now_iso(-1))
    served = env.today_card()
    assert served is not None and served["id"] == first


def test_requeue_changes_no_scheduling_field_and_logs_nothing(env):
    env.add_card("甲", "reading", "new")
    env.add_card("乙", "reading", "new")
    first = env.today_card()["id"]
    before = env.sched(first, RATED_COLS + ("buried_until", "next_note") + LEECH_COLS)

    r = env.client.post("/api/review/requeue", params={"card_id": first})
    assert r.status_code == 200, r.text
    body = r.json()

    assert env.sched(first, RATED_COLS + ("buried_until", "next_note") + LEECH_COLS) == before
    assert env.logs() == []
    assert body["next_card"] is not None and body["next_card"]["id"] != first
    assert {"new", "learning", "review", "by_cat"} <= set(body["counts"])
    assert [c["id"] for c in env.spawned] == [first]  # sentence regeneration requested


def test_requeue_unknown_card_is_404(env):
    r = env.client.post("/api/review/requeue", params={"card_id": 99999})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 9. KNOWN DEFECTS (strict xfail: they assert the CORRECT behaviour)
# ---------------------------------------------------------------------------

@pytest.mark.xfail(strict=True, reason=(
    "No retry protection: the identical request submitted twice (a network "
    "retry, a double click) writes two review_log rows and rates the card twice."))
def test_identical_request_twice_writes_one_review_log_row(env):
    cid = env.add_card("重", "reading", "new")
    params = dict(duration_ms=500, user_response="same")
    env.review(cid, 3, **params)
    env.review(cid, 3, **params)
    assert len(env.logs(cid)) == 1


@pytest.mark.xfail(strict=True, reason=(
    "Not atomic: srs.apply_review calls database.update_card and then "
    "database.insert_review in separate commits; a failure in insert_review "
    "leaves the card rescheduled without a review_log row."))
def test_exception_in_insert_review_leaves_card_unchanged(env, monkeypatch):
    cid = env.add_card("断", "reading", "new")
    before = env.sched(cid)

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(database, "insert_review", boom)
    r = TestClient(env.app, raise_server_exceptions=False).post(
        "/api/review", params={"card_id": cid, "rating": 3})
    assert r.status_code >= 500
    assert env.logs(cid) == []
    assert env.sched(cid) == before


@pytest.mark.xfail(strict=True, reason=(
    "Undo does not restore learning_again_count: it is not in the card_before "
    "fields undo_review writes back, so the Again press stays counted."))
def test_undo_restores_learning_again_count(env):
    cid = env.add_card("数", "reading", "new")
    env.review(cid, 1)
    assert env.sched(cid, ("learning_again_count",))["learning_again_count"] == 1
    assert env.undo().status_code == 200
    assert env.sched(cid, ("learning_again_count",))["learning_again_count"] == 0


@pytest.mark.xfail(strict=True, reason=(
    "Undo of a leech suspension restores state but leaves is_leech, leeched_at "
    "and pre_suspend_state set, so the card shows up as a leech."))
def test_undo_of_leech_suspension_clears_leech_markers(env):
    env.set_preset(learning_leech_threshold=2)
    cid = env.add_card("蛭五", "reading", "learning", learning_again_count=1, step_index=0)
    env.review(cid, 1)
    assert env.sched(cid, LEECH_COLS)["is_leech"] == 1
    assert env.undo().status_code == 200
    assert env.sched(cid, LEECH_COLS) == {
        "is_leech": 0, "leeched_at": None, "pre_suspend_state": None}


@pytest.mark.xfail(strict=True, reason=(
    "Undo restores a sibling's buried_until but not its due date, which sibling "
    "repulsion moved during the review."))
def test_undo_restores_sibling_due_moved_by_repulsion(env):
    env.set_deck_bury("none")
    today = database.anki_today()
    original = (today + timedelta(days=1)).isoformat()
    reviewed = _make_card(env, "review", word="斥二")
    sib = env.add_card("斥二", "listening", "review", due=original, interval=5)

    env.review(reviewed, 3)
    assert env.sched(sib, ("due",))["due"] != original  # repulsion pushed it
    assert env.undo().status_code == 200
    assert env.sched(sib, ("due",))["due"] == original


@pytest.mark.xfail(strict=True, reason=(
    "Undo does not restore the previous next_note: the note is written before "
    "the rating and is not part of the undo snapshot."))
def test_undo_restores_previous_next_note(env):
    cid = env.add_card("注二", "reading", "new", next_note="old note")
    env.review(cid, 3, next_note="new note")
    assert env.sched(cid, ("next_note",))["next_note"] == "new note"
    assert env.undo().status_code == 200
    assert env.sched(cid, ("next_note",))["next_note"] == "old note"
