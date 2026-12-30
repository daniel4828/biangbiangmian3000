"""First-use onboarding of invited members (#1748, T62).

GET/POST /api/onboarding: who needs it, validation, the one-transaction write
(languages, new cards per day on the default and language presets, language deck
trees), idempotence, and that a member's onboarding never touches the owner's
settings. Synthetic data only, everything in tmp_path.
"""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import account_context
import database
import database.core as db_core
import main
import web_auth
from database import accounts

# Fixtures of the multi-user auth tests (invitation flow, tmp databases).
from test_auth_routes import ORIGIN, alice, ben, world  # noqa: F401


def in_account(username):
    return account_context.use(
        web_auth.to_context_account(accounts.get_account_by_key(username)))


def post(client, **body):
    return client.post("/api/onboarding", json=body, headers=ORIGIN)


def deck_names():
    conn = db_core.get_db()
    try:
        return {r["name"]: r["lang"] for r in conn.execute(
            "SELECT name, lang FROM decks WHERE deleted_at IS NULL").fetchall()}
    finally:
        conn.close()


def preset_new_per_day():
    conn = db_core.get_db()
    try:
        return {r["name"]: r["new_per_day"] for r in conn.execute(
            "SELECT name, new_per_day FROM deck_presets").fetchall()}
    finally:
        conn.close()


def snapshot():
    """Everything onboarding writes, as seen from the current account."""
    return {
        "disabled": database.get_disabled_langs(),
        "presets": preset_new_per_day(),
        "decks": deck_names(),
        "done": database.get_app_setting("onboarding_done"),
    }


# --- who needs it -----------------------------------------------------------------

def test_fresh_member_needs_onboarding(world, alice, ben):
    r = ben.get("/api/onboarding")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["needed"] is True
    assert body["has_cards"] is False and body["has_reviews"] is False
    assert set(body["langs"]) == {"zh", "es", "en"}          # French is off by default
    assert body["new_per_day"]["zh"] == 10             # beginner preset (R8)


def test_owner_never_needs_onboarding(world, alice):
    r = alice.get("/api/onboarding")
    assert r.status_code == 200
    assert r.json()["needed"] is False
    assert "langs" not in r.json()


def test_owner_cannot_post(world, alice):
    with in_account("alice"):
        before = snapshot()
    r = post(alice, langs=["zh"], new_per_day=5)
    assert r.status_code == 403
    with in_account("alice"):
        assert snapshot() == before


def test_single_user_mode_never_needs_onboarding(monkeypatch, tmp_path):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(db_core, "DB_PATH", str(tmp_path / "single.db"))
    database.init_db()
    c = TestClient(main.app, follow_redirects=False)
    r = c.get("/api/onboarding")
    assert r.status_code == 200
    assert r.json()["needed"] is False
    assert c.post("/api/onboarding", json={"langs": ["zh"], "new_per_day": 5},
                  headers=ORIGIN).status_code == 404
    assert database.get_app_setting("onboarding_done") is None


def test_member_with_entries_does_not_need_it(world, alice, ben):
    with in_account("ben"):
        conn = db_core.get_db()
        try:
            conn.execute("INSERT INTO entries (word_zh) VALUES ('Beispielwort')")
            conn.commit()
        finally:
            conn.close()
        before = snapshot()
    assert ben.get("/api/onboarding").json()["needed"] is False
    r = post(ben, langs=["zh"], new_per_day=5)
    assert r.status_code == 409
    with in_account("ben"):
        assert snapshot() == before            # existing data is never changed


def test_not_needed_after_post(world, alice, ben):
    assert ben.get("/api/onboarding").json()["needed"] is True
    assert post(ben, langs=["zh"], new_per_day=10).status_code == 200
    assert ben.get("/api/onboarding").json()["needed"] is False


# --- validation ---------------------------------------------------------------------

def test_post_validates_input_and_writes_nothing(world, alice, ben):
    with in_account("ben"):
        before = snapshot()
    bad = [
        {"langs": [], "new_per_day": 10},
        {"langs": ["xx"], "new_per_day": 10},
        {"langs": "zh", "new_per_day": 10},
        {"langs": [1], "new_per_day": 10},
        {"langs": ["zh"], "new_per_day": 7},
        {"langs": ["zh"], "new_per_day": "10"},
        {"langs": ["zh"], "new_per_day": True},
        {"langs": ["zh"]},
        {},
    ]
    for body in bad:
        r = ben.post("/api/onboarding", json=body, headers=ORIGIN)
        assert r.status_code == 400, f"{body} -> {r.status_code} {r.text}"
    with in_account("ben"):
        assert snapshot() == before
    assert ben.get("/api/onboarding").json()["needed"] is True


# --- what POST writes -----------------------------------------------------------------

def test_post_switches_languages_sets_presets_and_creates_deck_trees(world, alice, ben):
    r = post(ben, langs=["zh", "es"], new_per_day=20)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    with in_account("ben"):
        assert database.get_disabled_langs() == ["en", "fr"]
        presets = preset_new_per_day()
        assert presets[database.get_default_preset()["name"]] == 20
        assert presets["Español"] == 20
        assert "Français" not in presets
        decks = deck_names()
        assert decks["Daily"] == "zh" and decks["Español"] == "es"
        assert "Français" not in decks
        assert database.get_app_setting("onboarding_done") == "1"
    assert set(ben.get("/api/langs").json()) == {"zh", "es"}


def test_post_disables_the_languages_not_chosen(world, alice, ben):
    assert post(ben, langs=["zh"], new_per_day=5).status_code == 200
    with in_account("ben"):
        assert database.get_disabled_langs() == ["en", "es", "fr"]
        assert database.get_default_preset()["new_per_day"] == 5


def test_zh_cannot_be_switched_off(world, alice, ben):
    assert post(ben, langs=["fr"], new_per_day=10).status_code == 200
    with in_account("ben"):
        disabled = database.get_disabled_langs()
        assert "zh" not in disabled and "fr" not in disabled and "es" in disabled
        assert deck_names()["Français"] == "fr"
        assert preset_new_per_day()["Français"] == 10


def test_post_is_idempotent(world, alice, ben):
    assert post(ben, langs=["zh", "es"], new_per_day=10).status_code == 200
    with in_account("ben"):
        first = snapshot()
    assert post(ben, langs=["zh", "es"], new_per_day=10).status_code == 200
    with in_account("ben"):
        assert snapshot() == first
        count = len(deck_names())
    assert post(ben, langs=["es", "zh"], new_per_day=5).status_code == 200   # re-applies
    with in_account("ben"):
        assert len(deck_names()) == count
        assert preset_new_per_day()["Español"] == 5
        assert database.get_default_preset()["new_per_day"] == 5


def test_member_onboarding_leaves_the_owners_settings_alone(world, alice, ben):
    with in_account("alice"):
        before = snapshot()
    assert post(ben, langs=["zh", "es"], new_per_day=5).status_code == 200
    with in_account("alice"):
        assert snapshot() == before
        assert database.get_app_setting("onboarding_done") is None
    assert alice.get("/api/onboarding").json()["needed"] is False


def test_unauthenticated_requests_are_refused(world):
    c = TestClient(main.app, follow_redirects=False)
    assert c.get("/api/onboarding").status_code == 401
    assert c.post("/api/onboarding", json={"langs": ["zh"], "new_per_day": 5},
                  headers=ORIGIN).status_code == 401
