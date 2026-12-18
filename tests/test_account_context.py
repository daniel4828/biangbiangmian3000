"""Account context and fail-closed database access (#1748, T10). Synthetic data only."""
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import account_context
import database
import database.core
import database.decks
from account_context import Account, AccountScoped, NoAccountError


def _account(tmp_path, name: str) -> Account:
    return Account(
        id=name,
        db_path=str(tmp_path / name / "learning.db"),
        files_root=str(tmp_path / name / "files"),
    )


def _seed(label: str, with_future_deck: bool = False) -> None:
    """Insert deck/entry/card 9001 (same numeric ids in every account; init_db()
    already uses the low ids)."""
    conn = database.core.get_db()
    try:
        preset = conn.execute("SELECT MIN(id) FROM deck_presets").fetchone()[0]
        conn.execute(
            "INSERT INTO decks (id, name, preset_id) VALUES (9001, ?, ?)", (label, preset)
        )
        conn.execute(
            "INSERT INTO entries (id, word_zh) VALUES (9001, ?)", (f"word-{label}",)
        )
        conn.execute(
            "INSERT INTO cards (id, word_id, deck_id, category) "
            "VALUES (9001, 9001, 9001, 'reading')"
        )
        if with_future_deck:
            conn.execute(
                "INSERT INTO decks (id, name, preset_id) VALUES (9010, 'Daily', ?)",
                (preset,),
            )
            conn.execute(
                "INSERT INTO decks (id, name, parent_id, preset_id) "
                "VALUES (9011, '2999-01-01', 9010, ?)",
                (preset,),
            )
        conn.commit()
    finally:
        conn.close()


def _deck_name() -> str:
    conn = database.core.get_db()
    try:
        return conn.execute("SELECT name FROM decks WHERE id = 9001").fetchone()["name"]
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    database.decks._locked_deck_caches.clear()
    database.core._day_cutoff_by_account.clear()
    yield
    database.decks._locked_deck_caches.clear()
    database.core._day_cutoff_by_account.clear()


@pytest.fixture
def accts(tmp_path, monkeypatch):
    """Two initialised accounts with the same numeric ids; multi-user mode ON."""
    monkeypatch.setenv("MULTI_USER", "1")
    a, b = _account(tmp_path, "a"), _account(tmp_path, "b")
    for acct in (a, b):
        with account_context.use(acct):
            database.core.init_db()
    with account_context.use(a):
        _seed("deck-a", with_future_deck=True)
    with account_context.use(b):
        _seed("deck-b")
    return a, b


# ---------------------------------------------------------------------------
# Isolation
# ---------------------------------------------------------------------------

def test_two_accounts_same_ids_do_not_cross(accts):
    a, b = accts
    with account_context.use(a):
        assert _deck_name() == "deck-a"
        conn = database.core.get_db()
        conn.execute("UPDATE cards SET lapses = 5 WHERE id = 9001")
        conn.commit()
        conn.close()
    with account_context.use(b):
        assert _deck_name() == "deck-b"
        conn = database.core.get_db()
        assert conn.execute("SELECT lapses FROM cards WHERE id = 9001").fetchone()[0] == 0
        conn.close()


def test_get_db_without_account_raises_and_does_not_open_db_path(
        tmp_path, monkeypatch):
    fallback = tmp_path / "owner.db"
    monkeypatch.setattr(database.core, "DB_PATH", str(fallback))
    monkeypatch.setenv("MULTI_USER", "1")
    with pytest.raises(NoAccountError):
        database.core.get_db()
    with pytest.raises(NoAccountError):
        database.core.current_db_path()
    assert not fallback.exists()


def test_single_user_mode_honours_monkeypatched_db_path(tmp_path, monkeypatch):
    path = tmp_path / "single.db"
    monkeypatch.setattr(database.core, "DB_PATH", str(path))
    conn = database.core.get_db()
    try:
        files = [r[2] for r in conn.execute("PRAGMA database_list")]
    finally:
        conn.close()
    assert os.path.realpath(files[0]) == os.path.realpath(str(path))
    assert database.core.current_db_path() == str(path)


def test_busy_timeout_and_row_factory(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "t.db"))
    conn = database.core.get_db()
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("SELECT 1 AS x").fetchone()["x"] == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# use() semantics
# ---------------------------------------------------------------------------

def test_nested_use_and_reset_after_exception(tmp_path):
    a, b = _account(tmp_path, "a"), _account(tmp_path, "b")
    assert account_context.current() is None
    with account_context.use(a):
        assert account_context.current() is a
        with account_context.use(b):
            assert account_context.current() is b
        assert account_context.current() is a
        with pytest.raises(ValueError):
            with account_context.use(b):
                raise ValueError("boom")
        assert account_context.current() is a
    assert account_context.current() is None


