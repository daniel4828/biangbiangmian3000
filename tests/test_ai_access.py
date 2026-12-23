"""AI access from the settings page (#1911): API keys in .env and their routes.

Never the real .env and never the network: ENV_FILE points into tmp_path and the
provider check is stubbed (one test talks to a server on 127.0.0.1).
"""
import logging
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import anthropic
import httpx
import openai

import ai_access
import codex_login
from database import accounts
from routes import dictionary

# Fixtures and helpers of the multi-user auth tests (invitation flow, tmp DBs).
from test_auth_routes import (  # noqa: F401
    ORIGIN, PW2, alice, ben, logged_in, world,
)

NEW_KEY = "sk-new-1234567890abcdef"
OLD_KEY = "sk-old-1234567890abcdef"


@pytest.fixture(autouse=True)
def env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(ai_access, "ENV_FILE", path)
    for p in ai_access.PROVIDERS.values():
        monkeypatch.setenv(p["env"], "")  # records the original value for undo
        monkeypatch.delenv(p["env"])
    return path


def answer(monkeypatch, status):
    calls = []

    def fake(url, headers, timeout):
        calls.append((url, headers))
        if isinstance(status, Exception):
            raise status
        return status

    monkeypatch.setattr(ai_access, "_http_status", fake)
    return calls


# --- .env ------------------------------------------------------------------

def test_write_env_replaces_only_its_own_lines(env_file):
    env_file.write_bytes(b"# OPENAI_API_KEY=commented\nA=1  \r\n"
                         b"export OPENAI_API_KEY=old\nB='x y'\nOPENAI_API_KEY = dup\nC=3")
    os.chmod(env_file, 0o640)
    ai_access._write_env("OPENAI_API_KEY", "new")
    assert env_file.read_bytes() == (b"# OPENAI_API_KEY=commented\nA=1  \r\n"
                                     b"export OPENAI_API_KEY=new\nB='x y'\nC=3")
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o640
    assert os.listdir(env_file.parent).count(".env") == 1
    assert not [n for n in os.listdir(env_file.parent) if n.endswith(".tmp")]


def test_write_env_appends_and_creates_private_file(env_file):
    ai_access._write_env("QWEN_API_KEY", "q")
    assert env_file.read_bytes() == b"QWEN_API_KEY=q\n"
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    env_file.write_bytes(b"A=1")
    ai_access._write_env("QWEN_API_KEY", "q")
    assert env_file.read_bytes() == b"A=1\nQWEN_API_KEY=q\n"


