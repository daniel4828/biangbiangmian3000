"""Every HTTP route has an explicit access class (#1748, T41).

The table lives in route_policy.py. This file fails when a route of main.app is
not listed (so every future route must be classified), checks that the class
matches the real behaviour (public / unauthenticated / member / owner / admin)
and that an ordinary account cannot reach another account's data through ids or
file paths. Synthetic data only, everything in tmp_path.
"""
import logging
import os
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

import account_context
import ai
import books
import codex_sub
import database
import database.core as db_core
import importer
import main
import route_policy
import web_auth
from database import accounts
from routes import story as story_routes
from routes import sync as sync_routes

# Fixtures and helpers of the multi-user auth tests (invitation flow, tmp DBs).
from test_auth_routes import (  # noqa: F401
    ORIGIN, PW, PW2, accept, alice, ben, invite_link, logged_in, new_client, world,
)

GUARD_DETAILS = {"Administrator access required.", "Owner access required."}
SECRET = "AliceSecret"


def url_for(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def cookie_client(client, app=None) -> TestClient:
    """A client with the session of `client`, which does not raise server
    errors into the test (a 500 is then visible as a status code)."""
    c = TestClient(app or main.app, follow_redirects=False, raise_server_exceptions=False)
    c.cookies.set("bbm_session", client.cookies.get("bbm_session"))
    return c


def send(client, method, path, **kwargs):
    kwargs.setdefault("headers", ORIGIN)
    if method not in ("GET", "HEAD") and "json" not in kwargs and "data" not in kwargs \
            and "files" not in kwargs:
        kwargs["json"] = {}
    return client.request(method, url_for(path), **kwargs)


def guard_denied(r) -> bool:
    if r.status_code == 401:
        return True
    if r.status_code == 403:
        try:
            return r.json().get("detail") in GUARD_DETAILS
        except ValueError:
            return False
    return False


def restricted_routes():
    return [(m, p) for m, p in route_policy.iter_routes(main.app)
            if route_policy.classify(m, p) in (route_policy.OWNER, route_policy.ADMIN)]


# --- the registry ---------------------------------------------------------------

def test_every_route_is_classified():
    missing = [f"{m or 'MOUNT'} {p}" for m, p in route_policy.iter_routes(main.app)
               if route_policy.classify(m, p) is None]
    assert not missing, ("Routes without an access class (add them to route_policy.POLICY): "
                         + ", ".join(missing))


def test_policy_has_only_valid_classes_and_no_stale_entries():
    assert set(route_policy.POLICY.values()) <= set(route_policy.CLASSES)
    present = {p for _, p in route_policy.iter_routes(main.app)}
    # routes/sync.py is only registered with LOCAL_MODE / OFFLINE_MODE
    optional = {"/api/sync/start", "/api/sync/progress"}
    stale = set(route_policy.POLICY) - present - optional
    assert not stale, f"Policy entries without a route: {sorted(stale)}"


def test_public_class_equals_web_auth_public_paths():
    for method, path in route_policy.iter_routes(main.app):
        cls = route_policy.classify(method, path)
        assert (cls == route_policy.PUBLIC) == web_auth.is_public(url_for(path)), \
            f"{method} {path}: class {cls} disagrees with web_auth.is_public"


def test_every_non_public_route_requires_login(world):
    c = new_client()
    for method, path in route_policy.iter_routes(main.app):
        if route_policy.classify(method, path) == route_policy.PUBLIC:
            continue
        r = c.request(method or "GET", url_for(path))
        if path.startswith("/api/"):
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
        else:
            assert r.status_code == 303 and r.headers["location"] == "/login", \
                f"{method} {path} -> {r.status_code}"


# --- admin / owner ---------------------------------------------------------------

def test_member_gets_403_on_every_admin_and_owner_route(world, alice, ben):
    routes = restricted_routes()
    assert {p for _, p in routes} >= {"/api/logs", "/api/restart", "/api/import",
                                      "/api/import/directory", "/api/admin/accounts"}
    c = cookie_client(ben)
    for method, path in routes:
        r = send(c, method, path)
        assert r.status_code == 403, f"{method} {path} -> {r.status_code} {r.text[:80]}"
        assert r.json().get("detail") in GUARD_DETAILS, f"{method} {path}: {r.text[:80]}"


def test_owner_passes_every_admin_and_owner_route(world, alice, monkeypatch):
    monkeypatch.setattr(importer, "import_all", lambda *a, **k: {"imported": 0})
    c = cookie_client(alice)
    for method, path in restricted_routes():
        if path == "/api/restart":  # has its own test: it would replace the process
            continue
        r = send(c, method, path)
        assert not guard_denied(r), f"{method} {path} -> {r.status_code} {r.text[:80]}"


def test_restart_is_admin_only(world, alice, ben, monkeypatch):
    called = threading.Event()
    monkeypatch.setattr(os, "execv", lambda *a, **k: called.set())
    assert send(cookie_client(ben), "POST", "/api/restart").status_code == 403
    assert not called.wait(0.6)
    assert send(cookie_client(alice), "POST", "/api/restart").status_code == 200
    assert called.wait(5)


def test_logs_are_admin_only(world, alice, ben):
    logging.getLogger("main").info("marker-line-of-some-account")
    assert send(cookie_client(ben), "GET", "/api/logs").status_code == 403
    r = send(cookie_client(alice), "GET", "/api/logs")
    assert r.status_code == 200 and "marker-line-of-some-account" in r.text


def test_admin_who_is_not_owner_is_rejected_on_owner_routes(world, alice, ben):
    ben_id = accounts.get_account_by_key("ben")["id"]
    r = alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    carol = cookie_client(logged_in("ben", PW2))
    assert send(carol, "GET", "/api/logs").status_code == 200       # admin route
    r = send(carol, "POST", "/api/import/directory")                # owner route
    assert r.status_code == 403 and r.json()["detail"] == "Owner access required."


def test_sync_routes_are_owner_only(world, alice, ben):
    mini = FastAPI()
    mini.add_middleware(web_auth.WebAuthMiddleware)
    mini.include_router(sync_routes.router)
    ben_c = cookie_client(ben, mini)
    alice_c = cookie_client(alice, mini)
    for method, path in (("GET", "/api/sync/progress"), ("POST", "/api/sync/start")):
        r = send(ben_c, method, path)
        assert r.status_code == 403 and r.json()["detail"] == "Owner access required."
    r = send(alice_c, "GET", "/api/sync/progress")
    assert r.status_code == 200 and r.json()["running"] is False  # nothing was started


# --- partial routes ----------------------------------------------------------------

def test_costs_balances_only_for_admins(world, alice, ben, monkeypatch):
    monkeypatch.setattr(ai, "get_provider_balances", lambda: [{"provider": "vendor-x"}])
    a = cookie_client(alice).get("/api/costs")
    b = cookie_client(ben).get("/api/costs")
    assert a.status_code == 200 and a.json()["balances"] == [{"provider": "vendor-x"}]
    assert b.status_code == 200 and b.json()["balances"] == []
    assert "vendor-x" not in b.text


def test_costs_single_user_keeps_balances(monkeypatch, tmp_path):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(ai, "get_provider_balances", lambda: [{"provider": "vendor-x"}])
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "single.db"))
    database.init_db()
    r = TestClient(main.app).get("/api/costs")
    assert r.status_code == 200 and r.json()["balances"] == [{"provider": "vendor-x"}]