def test_use_none_clears_and_fails_closed(accts):
    a, _ = accts
    with account_context.use(a):
        assert _deck_name() == "deck-a"
        with account_context.use(None):
            with pytest.raises(NoAccountError):
                database.core.get_db()
            with pytest.raises(NoAccountError):
                account_context.require()
        assert _deck_name() == "deck-a"


def test_multi_user_enabled_reads_env_at_call_time(monkeypatch):
    for value, expected in (("1", True), ("true", True), ("yes", True),
                            ("0", False), ("", False), ("no", False)):
        monkeypatch.setenv("MULTI_USER", value)
        assert account_context.multi_user_enabled() is expected
    monkeypatch.delenv("MULTI_USER")
    assert account_context.multi_user_enabled() is False


# ---------------------------------------------------------------------------
# Threads
# ---------------------------------------------------------------------------

def test_spawn_and_submit_carry_account_plain_thread_fails_closed(accts):
    a, _ = accts
    results = {}

    def work(key):
        try:
            results[key] = _deck_name()
        except Exception as e:  # noqa: BLE001 - recorded for the assertion
            results[key] = e

    with account_context.use(a):
        t = account_context.spawn(work, args=("spawn",))
        t.join()
        with ThreadPoolExecutor(max_workers=1) as ex:
            account_context.submit(ex, work, "submit").result()
        plain = threading.Thread(target=work, args=("plain",))
        plain.start()
        plain.join()

    assert results["spawn"] == "deck-a"
    assert results["submit"] == "deck-a"
    assert isinstance(results["plain"], NoAccountError)


def test_spawn_without_account_raises_in_caller(accts):
    ran = []
    with pytest.raises(NoAccountError):
        account_context.spawn(lambda: ran.append(1))
    with ThreadPoolExecutor(max_workers=1) as ex:
        with pytest.raises(NoAccountError):
            account_context.submit(ex, lambda: ran.append(2))
    time.sleep(0.05)
    assert ran == []


def test_spawn_works_without_account_in_single_user_mode():
    ran = []
    account_context.spawn(lambda: ran.append(1)).join()
    assert ran == [1]


def test_concurrent_threads_see_only_their_own_data(accts):
    a, b = accts
    barrier = threading.Barrier(2)
    seen = {}

    def work(key):
        barrier.wait(timeout=5)
        names = set()
        for _ in range(50):
            names.add(_deck_name())
        seen[key] = names

    threads = []
    for acct in (a, b):
        with account_context.use(acct):
            threads.append(account_context.spawn(work, args=(acct.id,)))
    for t in threads:
        t.join(timeout=10)
    assert seen == {"a": {"deck-a"}, "b": {"deck-b"}}


# ---------------------------------------------------------------------------
# AccountScoped
# ---------------------------------------------------------------------------

def test_account_scoped_isolation(tmp_path):
    a, b = _account(tmp_path, "a"), _account(tmp_path, "b")
    scoped = AccountScoped(lambda: object())
    with account_context.use(a):
        inst_a = scoped.get()
        assert scoped.get() is inst_a
    with account_context.use(b):
        assert scoped.get() is not inst_a
    assert scoped.peek("a") is inst_a
    scoped.drop("a")
    assert scoped.peek("a") is None
    assert scoped.peek("b") is not None
    # single-user scope without an account
    assert scoped.get() is scoped.get()
    scoped.clear_all()
    assert scoped.peek("b") is None


def test_account_scoped_fails_closed_in_multi_user_mode(monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    with pytest.raises(NoAccountError):
        AccountScoped(lambda: 1).get()
    with pytest.raises(NoAccountError):
        account_context.scope_key()


def test_account_scoped_concurrent_creation_makes_one_instance(tmp_path):
    a = _account(tmp_path, "a")
    created = []

    def factory():
        time.sleep(0.02)
        created.append(1)
        return object()

    scoped = AccountScoped(factory)
    barrier = threading.Barrier(8)
    got = []

    def work():
        barrier.wait(timeout=5)
        got.append(scoped.get())

    with account_context.use(a):
        threads = [account_context.spawn(work) for _ in range(8)]
    for t in threads:
        t.join(timeout=10)
    assert len(created) == 1
    assert len(got) == 8 and all(g is got[0] for g in got)


# ---------------------------------------------------------------------------
# Per-account caches
# ---------------------------------------------------------------------------

def test_day_cutoff_per_account(accts):
    a, b = accts
    for acct, hour in ((a, 3), (b, 7)):
        with account_context.use(acct):
            conn = database.core.get_db()
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) "
                "VALUES ('day_cutoff_hour', ?)", (str(hour),)
            )
            conn.commit()
            conn.close()
    database.core._day_cutoff_by_account.clear()  # force a lazy load
    with account_context.use(a):
        assert database.core.get_day_cutoff_hour() == 3
    with account_context.use(b):
        assert database.core.get_day_cutoff_hour() == 7
    # changing a setting and refreshing only touches that account
    with account_context.use(a):
        conn = database.core.get_db()
        conn.execute("UPDATE app_settings SET value='9' WHERE key='day_cutoff_hour'")
        conn.commit()
        conn.close()
        assert database.core.get_day_cutoff_hour() == 3  # still cached
        assert database.core.refresh_day_cutoff_hour() == 9
    with account_context.use(b):
        assert database.core.get_day_cutoff_hour() == 7


