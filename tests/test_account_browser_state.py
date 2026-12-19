"""Browser state per account, server side (#1748, T42): /api/account in both
modes, Clear-Site-Data on logout, Cache-Control of API and static responses."""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

# Fixtures and helpers of the multi-user auth tests (invitation flow, tmp DBs).
from test_auth_routes import ORIGIN, alice, ben, new_client, world  # noqa: F401


def test_single_user_account_answers_multi_user_false(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    r = new_client().get("/api/account")
    assert r.status_code == 200
    assert r.json() == {"multi_user": False}


def test_multi_user_account_has_flag_id_and_username(world, alice):
    r = alice.get("/api/account")
    assert r.status_code == 200
    me = r.json()
    assert me["multi_user"] is True
    assert me["id"] and me["username"] == "alice"


def test_multi_user_without_session_is_401(world):
    assert new_client().get("/api/account").status_code == 401


def test_logout_sends_clear_site_data(world, ben):
    r = ben.post("/logout", headers=ORIGIN)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    header = r.headers["clear-site-data"]
    assert '"storage"' in header and '"cache"' in header


def test_api_responses_are_no_store_static_keeps_max_age(world, alice):
    r = alice.get("/api/decks")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    r = alice.get("/api/account")
    assert r.headers["cache-control"] == "no-store"
    r = alice.get("/static/js/account.js")
    assert r.status_code == 200
    assert "max-age=60" in r.headers["cache-control"]