def test_codex_subscription_is_owner_only(world, alice, ben, monkeypatch):
    monkeypatch.setattr(codex_sub, "login_status",
                        lambda: {"installed": True, "logged_in": True, "detail": "ok"})
    b = cookie_client(ben)
    r = send(b, "GET", "/api/ai-backend")
    assert r.status_code == 200
    assert r.json()["codex"] is None and r.json()["options"] == ["api"]
    r = send(b, "PUT", "/api/ai-backend", json={"gpt_backend": "subscription"})
    assert r.status_code == 403
    assert send(b, "PUT", "/api/ai-backend", json={"gpt_backend": "api"}).status_code == 200

    a = cookie_client(alice)
    assert send(a, "GET", "/api/ai-backend").json()["codex"]["logged_in"] is True
    r = send(a, "PUT", "/api/ai-backend", json={"gpt_backend": "subscription"})
    assert r.status_code == 200 and r.json()["gpt_backend"] == "subscription"


def test_non_owner_never_uses_the_codex_backend(world, alice, ben):
    ben_ctx = web_auth.to_context_account(accounts.get_account_by_key("ben"))
    with account_context.use(ben_ctx):
        database.set_app_setting("gpt_backend", "subscription")  # even if stored
        assert ai.gpt_backend() == "api"
    with account_context.use(web_auth.to_context_account(world)):
        database.set_app_setting("gpt_backend", "subscription")
        assert ai.gpt_backend() == "subscription"


def test_kahneman_material_is_the_owners(world, alice, ben, monkeypatch, tmp_path):
    path = tmp_path / "kahneman.json"
    path.write_text('{"chapters": [{"number": 1, "title_zh": "章"}]}', encoding="utf-8")
    monkeypatch.setattr(story_routes, "KAHNEMAN_PATH", str(path))
    r = cookie_client(alice).get("/api/kahneman/chapters").json()
    assert r["available"] is True and len(r["chapters"]) == 1
    r = cookie_client(ben).get("/api/kahneman/chapters").json()
    assert r == {"chapters": [], "available": False}
    assert cookie_client(ben).get("/api/kahneman/chapter/1").json()["available"] is False


