"""OAuth 2.1 authorization server and bearer auth of /mcp (#1864).

Uses the multi-user fixtures of test_auth_routes (everything in tmp_path).
"""
import base64
import hashlib
import os
import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import oauth
from database import accounts

# Fixtures and helpers of the multi-user auth tests.
from test_auth_routes import (  # noqa: F401
    ORIGIN, PW, PW2, PW3, accept, alice, ben, invite_link, logged_in, new_client, world,
)

CALLBACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 43 + "-._~"
CHALLENGE = base64.urlsafe_b64encode(
    hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def register(uris=(CALLBACK,), name="Claude"):
    r = new_client().post("/oauth/register",
                          json={"redirect_uris": list(uris), "client_name": name})
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def auth_params(client_id, **over):
    params = {
        "response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
        "code_challenge": CHALLENGE, "code_challenge_method": "S256",
        "state": "st4te", "scope": "cards", "resource": "http://testserver/mcp",
    }
    params.update(over)
    return params


def redirected(response):
    """(address without query, query) of a 303 answer."""
    assert response.status_code == 303, response.text
    parts = urlsplit(response.headers["location"])
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    return f"{parts.scheme}://{parts.netloc}{parts.path}", query


def get_code(client, client_id, **over):
    r = client.post("/oauth/authorize", headers=ORIGIN,
                    data={**auth_params(client_id, **over), "decision": "allow"})
    _, query = redirected(r)
    return query["code"]


def token_request(**data):
    return new_client().post("/oauth/token", data=data)


def exchange(client_id, code, verifier=VERIFIER, redirect_uri=CALLBACK):
    return token_request(grant_type="authorization_code", client_id=client_id,
                         code=code, redirect_uri=redirect_uri, code_verifier=verifier)


def do_refresh(client_id, refresh_token):
    return token_request(grant_type="refresh_token", client_id=client_id,
                         refresh_token=refresh_token)


def connect(browser):
    """Full flow with a logged-in browser; returns (client_id, token response)."""
    client_id = register()
    r = exchange(client_id, get_code(browser, client_id))
    assert r.status_code == 200, r.text
    return client_id, r.json()


def ping(access_token, scheme="Bearer"):
    return new_client().post("/mcp", json=PING,
                             headers={"Authorization": f"{scheme} {access_token}"})


def sql(statement, *args):
    conn = accounts.connect()
    try:
        return [tuple(r) for r in conn.execute(statement, args).fetchall()]
    finally:
        conn.close()


def grant_revoked():
    return [r[0] is not None for r in sql("SELECT revoked_at FROM oauth_grants")]


# --- metadata and registration ---------------------------------------------

def test_metadata(world):
    c = new_client()
    for path in ("/.well-known/oauth-protected-resource",
                 "/.well-known/oauth-protected-resource/mcp"):
        r = c.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        assert r.json()["resource"] == "http://testserver/mcp"
        assert r.json()["authorization_servers"] == ["http://testserver"]
    meta = c.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"] == "http://testserver"
    assert meta["authorization_endpoint"] == "http://testserver/oauth/authorize"
    assert meta["token_endpoint"] == "http://testserver/oauth/token"
    assert meta["registration_endpoint"] == "http://testserver/oauth/register"
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert meta["token_endpoint_auth_methods_supported"] == ["none"]


def test_not_available_in_single_user_mode(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    c = new_client()
    assert c.get("/.well-known/oauth-authorization-server").status_code == 404
    assert c.post("/oauth/register", json={}).status_code == 404


@pytest.mark.parametrize("uri", [
    CALLBACK,
    "https://claude.com/api/mcp/auth_callback",
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://chatgpt.com/connector/oauth/abc_DEF-123",
    "https://heinzel.danielschreiber.eu/api/apps/callback",
    "http://localhost:33418/callback",
    "http://127.0.0.1/cb?x=1",
    "http://localhost",
])
def test_allowed_redirect_uris(uri):
    assert oauth.redirect_uri_allowed(uri)


@pytest.mark.parametrize("uri", [
    "https://claude.ai.evil.com/api/mcp/auth_callback",
    "https://claude.ai@evil.com/api/mcp/auth_callback",
    "https://evil.com/api/mcp/auth_callback",
    "http://claude.ai/api/mcp/auth_callback",
    "https://claude.ai/api/mcp/auth_callback#x",
    "https://claude.ai/api/mcp/auth_callback?x=1",
    "https://chatgpt.com/connector/oauth/../x",
    "https://heinzel.danielschreiber.eu/api/apps/callback/x",
    "http://heinzel.danielschreiber.eu/api/apps/callback",
    "https://chatgpt.com/connector/oauth/",
    "http://localhost@evil.com",
    "http://evil.com@localhost/cb",
    "http://localhost.evil.com/cb",
    "http://localhost:99999/cb",
    "http://localhost:abc/cb",
    "http://localhost\\@evil.com/cb",
    "http://localhost/cb\r\nX: y",
    "http://localhost/cb#frag",
    "myapp://callback",
    "",
])
def test_rejected_redirect_uris(uri):
    assert not oauth.redirect_uri_allowed(uri)


def test_register(world):
    c = new_client()
    r = c.post("/oauth/register", json={"redirect_uris": [CALLBACK],
                                        "client_name": "x" * 200})
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert len(body["client_name"]) == 80
    assert body["token_endpoint_auth_method"] == "none"
    assert "client_secret" not in body
    assert c.post("/oauth/register", json={"redirect_uris": [CALLBACK]}).json()[
        "client_name"] == "MCP client"
    for bad in ([], [CALLBACK, "https://evil.com/cb"], [CALLBACK] * 11, "x", [1]):
        r = c.post("/oauth/register", json={"redirect_uris": bad})
        assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri", bad
    assert c.post("/oauth/register", content=b"not json").status_code == 400
    r = c.post("/oauth/register", content=b"x" * (17 * 1024))
    assert r.status_code == 413


def test_register_limit(world, monkeypatch):
    monkeypatch.setattr(accounts, "MAX_UNUSED_OAUTH_CLIENTS", 2)
    first = register()
    second = register()
    third = register()  # never refused: the oldest unused one goes
    assert accounts.get_oauth_client(first) is None
    assert accounts.get_oauth_client(second) and accounts.get_oauth_client(third)


def test_foreign_origin_is_fine_for_register_and_token(world):
    foreign = {"Origin": "https://chatgpt.com"}
    r = new_client().post("/oauth/register", json={"redirect_uris": [CALLBACK]},
                          headers=foreign)
    assert r.status_code == 201
    r = new_client().post("/oauth/token", data={"grant_type": "x"}, headers=foreign)
    assert r.json()["error"] == "unsupported_grant_type"


# --- the flow ---------------------------------------------------------------

def test_flow_with_session(world, alice):
    client_id = register()
    page = alice.get("/oauth/authorize", params=auth_params(client_id))
    assert page.status_code == 200
    assert "Connect Claude" in page.text and "claude.ai" in page.text
    assert "Signed in as <strong>Alice</strong>" in page.text
    assert 'name="password"' not in page.text
    assert page.headers["x-frame-options"] == "DENY"
    assert page.headers["content-security-policy"] == "frame-ancestors 'none'"
    assert page.headers["referrer-policy"] == "same-origin"
    assert page.headers["cache-control"] == "no-store"

    r = alice.post("/oauth/authorize", headers=ORIGIN,
                   data={**auth_params(client_id), "decision": "allow"})
    target, query = redirected(r)
    assert target == CALLBACK
    assert query["state"] == "st4te" and query["iss"] == "http://testserver"

    r = exchange(client_id, query["code"])
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    tokens = r.json()
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    assert tokens["scope"] == "cards" and tokens["refresh_token"]
    assert ping(tokens["access_token"]).status_code == 200
    assert ping(tokens["access_token"], scheme="bearer").status_code == 200
    # only hashes are stored
    stored = {row[0] for row in sql("SELECT token_hash FROM oauth_tokens")}
    assert tokens["access_token"] not in stored
    assert tokens["refresh_token"] not in stored
    actions = [row[0] for row in sql("SELECT action FROM audit_log")]
    assert "oauth_granted" in actions


def test_flow_with_password(world):
    client_id = register()
    c = new_client()
    page = c.get("/oauth/authorize", params=auth_params(client_id))
    assert page.status_code == 200
    assert 'autocomplete="username"' in page.text
    assert 'autocomplete="current-password"' in page.text

    data = {**auth_params(client_id), "decision": "allow", "username": "alice"}
    r = c.post("/oauth/authorize", headers=ORIGIN,
               data={**data, "password": "wrong password"})
    assert r.status_code == 403 and "Wrong username or password." in r.text
    assert 'name="password"' in r.text and "location" not in r.headers

    r = c.post("/oauth/authorize", headers=ORIGIN, data={**data, "password": PW})
    _, query = redirected(r)
    assert c.cookies.get("bbm_session")
    assert exchange(client_id, query["code"]).status_code == 200


def test_allow_without_session_shows_login(world):
    client_id = register()
    r = new_client().post("/oauth/authorize", headers=ORIGIN,
                          data={**auth_params(client_id), "decision": "allow"})
    assert r.status_code == 200 and 'name="password"' in r.text
    assert sql("SELECT COUNT(*) FROM oauth_codes") == [(0,)]


def test_bad_client_or_redirect_never_redirects(world, alice):
    client_id = register()
    for params in (auth_params("unknown"),
                   auth_params(client_id, redirect_uri="https://evil.com/cb"),
                   auth_params(client_id,
                               redirect_uri="https://claude.com/api/mcp/auth_callback")):
        for r in (alice.get("/oauth/authorize", params=params),
                  alice.post("/oauth/authorize", headers=ORIGIN,
                             data={**params, "decision": "allow"})):
            assert r.status_code == 400 and "location" not in r.headers, r.text
            assert "text/html" in r.headers["content-type"]


@pytest.mark.parametrize("over,error", [
    ({"response_type": "token"}, "unsupported_response_type"),
    ({"code_challenge": ""}, "invalid_request"),
    ({"code_challenge": "short"}, "invalid_request"),
    ({"code_challenge_method": "plain"}, "invalid_request"),
    ({"resource": "https://evil.com/mcp"}, "invalid_target"),
])
def test_authorize_errors_redirect(world, alice, over, error):
    client_id = register()
    target, query = redirected(
        alice.get("/oauth/authorize", params=auth_params(client_id, **over)))
    assert target == CALLBACK and query["error"] == error
    assert query["state"] == "st4te" and query["iss"] == "http://testserver"


def test_loopback_port_is_ignored(world, alice):
    client_id = register(["http://localhost:1111/cb?a=1"])
    uri = "http://localhost:2222/cb?a=1"
    page = alice.get("/oauth/authorize", params=auth_params(client_id, redirect_uri=uri))
    assert page.status_code == 200
    assert "an app on this device" in page.text
    assert "Only continue if you just started this" in page.text
    r = alice.post("/oauth/authorize", headers=ORIGIN, data={
        **auth_params(client_id, redirect_uri=uri), "decision": "allow"})
    assert r.headers["location"].startswith(uri + "&code=")
    code = redirected(r)[1]["code"]
    assert exchange(client_id, code, redirect_uri=uri).status_code == 200
    other = alice.get("/oauth/authorize", params=auth_params(
        client_id, redirect_uri="http://localhost:2222/other"))
    assert other.status_code == 400


def test_deny(world, alice):
    client_id = register()
    r = alice.post("/oauth/authorize", headers=ORIGIN,
                   data={**auth_params(client_id), "decision": "deny"})
    target, query = redirected(r)
    assert target == CALLBACK and query["error"] == "access_denied"
    assert "code" not in query


def test_cross_origin_post_is_refused(world, alice):
    client_id = register()
    data = {**auth_params(client_id), "decision": "allow"}
    for headers in ({"Origin": "http://evil.example"}, {}):
        r = alice.post("/oauth/authorize", data=data, headers=headers)
        assert r.status_code == 403 and "location" not in r.headers
    assert sql("SELECT COUNT(*) FROM oauth_codes") == [(0,)]


def test_hostile_values_are_escaped(world, alice):
    hostile = '"><script>alert(1)</script>{{FORM}}'
    client_id = register(name=hostile)
    page = alice.get("/oauth/authorize",
                     params=auth_params(client_id, state=hostile, scope=hostile))
    assert page.status_code == 200
    assert "<script>alert(1)</script>" not in page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    assert page.text.count("<form") == 1


# --- token endpoint -----------------------------------------------------------

def test_token_errors(world, alice):
    client_id = register()
    cases = [
        ({}, 400, "invalid_request"),
        ({"grant_type": "password", "client_id": client_id}, 400, "unsupported_grant_type"),
        ({"grant_type": "refresh_token"}, 400, "invalid_request"),
        ({"grant_type": "refresh_token", "client_id": client_id}, 400, "invalid_request"),
        ({"grant_type": "refresh_token", "client_id": "nope", "refresh_token": "x"},
         401, "invalid_client"),
        ({"grant_type": "refresh_token", "client_id": client_id, "refresh_token": "x"},
         400, "invalid_grant"),
        ({"grant_type": "refresh_token", "client_id": client_id, "refresh_token": "x",
          "resource": "https://evil.com"}, 400, "invalid_target"),
    ]
    for data, status, error in cases:
        r = token_request(**data)
        assert r.status_code == status and r.json()["error"] == error, (data, r.text)


def test_wrong_pkce_does_not_consume_the_code(world, alice):
    client_id = register()
    code = get_code(alice, client_id)
    for verifier in ("w" * 43, "short"):
        r = exchange(client_id, code, verifier=verifier)
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert exchange(register(), code).status_code == 400  # another client
    assert exchange(client_id, code).status_code == 200


def test_code_reuse_revokes_the_grant(world, alice):
    client_id = register()
    code = get_code(alice, client_id)
    tokens = exchange(client_id, code).json()
    r = exchange(client_id, code)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert grant_revoked() == [True]
    assert ping(tokens["access_token"]).status_code == 401
    assert do_refresh(client_id, tokens["refresh_token"]).status_code == 400


def test_expired_code(world, alice):
    client_id = register()
    code = get_code(alice, client_id)
    sql("UPDATE oauth_codes SET expires_at=1")
    r = exchange(client_id, code)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_refresh_rotation_grace_and_late_reuse(world, alice):
    client_id, first = connect(alice)
    second = do_refresh(client_id, first["refresh_token"])
    assert second.status_code == 200, second.text
    assert second.json()["refresh_token"] != first["refresh_token"]
    assert ping(second.json()["access_token"]).status_code == 200
    # the response was lost: the same token again, shortly afterwards
    retry = do_refresh(client_id, first["refresh_token"])
    assert retry.status_code == 200, retry.text
    assert grant_revoked() == [False]
    # much later it is a stolen token
    sql("UPDATE oauth_tokens SET used_at=used_at-61 WHERE used_at IS NOT NULL")
    r = do_refresh(client_id, first["refresh_token"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert grant_revoked() == [True]
    assert ping(retry.json()["access_token"]).status_code == 401
    assert do_refresh(client_id, retry.json()["refresh_token"]).status_code == 400


def test_access_token_expires(world, alice):
    client_id, tokens = connect(alice)
    sql("UPDATE oauth_tokens SET expires_at=1 WHERE kind='access'")
    r = ping(tokens["access_token"])
    assert r.status_code == 401
    assert 'error="invalid_token"' in r.headers["www-authenticate"]
    assert do_refresh(client_id, tokens["refresh_token"]).status_code == 200


# --- what opens what ------------------------------------------------------------

def test_token_opens_only_mcp(world, alice):
    _, tokens = connect(alice)
    bearer = {"Authorization": "Bearer " + tokens["access_token"]}
    assert new_client().get("/api/decks", headers=bearer).status_code == 401
    assert new_client().get("/api/account/connections", headers=bearer).status_code == 401
    assert ping(tokens["refresh_token"]).status_code == 401
    # neither cookie nor Basic open /mcp
    assert alice.post("/mcp", json=PING, headers=ORIGIN).status_code == 401
    assert new_client().post("/mcp", json=PING, auth=("alice", PW)).status_code == 401


def test_401_challenge_header(world):
    r = new_client().post("/mcp", json=PING)
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    assert r.headers["www-authenticate"] == (
        'Bearer resource_metadata='
        '"http://testserver/.well-known/oauth-protected-resource/mcp", scope="cards"')
    r = ping("nonsense")
    assert r.status_code == 401
    assert r.headers["www-authenticate"].endswith('error="invalid_token"')


# --- revocation -------------------------------------------------------------------

def test_password_change_revokes(world, alice, ben):
    client_id, tokens = connect(ben)
    pending = get_code(ben, client_id)
    r = ben.post("/api/account/password", headers=ORIGIN,
                 json={"current": PW2, "new": PW3})
    assert r.status_code == 200
    assert ping(tokens["access_token"]).status_code == 401
    assert do_refresh(client_id, tokens["refresh_token"]).status_code == 400
    assert exchange(client_id, pending).status_code == 400


def test_disable_revokes_and_enable_does_not_restore(world, alice, ben):
    client_id, tokens = connect(ben)
    ben_id = accounts.get_account_by_key("ben")["id"]
    assert ping(tokens["access_token"]).status_code == 200
    for action in ("disable", "enable"):
        r = alice.post(f"/api/admin/accounts/{ben_id}/{action}", headers=ORIGIN)
        assert r.status_code == 200
        assert ping(tokens["access_token"]).status_code == 401
        assert do_refresh(client_id, tokens["refresh_token"]).status_code == 400


def test_connections_list_and_delete_only_own(world, alice, ben):
    _, ben_tokens = connect(ben)
    _, alice_tokens = connect(alice)
    body = ben.get("/api/account/connections").json()
    assert body["mcp_url"] == "http://testserver/mcp"
    assert len(body["connections"]) == 1
    conn = body["connections"][0]
    assert set(conn) == {"id", "client_name", "redirect_host", "created_at", "last_used_at"}
    assert conn["client_name"] == "Claude" and conn["redirect_host"] == "claude.ai"
    foreign = alice.get("/api/account/connections").json()["connections"][0]["id"]
    r = ben.delete(f"/api/account/connections/{foreign}", headers=ORIGIN)
    assert r.status_code == 404
    assert ping(alice_tokens["access_token"]).status_code == 200
    r = ben.delete(f"/api/account/connections/{conn['id']}", headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert ping(ben_tokens["access_token"]).status_code == 401
    assert ben.get("/api/account/connections").json()["connections"] == []
    r = ben.delete(f"/api/account/connections/{conn['id']}", headers=ORIGIN)
    assert r.status_code == 404


# --- fixed tokens (#1957) -----------------------------------------------------------

def create_token(client, name="My phone"):
    r = client.post("/api/account/connections", headers=ORIGIN, json={"name": name})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def test_fixed_token_opens_only_mcp(world, alice):
    body = create_token(alice)
    token = body["token"]
    assert token.startswith("bbm_")
    assert ping(token).status_code == 200
    bearer = {"Authorization": "Bearer " + token}
    assert new_client().get("/api/decks", headers=bearer).status_code == 401
    assert new_client().get("/api/account/connections", headers=bearer).status_code == 401
    r = new_client().post("/api/account/connections", json={}, headers={**ORIGIN, **bearer})
    assert r.status_code == 401
    # it is not a refresh token
    r = do_refresh(register(), token)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    r = do_refresh("token", token)
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"
    assert ping(token).status_code == 200
    # only the hash is stored, one access token and no refresh token
    assert sql("SELECT token_hash, kind FROM oauth_tokens") == [
        (hashlib.sha256(token.encode()).hexdigest(), "access")]
    assert "oauth_granted" in [row[0] for row in sql("SELECT action FROM audit_log")]


def test_fixed_token_listed_and_disconnected_only_by_its_account(world, alice, ben):
    body = create_token(ben)
    token = body["token"]
    assert [(c["client_name"], c["redirect_host"]) for c in body["connections"]] == [
        ("My phone", "token")]
    assert ben.get("/api/account/connections").json()["connections"] == body["connections"]
    assert alice.get("/api/account/connections").json()["connections"] == []
    grant_id = body["connections"][0]["id"]
    r = alice.delete(f"/api/account/connections/{grant_id}", headers=ORIGIN)
    assert r.status_code == 404 and ping(token).status_code == 200
    r = ben.delete(f"/api/account/connections/{grant_id}", headers=ORIGIN)
    assert r.status_code == 200
    assert ping(token).status_code == 401
    assert ben.get("/api/account/connections").json()["connections"] == []


def test_password_change_revokes_fixed_token(world, alice, ben):
    token = create_token(ben)["token"]
    r = ben.post("/api/account/password", headers=ORIGIN,
                 json={"current": PW2, "new": PW3})
    assert r.status_code == 200
    assert ping(token).status_code == 401
    assert ben.get("/api/account/connections").json()["connections"] == []


def test_fixed_token_needs_login(world):
    r = new_client().post("/api/account/connections", json={"name": "x"}, headers=ORIGIN)
    assert r.status_code == 401
    assert sql("SELECT COUNT(*) FROM oauth_grants") == [(0,)]


def test_fixed_token_blank_name_gets_the_default(world, alice):
    body = create_token(alice, name=" \x00 ")
    assert body["connections"][0]["client_name"] == "MCP client"


def test_oauth_grant_with_expired_refresh_token_is_not_listed(world, alice):
    _, tokens = connect(alice)
    sql("UPDATE oauth_tokens SET expires_at=1 WHERE kind='refresh'")
    assert ping(tokens["access_token"]).status_code == 200
    assert alice.get("/api/account/connections").json()["connections"] == []


# --- migration -----------------------------------------------------------------

def test_version_2_control_database_is_upgraded(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(path))
    accounts.set_control_setting("keep", "me")
    conn = sqlite3.connect(path)
    for table in ("oauth_tokens", "oauth_grants", "oauth_codes", "oauth_clients"):
        conn.execute(f"DROP TABLE {table}")
    conn.execute("PRAGMA user_version=2")
    conn.commit()
    conn.close()
    accounts._ready.discard(os.path.abspath(path))
    accounts.insert_oauth_client(client_id="c", client_name="n",
                                 redirect_uris=[CALLBACK])
    assert accounts.get_oauth_client("c")["redirect_uris"] == [CALLBACK]
    assert accounts.get_control_setting("keep") == "me"
    assert sql("PRAGMA user_version") == [(accounts.SCHEMA_VERSION,)]