def test_write_env_failure_leaves_no_temp_file(env_file, monkeypatch):
    env_file.write_bytes(b"A=1\n")
    before = set(os.listdir(env_file.parent))

    def boom(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        ai_access._write_env("QWEN_API_KEY", "q")
    assert env_file.read_bytes() == b"A=1\n"
    assert set(os.listdir(env_file.parent)) == before


# --- save and check --------------------------------------------------------

def test_rejected_key_changes_nothing(env_file, monkeypatch):
    env_file.write_text(f"OPENAI_API_KEY={OLD_KEY}\n")
    monkeypatch.setenv("OPENAI_API_KEY", OLD_KEY)
    answer(monkeypatch, 401)
    with pytest.raises(ai_access.KeyRejected) as e:
        ai_access.save_key("openai", NEW_KEY)
    assert str(e.value) == "OpenAI does not accept this key. Nothing was changed."
    assert env_file.read_text() == f"OPENAI_API_KEY={OLD_KEY}\n"
    assert os.environ["OPENAI_API_KEY"] == OLD_KEY


@pytest.mark.parametrize("status, state", [(200, "ok"), (503, "unclear")])
def test_accepted_key_updates_file_and_environment(env_file, monkeypatch, status, state):
    answer(monkeypatch, status)
    assert ai_access.save_key("openai", f"  {NEW_KEY}\n")["state"] == state
    assert env_file.read_text() == f"OPENAI_API_KEY={NEW_KEY}\n"
    assert os.environ["OPENAI_API_KEY"] == NEW_KEY


@pytest.mark.parametrize("bad", ["", "short", "with space 1234567890", "a" * 401,
                                 "sk-1234567890abcdef\nB=1", "sk-1234567890abcdef$("])
def test_bad_format_is_refused(env_file, monkeypatch, bad):
    calls = answer(monkeypatch, 200)
    with pytest.raises(ValueError):
        ai_access.save_key("openai", bad)
    assert not calls and not env_file.exists()


def test_check_mapping_and_headers(monkeypatch):
    assert ai_access.check_key("openai")["state"] == "missing"
    for status, state in ((200, "ok"), (401, "rejected"), (403, "unclear"), (302, "unclear"),
                          (OSError(NEW_KEY), "unclear"), (ValueError(NEW_KEY), "unclear")):
        answer(monkeypatch, status)
        result = ai_access.check_key("openai", NEW_KEY)
        assert result["state"] == state
        assert NEW_KEY not in result["detail"]
    calls = answer(monkeypatch, 200)
    ai_access.check_key("openai", NEW_KEY)
    ai_access.check_key("anthropic", NEW_KEY)
    assert calls[0][1] == {"Authorization": f"Bearer {NEW_KEY}"}
    assert calls[1][1] == {"x-api-key": NEW_KEY, "anthropic-version": "2023-06-01"}


def test_redirect_is_not_followed():
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/models"
        assert ai_access._http_status(url, {"Authorization": "Bearer x"}, 5) == 302
    finally:
        server.shutdown()
        server.server_close()
    assert paths == ["/models"]


def test_overview_shows_only_the_last_four(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", NEW_KEY)
    monkeypatch.setenv("QWEN_API_KEY", "tiny-key")
    rows = {r["id"]: r for r in ai_access.key_overview()}
    assert rows["openai"]["last4"] == "cdef" and rows["openai"]["configured"]
    assert rows["qwen"]["last4"] == "" and rows["qwen"]["configured"]
    assert not rows["zhipu"]["configured"]
    assert NEW_KEY not in str(rows)


# --- routes ----------------------------------------------------------------

def test_owner_replaces_a_key_without_leaking_it(world, alice, env_file, monkeypatch, caplog):
    answer(monkeypatch, 200)
    with caplog.at_level(logging.DEBUG):
        r = alice.put("/api/admin/ai-access/keys/openai", json={"key": NEW_KEY}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert r.json()["check"]["state"] == "ok"
    assert NEW_KEY not in r.text
    r = alice.get("/api/admin/ai-access")
    assert r.status_code == 200 and NEW_KEY not in r.text
    assert r.json()["codex"]["installed"] is False
    assert NEW_KEY not in caplog.text
    entries = accounts.list_audit()
    assert any(e["action"] == "ai_key_changed" and e["detail"] == "openai" for e in entries)
    assert NEW_KEY not in str(entries)


def test_route_errors(world, alice, env_file, monkeypatch):
    answer(monkeypatch, 401)
    url = "/api/admin/ai-access/keys/"
    r = alice.put(url + "openai", json={"key": NEW_KEY}, headers=ORIGIN)
    assert r.status_code == 400 and "Nothing was changed" in r.json()["detail"]
    assert NEW_KEY not in r.text
    assert alice.put(url + "openai", json={"key": 5}, headers=ORIGIN).status_code == 400
    assert alice.put(url + "nobody", json={"key": NEW_KEY}, headers=ORIGIN).status_code == 404
    assert alice.post("/api/admin/ai-access/check", json={}, headers=ORIGIN).status_code == 400
    assert alice.post("/api/admin/ai-access/codex-login", json={},
                      headers=ORIGIN).status_code == 400
    assert not env_file.exists()

    answer(monkeypatch, 200)

    def boom(*args):
        raise OSError("read-only")

    monkeypatch.setattr(ai_access, "_write_env", boom)
    r = alice.put(url + "openai", json={"key": NEW_KEY}, headers=ORIGIN)
    assert r.status_code == 500
    assert r.json()["detail"] == "The key could not be saved on the server."


def _assert_refused(client, monkeypatch):
    monkeypatch.setattr(codex_login, "start", lambda: pytest.fail("must not start"))
    for method, path, body in (
            ("GET", "/api/admin/ai-access", None),
            ("POST", "/api/admin/ai-access/check", {"target": "openai"}),
            ("PUT", "/api/admin/ai-access/keys/openai", {"key": NEW_KEY}),
            ("POST", "/api/admin/ai-access/codex-login", {"start": True}),
            ("GET", "/api/admin/ai-access/codex-login", None),
            ("DELETE", "/api/admin/ai-access/codex-login", None)):
        r = client.request(method, path, json=body, headers=ORIGIN)
        assert r.status_code == 403, f"{method} {path} -> {r.status_code}"


def test_member_and_admin_are_refused(world, alice, ben, env_file, monkeypatch):
    _assert_refused(ben, monkeypatch)
    ben_id = accounts.get_account_by_key("ben")["id"]
    r = alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    _assert_refused(logged_in("ben", PW2), monkeypatch)
    assert not env_file.exists()


@pytest.mark.parametrize("cls", [openai.AuthenticationError, anthropic.AuthenticationError])
def test_dictionary_error_event_explains_a_rejected_key(cls):
    response = httpx.Response(401, request=httpx.Request("GET", "http://provider.invalid"))
    error = cls(f"Incorrect API key provided: {OLD_KEY}", response=response, body=None)
    event = dictionary._error_event(error)
    assert event["detail"] == ai_access.friendly_error(error)
    assert "Settings › AI access" in event["detail"] and OLD_KEY not in event["detail"]
    assert dictionary._error_event(ValueError("bad answer"))["detail"] == "bad answer"