# --- another account's ids ----------------------------------------------------------------

@pytest.fixture
def alice_data(world, alice):
    """Alice's database holds a deck, word, card, story and book with ids Ben
    cannot have; their names all contain SECRET."""
    ctx = web_auth.to_context_account(world)
    with account_context.use(ctx):
        conn = db_core.get_db()
        try:
            preset = conn.execute("SELECT MIN(id) FROM deck_presets").fetchone()[0]
            conn.execute("INSERT INTO decks (id, name, preset_id) VALUES (9001, ?, ?)",
                         (f"{SECRET}Deck", preset))
            conn.execute("INSERT INTO entries (id, word_zh) VALUES (9001, ?)", (f"{SECRET}Word",))
            conn.execute("INSERT INTO cards (id, word_id, deck_id, category) "
                         "VALUES (9001, 9001, 9001, 'reading')")
            conn.commit()
        finally:
            conn.close()
        story_id = database.create_story(
            "2026-12-19", "reading", 9001,
            [{"position": 1, "sentence_zh": f"{SECRET}Sentence", "word_ids": [9001]}])
        books_dir = Path(account_context.files_dir("books"))
        books_dir.mkdir(parents=True, exist_ok=True)
        book_file = books_dir / "alice-secret.epub"
        book_file.write_bytes(b"alice-book-bytes")
        book_id = database.create_book(f"{SECRET}Book", None, "zh", "epub",
                                       str(book_file), 1000)
        database.add_pages(book_id, [{"source_text": f"<p>{SECRET}Page</p>"}])
    return {"story_id": story_id, "book_id": book_id, "book_file": book_file}


def test_ben_cannot_read_alices_ids(alice_data, alice, ben):
    b = cookie_client(ben)
    sid, bid = alice_data["story_id"], alice_data["book_id"]
    reads = [
        ("/api/word/9001", None), (f"/api/stories/{sid}", 404), (f"/api/books/{bid}/page/1", 404),
        (f"/api/books/{bid}/chapters", 404), ("/api/words/9001/cards", None),
        ("/api/decks", None), ("/api/books", None), ("/api/stories", None),
        ("/api/browse", None), ("/api/browse-words", None), ("/api/starred-sentences", None),
    ]
    for path, expected in reads:
        r = b.get(path)
        assert r.status_code in (200, 404), f"GET {path} -> {r.status_code}"
        if expected is not None:
            assert r.status_code == expected, f"GET {path} -> {r.status_code}"
        assert SECRET not in r.text, f"GET {path} leaked Alice's data"
    assert b.get("/api/word/9001").json() is None


def test_ben_cannot_change_alices_ids(alice_data, alice, ben):
    b = cookie_client(ben)
    bid = alice_data["book_id"]
    assert send(b, "DELETE", "/api/word/9001").status_code == 404
    assert send(b, "POST", "/api/cards/9001/unleech").status_code == 404
    assert send(b, "POST", "/api/cards/9001/move", json={"deck_id": 9001}).status_code == 404
    assert send(b, "DELETE", f"/api/books/{bid}").status_code == 404
    assert send(b, "PATCH", f"/api/books/{bid}", json={"title": "pwned"}).status_code == 404
    assert send(b, "POST", f"/api/books/{bid}/progress",
                json={"lang": "zh", "page_no": 1}).status_code == 404
    # no status assertion: these may be no-ops or errors in Ben's own database
    send(b, "DELETE", "/api/cards/9001")
    send(b, "DELETE", "/api/decks/9001")
    send(b, "POST", "/api/cards/bulk-delete", json={"word_ids": [9001]})

    # everything of Alice is intact
    a = cookie_client(alice)
    assert a.get("/api/word/9001").json()["word_zh"] == f"{SECRET}Word"
    assert f"{SECRET}Deck" in a.get("/api/decks").text
    assert f"{SECRET}Book" in a.get("/api/books").text
    assert a.get(f"/api/stories/{alice_data['story_id']}").status_code == 200
    assert alice_data["book_file"].exists()


def test_stored_book_path_outside_the_account_root_is_not_touched(world, alice, ben, tmp_path):
    foreign = tmp_path / "owner" / "files" / "alice-private.epub"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_bytes(b"private")
    ben_ctx = web_auth.to_context_account(accounts.get_account_by_key("ben"))
    with account_context.use(ben_ctx):
        bid = database.create_book("Tricky", None, "zh", "epub", str(foreign), 1000)
    b = cookie_client(ben)
    r = send(b, "POST", f"/api/books/{bid}/rescan-chapters")
    assert r.status_code == 400  # treated as "original file not found"
    assert send(b, "DELETE", f"/api/books/{bid}").status_code == 200
    assert foreign.exists()      # the row is gone, Alice's file is not


