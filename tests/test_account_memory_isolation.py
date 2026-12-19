"""Process memory is keyed by account (#1748, T40). Synthetic data only.

Scenario C: two accounts with identical vocabulary (same deck/card ids in
separate databases) must not share session queues.
Scenario I: background jobs (upload, import, story generation) of two accounts
run side by side; job ids, progress, cancel flags and dedup sets never cross.
"""
import asyncio
import io
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import account_context
import account_state
import ai
import books
import database
import database.core
import database.decks
import importer
import tts
from account_context import Account, NoAccountError
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from routes import books as books_routes
from routes import imports as import_routes
from routes import story as story_routes
from routes import tasks as task_routes
from routes.utils import queue_mgr

DECK = 9001
CARD_IDS = (9001, 9002, 9003)


def _account(tmp_path, name: str) -> Account:
    return Account(
        id=name,
        db_path=str(tmp_path / name / "learning.db"),
        files_root=str(tmp_path / name / "files"),
    )


def _seed_identical_vocabulary(label: str) -> None:
    """Same numeric deck/entry/card ids in every account (identical vocabulary)."""
    conn = database.core.get_db()
    try:
        preset = conn.execute("SELECT MIN(id) FROM deck_presets").fetchone()[0]
        conn.execute(
            "INSERT INTO decks (id, name, preset_id) VALUES (?, ?, ?)",
            (DECK, f"deck-{label}", preset),
        )
        for cid in CARD_IDS:
            conn.execute("INSERT INTO entries (id, word_zh) VALUES (?, ?)",
                         (cid, f"词{cid}"))
            conn.execute(
                "INSERT INTO cards (id, word_id, deck_id, category) "
                "VALUES (?, ?, ?, 'reading')", (cid, cid, DECK))
        conn.commit()
    finally:
        conn.close()


