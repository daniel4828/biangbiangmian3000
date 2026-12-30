"""Settings scope, Scenario H (#1748, T44): what one account changes in its
presets and day boundary never shows in another account. Synthetic data only."""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

# Fixtures and helpers of the multi-user auth tests (invitation flow, tmp DBs).
from test_auth_routes import ORIGIN, alice, ben, world  # noqa: F401


def _deck(client, name):
    r = client.post("/api/decks", params={"name": name}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_scenario_h_preset_and_day_boundary_are_per_account(world, alice, ben):
    a1 = _deck(alice, "A1")
    a2 = _deck(alice, "A2")
    # A2 gets a preset of its own, so it must not follow changes made for A1.
    own = alice.post("/api/presets", params={"name": "AliceOwn"}, headers=ORIGIN)
    assert own.status_code == 200, own.text
    r = alice.put(f"/api/decks/{a2}/preset/assign", params={"preset_id": own.json()["id"]},
                  headers=ORIGIN)
    assert r.status_code == 200, r.text
    a2_before = alice.get(f"/api/decks/{a2}/preset").json()

    b1 = _deck(ben, "B1")
    ben_preset_before = ben.get(f"/api/decks/{b1}/preset").json()
    ben_presets_before = ben.get("/api/presets").json()
    ben_hour_before = ben.get("/api/day-cutoff-hour").json()["hour"]

    new_hour = 3 if ben_hour_before != 3 else 4
    new_per_day = 33 if ben_preset_before["new_per_day"] != 33 else 34
    r = alice.put(f"/api/decks/{a1}/preset", json={"new_per_day": new_per_day}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    r = alice.put("/api/day-cutoff-hour", json={"hour": new_hour}, headers=ORIGIN)
    assert r.status_code == 200, r.text

    # Alice sees her changes ...
    assert alice.get(f"/api/decks/{a1}/preset").json()["new_per_day"] == new_per_day
    assert alice.get("/api/day-cutoff-hour").json()["hour"] == new_hour
    # ... her other deck (different preset) is unchanged ...
    assert alice.get(f"/api/decks/{a2}/preset").json() == a2_before
    # ... and Ben's presets and day boundary are untouched.
    assert ben.get(f"/api/decks/{b1}/preset").json() == ben_preset_before
    assert ben.get("/api/presets").json() == ben_presets_before
    assert ben.get("/api/day-cutoff-hour").json()["hour"] == ben_hour_before


def test_ui_language_is_per_account_and_independent_of_translation_language(world, alice, ben):
    path = "/api/ui-language"
    native = alice.get("/api/native-language").json()
    assert alice.get(path).json() == {"language": "de"}
    assert alice.put(path, json={"language": "en"}, headers=ORIGIN).status_code == 200
    assert alice.put(path, json={"language": "es"}, headers=ORIGIN).status_code == 422
    assert alice.get(path).json() == {"language": "en"}
    assert alice.get("/api/native-language").json() == native
    assert ben.get(path).json() == {"language": "de"}
    assert alice.put(path, json={"language": "de"}, headers=ORIGIN).status_code == 200
    assert alice.get(path).json() == {"language": "de"}