def test_book_upload_lands_in_the_accounts_files_root(world, alice, ben, monkeypatch):
    monkeypatch.setattr(books, "ingest_file",
                        lambda path, filename, title=None, **kw: {"title": title, "page_count": 1})
    b = cookie_client(ben)
    r = b.post("/api/books", headers=ORIGIN, data={"title": "BenBook"},
               files={"file": ("ben.epub", b"epub-bytes", "application/epub+zip")})
    assert r.status_code == 200, r.text
    job = r.json()["job_id"]
    for _ in range(100):
        if b.get(f"/api/books/upload-progress/{job}").json()["status"] != "running":
            break
        time.sleep(0.05)
    ben_root = Path(accounts.get_account_by_key("ben")["files_root"]) / "books"
    assert len(list(ben_root.iterdir())) == 1
    alice_books = Path(world["files_root"]) / "books"
    assert not alice_books.exists() or not list(alice_books.iterdir())
    # the other account sees neither the job nor the file
    assert cookie_client(alice).get(f"/api/books/upload-progress/{job}").status_code == 404


# --- file-serving routes: path traversal ---------------------------------------------------------

def test_path_traversal_gets_no_files(world, alice, ben):
    b = cookie_client(ben)
    for path in ("/static/%2e%2e/data/accounts.db", "/static/../data/accounts.db",
                 "/static/..%2f..%2fetc/passwd", "/static//etc/passwd"):
        r = b.get(path)
        assert r.status_code in (400, 404), f"{path} -> {r.status_code}"
        assert "SQLite format" not in r.text and "root:" not in r.text
    # /api/tts-file is addressed by a hash of the text, never by a path
    r = b.get("/api/tts-file", params={"text": "../../../etc/passwd", "lang": "zh"})
    assert r.status_code in (200, 404)
    assert "root:" not in r.text


# --- startup migration ------------------------------------------------------------------------------

def test_startup_migration_reaches_every_account_database(world, alice, ben, monkeypatch):
    ben_id = accounts.get_account_by_key("ben")["id"]
    seen = []
    real = database.init_db

    def spy():
        seen.append(account_context.require().id)
        return real()

    monkeypatch.setattr(database, "init_db", spy)
    result = web_auth.migrate_account_databases()
    assert sorted(seen) == sorted([world["id"], ben_id])
    assert sorted(result["migrated"]) == sorted([world["id"], ben_id])
    assert result["failed"] == []
    assert account_context.current() is None


def test_startup_migration_continues_after_a_failing_account(world, alice, ben, monkeypatch, caplog):
    ben_id = accounts.get_account_by_key("ben")["id"]
    real = database.init_db

    def spy():
        if account_context.require().id == world["id"]:
            raise RuntimeError("boom")
        return real()

    monkeypatch.setattr(database, "init_db", spy)
    with caplog.at_level(logging.ERROR, logger="web_auth"):
        result = web_auth.migrate_account_databases()
    assert result["failed"] == [world["id"]] and result["migrated"] == [ben_id]
    assert any(rec.levelno == logging.ERROR and "FAILED" in rec.getMessage()
               for rec in caplog.records)


def test_startup_migration_never_creates_a_missing_owner_database(world, caplog):
    os.remove(world["db_path"])
    with caplog.at_level(logging.ERROR, logger="web_auth"):
        result = web_auth.migrate_account_databases()
    assert not os.path.exists(world["db_path"])
    assert result["skipped"] == [world["id"]] and result["migrated"] == []
    assert any("owner database missing" in rec.getMessage() for rec in caplog.records)


def test_startup_migration_skips_disabled_accounts(world, alice, ben, monkeypatch):
    ben_id = accounts.get_account_by_key("ben")["id"]
    alice.post(f"/api/admin/accounts/{ben_id}/disable", headers=ORIGIN)
    result = web_auth.migrate_account_databases()
    assert result["skipped"] == [ben_id] and result["migrated"] == [world["id"]]


def test_lifespan_runs_the_migration_only_in_multi_user_mode(world, monkeypatch):
    calls = []
    monkeypatch.setattr(web_auth, "migrate_account_databases", lambda: calls.append(1) or {})
    with TestClient(main.app):
        pass
    assert calls == [1]
    monkeypatch.delenv("MULTI_USER")
    with TestClient(main.app):
        pass
    assert calls == [1]