def _build_from_db() -> list[dict]:
    conn = database.core.get_db()
    try:
        rows = conn.execute(
            "SELECT id, state, due FROM cards WHERE deck_id = ? ORDER BY id", (DECK,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _reset_registries() -> None:
    queue_mgr.clear_all()
    database.decks._locked_deck_caches.clear()
    database.core._day_cutoff_by_account.clear()
    for reg in (ai._story_progress, ai._cancelled_keys, ai._story_sources,
                ai._story_log, ai._comma_checked, tts._preload_progress,
                story_routes._generating, story_routes._topup_last,
                story_routes._topup_running, import_routes._import_jobs,
                books_routes._upload_jobs, books_routes._summarize_running,
                task_routes._ad_hoc):
        reg.clear_all()


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    _reset_registries()
    yield
    _reset_registries()


@pytest.fixture
def accts(tmp_path, monkeypatch):
    """Alice and Ben, both initialised with identical vocabulary; multi-user ON."""
    monkeypatch.setenv("MULTI_USER", "1")
    alice, ben = _account(tmp_path, "alice"), _account(tmp_path, "ben")
    for acct in (alice, ben):
        with account_context.use(acct):
            database.core.init_db()
            _seed_identical_vocabulary(acct.id)
    return alice, ben


# ---------------------------------------------------------------------------
# Scoped containers
# ---------------------------------------------------------------------------

def test_scoped_containers_isolate_accounts_and_clear_only_own(accts):
    alice, ben = accts
    d, s = account_state.ScopedDict(), account_state.ScopedSet()
    with account_context.use(alice):
        d["k"] = 1
        s.add("k")
    with account_context.use(ben):
        assert "k" not in d and "k" not in s
        assert d.get("k") is None and len(d) == 0 and len(s) == 0
        d["k"] = 2
        s.add("k")
        d.clear()
        s.clear()
    with account_context.use(alice):
        assert d["k"] == 1 and "k" in s


def test_scoped_containers_fail_closed_without_account(accts):
    d, s = account_state.ScopedDict(), account_state.ScopedSet()
    with pytest.raises(NoAccountError):
        d["k"] = 1
    with pytest.raises(NoAccountError):
        s.add("k")
    with pytest.raises(NoAccountError):
        queue_mgr.invalidate()


def test_scoped_containers_single_user_mode_is_one_plain_scope():
    d, s = account_state.ScopedDict(), account_state.ScopedSet()
    d["a"] = 1
    s.add("a")
    assert dict(d) == {"a": 1} and set(s) == {"a"}
    assert d.setdefault("b", []) == [] and len(d) == 2
    s.update({"x", "y"})
    assert "x" in s and len(s) == 3


# ---------------------------------------------------------------------------
# Scenario C: queues
# ---------------------------------------------------------------------------

KEY = ("deck", DECK, "reading")
TODAY = "2026-12-19"


def test_queues_for_same_deck_id_stay_independent(accts):
    alice, ben = accts
    with account_context.use(alice):
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9001
    with account_context.use(ben):
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9001

    # Alice answers 9001: only her queue advances.
    with account_context.use(alice):
        queue_mgr.after_review(KEY, 9001, {"state": "review", "due": "2999-01-01"})
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9002
    with account_context.use(ben):
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9001
        assert queue_mgr.count_new(KEY) == 3

    # Burying/suspending is "global" only inside one account.
    with account_context.use(alice):
        queue_mgr.discard_everywhere([9002])
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9003
    with account_context.use(ben):
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "") == 9001
        assert queue_mgr.count_new(KEY) == 3

    # soft_requeue of Alice's queue does not touch Ben's.
    with account_context.use(alice):
        assert queue_mgr.soft_requeue(KEY, 9003, "2999-01-01T00:00:00") is True
    with account_context.use(ben):
        assert queue_mgr.soft_requeue(KEY, 9003, "2999-01-01T00:00:00") is True
        assert queue_mgr.get_next(KEY, _build_from_db, TODAY, "2026-12-19T00:00:00") == 9001


def test_invalidate_only_drops_the_current_accounts_queues(accts):
    alice, ben = accts
    builds = {"alice": 0, "ben": 0}

    def counting(name):
        def build():
            builds[name] += 1
            return _build_from_db()
        return build

    with account_context.use(alice):
        queue_mgr.get_next(KEY, counting("alice"), TODAY, "")
    with account_context.use(ben):
        queue_mgr.get_next(KEY, counting("ben"), TODAY, "")
    assert builds == {"alice": 1, "ben": 1}

    with account_context.use(alice):
        queue_mgr.invalidate()
        queue_mgr.get_next(KEY, counting("alice"), TODAY, "")   # rebuilt
    with account_context.use(ben):
        queue_mgr.get_next(KEY, counting("ben"), TODAY, "")     # still cached
    assert builds == {"alice": 2, "ben": 1}


def test_comma_checked_word_ids_are_per_account(accts):
    alice, ben = accts
    with account_context.use(alice):
        ai._comma_checked.update({9001, 9002})
    with account_context.use(ben):
        assert 9001 not in ai._comma_checked
    with account_context.use(alice):
        assert 9001 in ai._comma_checked


# ---------------------------------------------------------------------------
# Threads carry the account
# ---------------------------------------------------------------------------

def test_spawned_thread_opens_the_callers_database(accts):
    alice, ben = accts
    seen = {}

    def work(name):
        conn = database.core.get_db()
        try:
            seen[name] = conn.execute(
                "SELECT name FROM decks WHERE id = ?", (DECK,)).fetchone()["name"]
        finally:
            conn.close()

    with account_context.use(alice):
        t1 = account_context.spawn(work, args=("a",))
    with account_context.use(ben):
        t2 = account_context.spawn(work, args=("b",))
    t1.join()
    t2.join()
    assert seen == {"a": "deck-alice", "b": "deck-ben"}


def test_spawn_without_account_raises_in_multi_user_mode(accts):
    ran = []
    with pytest.raises(NoAccountError):
        account_context.spawn(lambda: ran.append(1))
    time.sleep(0.05)
    assert ran == []


# ---------------------------------------------------------------------------
# Scenario I: background jobs
# ---------------------------------------------------------------------------

def _upload(title: str) -> str:
    upload = UploadFile(file=io.BytesIO(b"epub-bytes"), filename=f"{title}.epub")
    result = asyncio.run(books_routes.upload_book(
        upload, title=title, source_lang=None, char_budget=1000))
    return result["job_id"]


def test_book_upload_jobs_are_account_private(accts, tmp_path, monkeypatch):
    alice, ben = accts
    monkeypatch.setattr(books_routes, "UPLOAD_DIR", str(tmp_path / "uploads"))
    gates = {"Alice-Book": threading.Event(), "Ben-Book": threading.Event()}

    def fake_ingest(path, filename, title=None, **kwargs):
        gates[title].wait(10)
        return {"title": title, "page_count": 3}

    monkeypatch.setattr(books, "ingest_file", fake_ingest)

    with account_context.use(alice):
        alice_job = _upload("Alice-Book")
    with account_context.use(ben):
        ben_job = _upload("Ben-Book")
        # Alice's job id is unknown to Ben: 404, no status leaked.
        with pytest.raises(HTTPException) as err:
            books_routes.upload_progress(alice_job)
        assert err.value.status_code == 404
        assert books_routes.upload_progress(ben_job)["title"] == "Ben-Book"
        assert [t["id"] for t in task_routes._book_tasks()] == [f"book:{ben_job}"]
    with account_context.use(alice):
        with pytest.raises(HTTPException) as err:
            books_routes.upload_progress(ben_job)
        assert err.value.status_code == 404
        assert books_routes.upload_progress(alice_job)["status"] == "running"

    gates["Alice-Book"].set()
    with account_context.use(alice):
        assert _wait_until(
            lambda: books_routes.upload_progress(alice_job)["status"] == "done")
        assert books_routes.upload_progress(alice_job)["summary"]["title"] == "Alice-Book"
    # Ben's job is untouched by Alice finishing.
    with account_context.use(ben):
        assert books_routes.upload_progress(ben_job)["status"] == "running"
    gates["Ben-Book"].set()
    with account_context.use(ben):
        assert _wait_until(
            lambda: books_routes.upload_progress(ben_job)["status"] == "done")


def test_chapter_summarize_dedup_is_per_account(accts):
    alice, ben = accts
    with account_context.use(alice):
        books_routes._summarize_running.add((1, 1))
    with account_context.use(ben):
        assert (1, 1) not in books_routes._summarize_running
    with account_context.use(alice):
        assert (1, 1) in books_routes._summarize_running


def test_import_jobs_are_account_private(accts, monkeypatch):
    alice, ben = accts
    gates = {"alice": threading.Event(), "ben": threading.Event()}

    def fake_import(content, deck_id, **kwargs):
        who = content.strip()
        gates[who].wait(10)
        return {"imported": who}

    monkeypatch.setattr(importer, "import_yaml_content", fake_import)

    def start(who: str) -> str:
        upload = UploadFile(file=io.BytesIO(who.encode()), filename=f"{who}.yaml")
        out = asyncio.run(import_routes.upload_import(
            upload, deck_id=DECK, deck_path=None, deck_name=None,
            resolutions=None, card_configs=None, custom_fields=None))
        return out["job_id"]

    with account_context.use(alice):
        alice_job = start("alice")
    with account_context.use(ben):
        ben_job = start("ben")
        with pytest.raises(HTTPException) as err:
            import_routes.import_progress(alice_job)
        assert err.value.status_code == 404
        assert [t["id"] for t in task_routes._import_tasks()] == [f"import:{ben_job}"]
    with account_context.use(alice):
        with pytest.raises(HTTPException) as err:
            import_routes.import_progress(ben_job)
        assert err.value.status_code == 404
        assert [t["id"] for t in task_routes._import_tasks()] == [f"import:{alice_job}"]

    gates["alice"].set()
    with account_context.use(alice):
        assert _wait_until(
            lambda: import_routes.import_progress(alice_job)["status"] == "done")
        assert import_routes.import_progress(alice_job)["summary"]["imported"] == "alice"
    with account_context.use(ben):
        assert import_routes.import_progress(ben_job)["status"] == "running"
    gates["ben"].set()
    with account_context.use(ben):
        assert _wait_until(
            lambda: import_routes.import_progress(ben_job)["status"] == "done")


def test_story_generation_progress_and_cancel_are_account_private(accts, monkeypatch):
    alice, ben = accts
    key = f"{DECK}/reading/zh"          # identical key in both accounts
    gates = {"alice": threading.Event(), "ben": threading.Event()}
    outcome = {}

    def fake_generate_and_store(deck_id, category, today, cards, **kwargs):
        who = account_context.require().id        # proves the thread has the account
        pkey = kwargs["progress_key"]
        ai.log_progress(pkey, f"log-{who}")
        ai._set_progress(pkey, phase="request", msg=who, percent=40)
        try:
            while not gates[who].wait(0.02):
                ai.raise_if_cancelled(pkey)
        except ai.StoryCancelled:
            outcome[who] = "cancelled"
            return {"cancelled": True}
        outcome[who] = "stored"
        return {"id": 1}

    monkeypatch.setattr(story_routes, "_generate_and_store", fake_generate_and_store)

    def start():
        story_routes._generating.add(key)
        story_routes._start_background_generation(
            DECK, "reading", TODAY, [], topic=None, max_hsk=3, model=None,
            grammar_focus=None, grammar_pct=75, mode="story", chapter_ids=None,
            progress_key=key, lang="zh")

    with account_context.use(alice):
        start()
    with account_context.use(ben):
        start()                                    # same key, no 409-style clash
    for acct in (alice, ben):
        with account_context.use(acct):
            assert _wait_until(
                lambda: ai._story_progress.get(key, {}).get("msg") == acct.id)

    # Each account sees only its own progress, log and generating flag.
    with account_context.use(alice):
        assert ai._story_progress[key]["msg"] == "alice"
        assert ai._story_log[key] == ["log-alice"]
        assert key in story_routes._generating
        assert [t["id"] for t in task_routes._story_tasks()] == [f"story:{key}"]

    # Ben cancelling his run must not cancel Alice's.
    with account_context.use(ben):
        ai.request_cancel(key)
    with account_context.use(alice):
        assert ai.is_cancelled(key) is False
    with account_context.use(ben):
        assert _wait_until(lambda: outcome.get("ben") == "cancelled")
        assert _wait_until(lambda: key not in story_routes._generating)
        assert key not in ai._story_progress       # cancelled run leaves no state
    assert "alice" not in outcome
    with account_context.use(alice):
        assert key in story_routes._generating
        assert ai._story_progress[key]["msg"] == "alice"

    gates["alice"].set()
    with account_context.use(alice):
        assert _wait_until(lambda: key not in story_routes._generating)
        assert _wait_until(lambda: ai._story_progress[key]["phase"] == "done")
    assert outcome["alice"] == "stored"
    with account_context.use(ben):
        assert key not in ai._story_progress


def test_story_sources_and_topup_dedup_are_per_account(accts):
    alice, ben = accts
    with account_context.use(alice):
        ai.set_story_sources("k", [{"id": 1, "kind": "x", "title": "A"}])
        story_routes._topup_running.add("k")
        story_routes._topup_last["k"] = 1.0
    with account_context.use(ben):
        assert "k" not in ai._story_sources
        assert "k" not in story_routes._topup_running
        assert "k" not in story_routes._topup_last
        ai.reset_story_sources("k")                # must not touch Alice's
    with account_context.use(alice):
        assert ai._story_sources["k"][0]["title"] == "A"


def test_preload_progress_and_ad_hoc_tasks_are_per_account(accts):
    alice, ben = accts
    with account_context.use(alice):
        tts._preload_progress["9001/reading/zh"] = {"done": 1, "total": 5}
        task_routes.register("t1", "sentence", "Alice task")
    with account_context.use(ben):
        assert "9001/reading/zh" not in tts._preload_progress
        assert task_routes._ad_hoc_tasks() == []
        task_routes.finish("t1")                   # must not finish Alice's task
    with account_context.use(alice):
        assert [t["id"] for t in task_routes._ad_hoc_tasks()] == ["t1"]
