"""Multi-user authentication: middleware, account routes, admin routes (#1748, T31).

Everything runs against isolated databases in tmp_path: the control database
(accounts.db), per-account learning databases under USERS_ROOT and a small
synthetic owner database. Legacy single-user behaviour is covered by
tests/test_auth.py, which stays unchanged.
"""
import json
import logging
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from argon2 import PasswordHasher
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

import account_context
import auth
import database
import database.core as db_core
import main
import web_auth
from database import accounts

PW = "correct horse battery"
PW2 = "another long passphrase"
PW3 = "yet another passphrase"
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "accounts.db"))
    monkeypatch.setattr(auth, "USERS_ROOT", str(tmp_path / "users"))
    monkeypatch.setattr(auth, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    monkeypatch.setattr(auth, "_dummy_cache", None)
    monkeypatch.setattr(db_core, "DB_PATH", str(tmp_path / "unused.db"))

    owner_dir = tmp_path / "owner"
    owner = auth.create_owner(username="alice", password=PW,
                              db_path=str(owner_dir / "srs.db"),
                              files_root=str(owner_dir / "files"),
                              display_name="Alice")
    with account_context.use(web_auth.to_context_account(owner)):
        database.init_db()  # the owner's (synthetic) learning database
    return owner


def new_client():
    return TestClient(main.app, follow_redirects=False)


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password})


def logged_in(username, password):
    c = new_client()
    r = login(c, username, password)
    assert r.status_code == 303 and r.headers["location"] == "/", r.text
    assert c.cookies.get("bbm_session")
    return c


def path_of(link):
    return urlsplit(link).path