def test_day_cutoff_single_user_uses_module_global(monkeypatch):
    monkeypatch.setattr(database.core, "_day_cutoff_hour", 4)
    assert database.core.get_day_cutoff_hour() == 4


def test_day_cutoff_without_account_fails_closed(accts):
    with pytest.raises(NoAccountError):
        database.core.get_day_cutoff_hour()
    with pytest.raises(NoAccountError):
        database.core.anki_today()


def test_locked_decks_per_account(accts):
    a, b = accts
    with account_context.use(a):
        assert database.decks.get_locked_deck_ids() == {9011: "2999-01-01"}
    with account_context.use(b):
        assert database.decks.get_locked_deck_ids() == {}
    # invalidation only affects the current account
    with account_context.use(a):
        database.decks._invalidate_locked_deck_cache()
    assert database.decks._locked_deck_caches["b"]["value"] == {}
    assert database.decks._locked_deck_caches["a"]["value"] is None
    with pytest.raises(NoAccountError):
        database.decks.get_locked_deck_ids()


# ---------------------------------------------------------------------------
# Missing files
# ---------------------------------------------------------------------------

def test_missing_account_file_raises_and_init_db_creates_it(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    acct = _account(tmp_path, "new")
    path = tmp_path / "new" / "learning.db"
    with account_context.use(acct):
        with pytest.raises(database.core.AccountDatabaseMissingError):
            database.core.get_db()
        assert not path.exists()
        assert not path.parent.exists()
        database.core.init_db()
        assert path.exists()
        conn = database.core.get_db()  # allowed now that the file exists
        conn.close()


# ---------------------------------------------------------------------------
# files_dir
# ---------------------------------------------------------------------------

def test_files_dir_rules(tmp_path):
    acct = _account(tmp_path, "a")
    root = tmp_path / "a" / "files"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    with account_context.use(acct):
        p = account_context.files_dir("audio", "x.mp3")
        assert p == os.path.join(str(root), "audio", "x.mp3")
        assert not os.path.exists(os.path.join(str(root), "audio"))  # not created
        assert account_context.files_dir() == str(root)
        with pytest.raises(ValueError):
            account_context.files_dir("..", "other")
        with pytest.raises(ValueError):
            account_context.files_dir("a", "..", "..", "x")
        with pytest.raises(ValueError):
            account_context.files_dir("/etc/passwd")
        with pytest.raises(ValueError):
            account_context.files_dir("link", "x")


def test_files_dir_single_user_default_and_fail_closed(monkeypatch):
    assert account_context.files_dir("x") == os.path.join("data", "x")
    monkeypatch.setenv("MULTI_USER", "1")
    with pytest.raises(NoAccountError):
        account_context.files_dir("x")


# ---------------------------------------------------------------------------
# FastAPI: context reaches sync endpoints (threadpool) and does not leak
# ---------------------------------------------------------------------------

def test_asgi_middleware_context_reaches_sync_endpoint_without_leaking(accts):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    a, b = accts
    by_header = {"a": a, "b": b}

    class AccountMiddleware:
        def __init__(self, app):
            self.app = app

        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            headers = dict(scope["headers"])
            acct = by_header.get(headers.get(b"x-acct", b"").decode())
            with account_context.use(acct):
                await self.app(scope, receive, send)

    app = FastAPI()

    @app.get("/who")
    def who():
        acct = account_context.current()
        return {"id": acct.id if acct else None}

    @app.get("/deck")
    def deck():
        return {"name": _deck_name()}

    app.add_middleware(AccountMiddleware)
    client = TestClient(app)

    assert client.get("/deck", headers={"x-acct": "a"}).json() == {"name": "deck-a"}
    assert client.get("/deck", headers={"x-acct": "b"}).json() == {"name": "deck-b"}
    assert client.get("/who").json() == {"id": None}
    assert client.get("/who", headers={"x-acct": "a"}).json() == {"id": "a"}
    assert client.get("/who").json() == {"id": None}
    # no account in multi-user mode: the endpoint fails closed
    with pytest.raises(NoAccountError):
        client.get("/deck")