def invite_link(admin_client, note=""):
    r = admin_client.post("/api/admin/invitations", json={"note": note}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return r.json()["link"]


def accept(path, username="ben", password=PW2, display_name="Ben"):
    c = new_client()
    r = c.post(path_of(path), data={
        "username": username, "display_name": display_name,
        "password": password, "password2": password})
    return c, r


@pytest.fixture
def alice(world):
    return logged_in("alice", PW)


@pytest.fixture
def ben(world, alice):
    c, r = accept(invite_link(alice))
    assert r.status_code == 303 and r.headers["location"] == "/", r.text
    return c


def deck_names(client):
    r = client.get("/api/decks")
    assert r.status_code == 200, r.text
    return r.text


# --- scenario A ------------------------------------------------------------

def test_scenario_a_invitation_account_isolated_data(world, alice):
    r = alice.post("/api/decks", params={"name": "AliceDeck"}, headers=ORIGIN)
    assert r.status_code == 200, r.text

    link = invite_link(alice)
    c = new_client()
    page = c.get(path_of(link))
    assert page.status_code == 200
    assert 'autocomplete="username"' in page.text
    assert page.text.count('autocomplete="new-password"') == 2
    assert 'name="viewport"' in page.text and "viewport-fit=cover" in page.text

    ben_client, r = accept(link)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert ben_client.cookies.get("bbm_session")

    me = ben_client.get("/api/account").json()
    assert me["username"] == "ben" and me["display_name"] == "Ben"
    assert me["is_admin"] is False and me["is_owner"] is False

    # own database with the beginner preset (R8)
    ben_acct = accounts.get_account_by_key("ben")
    with account_context.use(web_auth.to_context_account(ben_acct)):
        preset = database.get_default_preset()
    assert preset["new_per_day"] == 10 and preset["reviews_per_day"] == 100
    assert preset["learning_steps"] == "1m 10m"

    assert "AliceDeck" not in deck_names(ben_client)
    r = ben_client.post("/api/decks", params={"name": "BenDeck"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert "BenDeck" in deck_names(ben_client)
    assert "BenDeck" not in deck_names(alice)
    assert "AliceDeck" in deck_names(alice)
    # the owner database was not given the beginner preset
    with account_context.use(web_auth.to_context_account(world)):
        assert database.get_default_preset()["new_per_day"] != 10


def test_no_context_leak_between_users(world, alice, ben):
    alice.post("/api/decks", params={"name": "AliceDeck"}, headers=ORIGIN)
    ben.post("/api/decks", params={"name": "BenDeck"}, headers=ORIGIN)
    for _ in range(3):
        assert "BenDeck" not in deck_names(alice)
        assert "AliceDeck" not in deck_names(ben)
    assert account_context.current() is None


# --- scenario B -------------------------------------------------------------

def test_scenario_b_logout_revokes_and_relogin_keeps_data(world, alice, ben):
    ben.post("/api/decks", params={"name": "BenDeck"}, headers=ORIGIN)
    old =ben.cookies.get("bbm_session")
    r = ben.post("/logout", headers=ORIGIN)
    assert r.status_code == 303 and r.headers["location"] == "/login"

    stale = new_client()
    stale.cookies.set("bbm_session", old)
    r = stale.get("/api/decks")
    assert r.status_code == 401

    again = logged_in("ben", PW2)
    assert "BenDeck" in deck_names(again)


# --- scenario O -------------------------------------------------------------

def test_expired_and_reused_invitation(world, alice):
    _, token = auth.create_invitation(created_by=world["id"], ttl_seconds=-5)
    r = new_client().get(f"/invite/{token}")
    assert r.status_code == 404 and "expired" in r.text

    link = invite_link(alice)
    _, r = accept(link)
    assert r.status_code == 303
    r = new_client().get(path_of(link))
    assert r.status_code == 409 and "already been used" in r.text
    _, r = accept(link, username="carl")
    assert r.status_code == 409


def test_invite_form_validation_and_escaping(world, alice):
    link = invite_link(alice)
    path = path_of(link)
    c = new_client()
    r = c.post(path, data={"username": "ben", "password": PW2, "password2": "different pass"})
    assert r.status_code == 400 and "do not match" in r.text
    r = c.post(path, data={"username": "ben", "password": "short", "password2": "short"})
    assert r.status_code == 400
    r = c.post(path, data={"username": "<b>x</b>", "display_name": '"><script>1</script>',
                           "password": PW2, "password2": PW2})
    assert r.status_code == 400
    assert "<b>x</b>" not in r.text and "<script>1</script>" not in r.text
    assert "&lt;b&gt;x&lt;/b&gt;" in r.text
    # a taken username keeps the invitation usable
    r = c.post(path, data={"username": "Alice", "password": PW2, "password2": PW2})
    assert r.status_code == 409
    r = c.post(path, data={"username": "ben", "password": PW2, "password2": PW2})
    assert r.status_code == 303


def test_recovery_link_resets_password_and_revokes_sessions(world, alice, ben):
    ben_id = accounts.get_account_by_key("ben")["id"]
    r = alice.post(f"/api/admin/accounts/{ben_id}/recovery", headers=ORIGIN)
    assert r.status_code == 200
    path = path_of(r.json()["link"])
    assert path.startswith("/recover/")

    page = new_client().get(path)
    assert page.status_code == 200 and 'value="ben"' in page.text

    c = new_client()
    assert c.post(path, data={"password": PW3, "password2": "nope nope nope"}).status_code == 400
    assert c.post(path, data={"password": "short", "password2": "short"}).status_code == 400
    r = c.post(path, data={"password": PW3, "password2": PW3})
    assert r.status_code == 303 and r.headers["location"] == "/login?reset=1"
    assert "Password updated" in c.get("/login?reset=1").text

    assert ben.get("/api/account").status_code == 401  # old session revoked
    assert login(new_client(), "ben", PW2).headers["location"].startswith("/login?error")
    logged_in("ben", PW3)
    assert new_client().get(path).status_code == 404  # single use
    assert new_client().post(path, data={"password": PW3, "password2": PW3}).status_code == 404


def test_login_throttle_returns_429_for_basic_and_redirect_for_form(world):
    c = new_client()
    for _ in range(auth.MAX_FAILURES_PER_USERNAME):
        r = login(c, "alice", "wrong password")
        assert r.headers["location"] == "/login?error=1"
    r = login(c, "alice", PW)
    assert r.headers["location"] == "/login?error=too_many_attempts"
    assert "Too many failed attempts" in c.get("/login?error=too_many_attempts").text
    r = new_client().get("/api/decks", auth=("alice", PW))
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"


def test_disabled_account_loses_access_immediately(world, alice, ben):
    ben_id = accounts.get_account_by_key("ben")["id"]
    assert ben.get("/api/account").status_code == 200
    r = alice.post(f"/api/admin/accounts/{ben_id}/disable", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["disabled"] is True
    assert ben.get("/api/account").status_code == 401
    assert login(new_client(), "ben", PW2).headers["location"] == "/login?error=account_disabled"
    r = alice.post(f"/api/admin/accounts/{ben_id}/enable", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["disabled"] is False
    assert ben.get("/api/account").status_code == 401  # old sessions stay revoked
    logged_in("ben", PW2)


def test_non_admin_gets_403_on_admin_routes(world, alice, ben):
    assert ben.get("/api/admin/accounts").status_code == 403
    assert ben.get("/api/admin/audit").status_code == 403
    assert ben.get("/api/admin/invitations").status_code == 403
    assert ben.post("/api/admin/invitations", json={}, headers=ORIGIN).status_code == 403
    assert alice.get("/api/admin/accounts").status_code == 200


def test_admin_listing_hides_paths_and_shows_audit(world, alice, ben):
    rows = alice.get("/api/admin/accounts").json()["accounts"]
    assert {r["username"] for r in rows} == {"alice", "ben"}
    assert all("db_path" not in r and "files_root" not in r for r in rows)
    actions = {e["action"] for e in alice.get("/api/admin/audit").json()["audit"]}
    assert {"invitation_created", "invitation_accepted"} <= actions


def test_invitation_list_and_revoke(world, alice):
    link = invite_link(alice, note="for Ben")
    inv = alice.get("/api/admin/invitations").json()["invitations"]
    assert inv[0]["note"] == "for Ben" and inv[0]["status"] == "pending"
    assert "token" not in inv[0] and "token_hash" not in inv[0]
    r = alice.delete(f"/api/admin/invitations/{inv[0]['id']}", headers=ORIGIN)
    assert r.status_code == 200
    assert new_client().get(path_of(link)).status_code == 404
    assert alice.delete(f"/api/admin/invitations/{inv[0]['id']}", headers=ORIGIN).status_code == 404


def test_owner_protected_and_admin_rules(world, alice, ben):
    owner_id, ben_id = world["id"], accounts.get_account_by_key("ben")["id"]
    r = alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True}, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["is_admin"] is True

    # the new admin may not touch the owner
    r = ben.post(f"/api/admin/accounts/{owner_id}/disable", headers=ORIGIN)
    assert r.status_code == 403 and r.json()["code"] == "owner_protected"
    r = ben.post(f"/api/admin/accounts/{owner_id}/admin", json={"is_admin": False}, headers=ORIGIN)
    assert r.status_code == 403 and r.json()["code"] == "owner_protected"
    r = ben.post(f"/api/admin/accounts/{owner_id}/recovery", headers=ORIGIN)
    assert r.status_code == 403 and r.json()["code"] == "owner_protected"
    # unknown account
    assert alice.post("/api/admin/accounts/nope/disable", headers=ORIGIN).status_code == 404
    # an admin may demote himself while another active admin exists
    r = ben.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": False}, headers=ORIGIN)
    assert r.status_code == 200
    assert ben.get("/api/admin/accounts").status_code == 403  # takes effect at once


# --- admin creates accounts (#1858) ---------------------------------------------

def create_account(client, username, password, headers=ORIGIN):
    return client.post("/api/admin/accounts",
                       json={"username": username, "password": password}, headers=headers)


def test_admin_creates_account_with_login_link(world, alice, caplog):
    password = "a+b &c#d%=ü."
    with caplog.at_level(logging.DEBUG):
        r = create_account(alice, " carl ", password)
        assert r.status_code == 200, r.text
        link = r.json()["link"]
        parts = urlsplit(link)
        assert parts.path == "/login" and parts.query == ""
        assert parse_qs(parts.fragment) == {"u": ["carl"], "p": [password], "v": ["1"]}
        assert link.endswith("&v=1")
        carl = logged_in("carl", password)
        assert carl.get("/api/decks").status_code == 200
        assert carl.get("/api/account").json()["is_admin"] is False
    assert r.json()["account"]["username"] == "carl"
    assert r.json()["account"]["is_admin"] is False
    audit = alice.get("/api/admin/audit").json()["audit"]
    assert "account_created" in {e["action"] for e in audit}
    assert password not in json.dumps(audit, ensure_ascii=False)
    assert password not in caplog.text


def test_admin_create_account_errors(world, alice, ben):
    r = create_account(alice, "BEN", PW3)
    assert r.status_code == 409 and r.json()["code"] == "username_taken"
    r = create_account(alice, "carl", "short")
    assert r.status_code == 400 and r.json()["code"] == "weak_password"
    r = create_account(alice, "c<x>", PW3)
    assert r.status_code == 400 and r.json()["code"] == "invalid_username"
    assert create_account(ben, "carl", PW3).status_code == 403
    assert create_account(alice, "carl", PW3, headers={}).status_code == 403
    r = create_account(alice, "carl", PW3, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    assert accounts.get_account_by_key("carl") is None


# --- CSRF / public paths / unauthenticated ------------------------------------

def test_csrf_same_origin_check(world, alice):
    url = "/api/admin/invitations"
    r = alice.post(url, json={}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    assert alice.post(url, json={}).status_code == 403  # no Origin/Referer at all
    assert alice.post(url, json={}, headers=ORIGIN).status_code == 200
    r = alice.post(url, json={}, headers={"Referer": "http://testserver/admin"})
    assert r.status_code == 200
    r = alice.post(url, json={}, headers={"Origin": "https://app.example.org",
                                          "X-Forwarded-Host": "app.example.org"})
    assert r.status_code == 200
    # safe methods are never checked
    assert alice.get("/api/account", headers={"Origin": "http://evil.example"}).status_code == 200
    # a cross-origin form post to /login is refused too
    r = new_client().post("/login", data={"username": "alice", "password": PW},
                          headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_origin_null_uses_sec_fetch_site(world, alice):
    """Found in the browser walk-through (#1748): the invitation page's strict
    referrer policy made Chrome send "Origin: null" on the form POST, and the
    sign-up was refused. Sec-Fetch-Site from the browser decides then."""
    url = "/api/admin/invitations"
    same = {"Origin": "null", "Sec-Fetch-Site": "same-origin"}
    assert alice.post(url, json={}, headers=same).status_code == 200
    for site in ("cross-site", "same-site"):
        r = alice.post(url, json={}, headers={"Origin": "null", "Sec-Fetch-Site": site})
        assert r.status_code == 403 and r.json()["code"] == "csrf"
    r = alice.post(url, json={}, headers={"Origin": "null"})   # opaque origin, no hint
    assert r.status_code == 403
    # without Origin/Referer, Sec-Fetch-Site same-origin is accepted as well
    assert alice.post(url, json={}, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    # an invitation form submitted the way Chrome does it is accepted
    token = alice.post(url, json={}, headers=ORIGIN).json()
    token = token["link"].rsplit("/", 1)[-1]
    r = new_client().post(f"/invite/{token}", headers=same, follow_redirects=False, data={
        "username": "clara", "display_name": "Clara",
        "password": "clara-pass-12345", "password2": "clara-pass-12345"})
    assert r.status_code == 303, r.text


def test_review_findings_csrf_hardening(world, alice):
    """Independent review (#1748): (1) a cross-site GET to the API is refused
    (a link could start a story generation on the member's budget); (2) a
    browser request authenticated with Basic gets the same origin check."""
    r = alice.get("/api/decks", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    assert alice.get("/api/decks", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200
    assert alice.get("/api/decks").status_code == 200           # scripts send no header
    basic = new_client()
    import base64
    auth_h = {"Authorization": "Basic " + base64.b64encode(f"alice:{PW}".encode()).decode()}
    r = basic.post("/api/admin/invitations", json={},
                   headers={**auth_h, "Origin": "http://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    r = basic.post("/api/admin/invitations", json={}, headers=auth_h)   # cron / curl
    assert r.status_code == 200, r.text


def test_invite_and_recover_pages_keep_referrer_same_origin(world):
    for page in ("static/invite.html", "static/recover.html"):
        html = open(page, encoding="utf-8").read()
        assert 'name="referrer" content="same-origin"' in html


def test_public_paths_reachable_without_login(world):
    c = new_client()
    assert c.get("/login").status_code == 200
    for path in ("/static/logo.svg", "/static/nozoom.js",
                 "/static/manifest.webmanifest", "/api/health"):
        assert c.get(path).status_code not in (401, 303), path
    assert c.get("/invite/unknown").status_code == 404
    assert c.get("/recover/unknown").status_code == 404
    r = c.get("/login")
    assert 'autocomplete="username"' in r.text and 'autocomplete="current-password"' in r.text


def test_unauthenticated_api_401_json_pages_303(world):
    c = new_client()
    r = c.get("/api/decks")
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    assert c.get("/api/account").status_code == 401
    assert c.get("/api/admin/accounts").status_code == 401
    for path in ("/", "/add", "/static/app.js"):
        r = c.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
    assert c.post("/api/decks", params={"name": "x"}).status_code == 401


def test_cookie_flags(world):
    c = new_client()
    r = c.post("/login", data={"username": "alice", "password": PW},
               headers={"X-Forwarded-Proto": "https"})
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("bbm_session=")
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    r = new_client().post("/login", data={"username": "alice", "password": PW})
    assert "Secure" not in r.headers["set-cookie"]


def test_basic_auth_fallback(world, alice):
    c = new_client()
    r = c.get("/api/decks", auth=("alice", PW))
    assert r.status_code == 200
    before = len(auth.list_sessions(account_id=world["id"]))
    # state-changing call works without Origin (no cookie auth) and makes no session
    r = c.post("/api/decks", params={"name": "ScriptDeck"}, auth=("alice", PW))
    assert r.status_code == 200
    assert len(auth.list_sessions(account_id=world["id"])) == before
    assert "ScriptDeck" in deck_names(alice)
    assert c.get("/api/decks", auth=("alice", "wrong password")).status_code == 401
    assert c.get("/api/decks", auth=("nobody", PW)).status_code == 401


def test_trust_proxy_controls_client_key(monkeypatch):
    scope = {"client": ("10.0.0.1", 1234),
             "headers": [(b"x-forwarded-for", b"1.1.1.1, 203.0.113.9")]}
    assert web_auth.client_key(scope) == "10.0.0.1"
    monkeypatch.setenv("TRUST_PROXY", "1")
    assert web_auth.client_key(scope) == "203.0.113.9"


# --- own account ----------------------------------------------------------------

def test_password_change_keeps_current_session_only(world, alice, ben):
    other = logged_in("ben", PW2)
    r = ben.post("/api/account/password", headers=ORIGIN,
                 json={"current": PW2, "new": PW3})
    assert r.status_code == 200
    assert ben.get("/api/account").status_code == 200
    assert other.get("/api/account").status_code == 401
    logged_in("ben", PW3)


def test_password_change_errors_and_rate_limit(world, alice, ben):
    r = ben.post("/api/account/password", headers=ORIGIN,
                 json={"current": PW2, "new": "short"})
    assert r.status_code == 400 and r.json()["code"] == "weak_password"
    for _ in range(4):  # 5 attempts per window in total (one used above)
        r = ben.post("/api/account/password", headers=ORIGIN,
                     json={"current": "wrong password", "new": PW3})
        assert r.status_code == 403 and r.json()["code"] == "invalid_credentials"
    r = ben.post("/api/account/password", headers=ORIGIN, json={"current": PW2, "new": PW3})
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"
    # the limit is per account
    r = alice.post("/api/account/password", headers=ORIGIN, json={"current": "wrong password", "new": PW3})
    assert r.status_code == 403


def test_session_management(world, alice, ben):
    other = logged_in("ben", PW2)
    sessions = ben.get("/api/account/sessions").json()["sessions"]
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    victim = next(s for s in sessions if not s["current"])
    assert ben.delete(f"/api/account/sessions/{victim['id']}", headers=ORIGIN).status_code == 200
    assert other.get("/api/account").status_code == 401
    assert ben.delete(f"/api/account/sessions/{victim['id']}", headers=ORIGIN).status_code == 404
    third = logged_in("ben", PW2)
    r = ben.post("/api/account/sessions/revoke-others", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["revoked"] == 1
    assert third.get("/api/account").status_code == 401
    assert ben.get("/api/account").status_code == 200
    # another account's session cannot be revoked
    foreign = alice.get("/api/account/sessions").json()["sessions"][0]["id"]
    assert ben.delete(f"/api/account/sessions/{foreign}", headers=ORIGIN).status_code == 404


# --- guards ------------------------------------------------------------------------

def _request(account=None):
    scope = {"type": "http", "headers": []}
    if account is not None:
        scope["bbm_account"] = account
    return Request(scope)


def test_require_admin_and_owner_guards(monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    user = {"id": "u", "is_admin": False, "is_owner": False}
    admin = {"id": "a", "is_admin": True, "is_owner": False}
    owner = {"id": "o", "is_admin": True, "is_owner": True}

    for guard in (web_auth.require_admin, web_auth.require_owner):
        with pytest.raises(HTTPException) as e:
            guard(_request())
        assert e.value.status_code == 401
        with pytest.raises(HTTPException) as e:
            guard(_request(user))
        assert e.value.status_code == 403
    assert web_auth.require_admin(_request(admin)) is admin
    with pytest.raises(HTTPException) as e:
        web_auth.require_owner(_request(admin))
    assert e.value.status_code == 403
    assert web_auth.require_owner(_request(owner)) is owner

    monkeypatch.delenv("MULTI_USER")  # single-user mode: the one user may do both
    assert web_auth.require_admin(_request()) is None
    assert web_auth.require_owner(_request()) is None


# --- legacy mode ---------------------------------------------------------------------

def test_legacy_mode_has_no_account_routes(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    c = new_client()
    r = c.get("/api/account")  # T42: single-user answers, the UI asks once at boot
    assert r.status_code == 200 and r.json() == {"multi_user": False}
    assert c.get("/api/admin/accounts").status_code == 404
    assert c.post("/logout").status_code == 404
    assert c.get("/invite/x").status_code == 404
    assert c.get("/recover/x").status_code == 404
    r = c.get("/login")  # no AUTH_USERNAME/PASSWORD: back to the app
    assert r.status_code == 303 and r.headers["location"] == "/"


# --- beginner preset / logging -----------------------------------------------------------

def test_ensure_beginner_defaults_only_touches_fresh_seeded_db(world, ben):
    ben_acct = web_auth.to_context_account(accounts.get_account_by_key("ben"))
    with account_context.use(ben_acct):
        assert database.ensure_beginner_defaults() is False  # already applied
    with account_context.use(web_auth.to_context_account(world)):
        before = database.get_default_preset()
        assert database.ensure_beginner_defaults() is True  # fresh, still seeded values
        assert database.get_default_preset()["new_per_day"] == 10
        assert before["new_per_day"] != 10


def test_tokens_never_logged(world, alice, caplog):
    link = invite_link(alice)
    token = path_of(link).rsplit("/", 1)[1]
    with caplog.at_level(logging.DEBUG):
        new_client().post(path_of(link), data={"username": "ben", "password": "x",
                                               "password2": "x"})
        new_client().get(path_of(link))
        accept(link)
    assert token not in caplog.text
