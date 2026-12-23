"""Issue #1924: write only the changed settings into other presets."""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import main

client = TestClient(main.app)

URL = "/api/presets/apply"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    ids = {}
    for name in ("One", "Two", "Untouched"):
        ids[name] = database.insert_preset({**database.default_preset(), "name": name})
        database.set_category_override(
            ids[name], "creating", {"new_per_day": 3, "learning_steps": "2m"})
        database.set_category_override(ids[name], "listening", {"new_per_day": 4})
    return ids


def _state():
    conn = database.get_db()
    state = {
        table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2")]
        for table in ("deck_presets", "preset_category_overrides")
    }
    conn.close()
    return state


def test_only_the_given_fields_change_in_the_listed_presets(env):
    before = {name: database.get_preset(i) for name, i in env.items()}
    untouched_overrides = database.get_category_overrides(env["Untouched"])
    fields = {"new_per_day": 77, "desired_retention": 0.85}

    r = client.post(URL, json={"preset_ids": [env["One"], env["Two"], env["One"]],
                               "fields": fields})

    assert r.status_code == 200
    assert r.json() == {"ok": True, "count": 2}
    for name in ("One", "Two"):
        assert database.get_preset(env[name]) == {**before[name], **fields}
    assert database.get_preset(env["Untouched"]) == before["Untouched"]
    assert database.get_category_overrides(env["Untouched"]) == untouched_overrides


def test_overrides_of_the_applied_field_are_cleared_and_others_stay(env):
    r = client.post(URL, json={"preset_ids": [env["One"]], "fields": {"new_per_day": 12}})
    assert r.status_code == 200
    overrides = database.get_category_overrides(env["One"])
    assert overrides["creating"] == {"learning_steps": "2m"}
    assert overrides.get("listening", {}) == {}


def test_unknown_preset_is_404_and_writes_nothing(env):
    before = _state()
    r = client.post(URL, json={"preset_ids": [env["One"], 99999],
                               "fields": {"new_per_day": 12}})
    assert r.status_code == 404
    assert _state() == before


@pytest.mark.parametrize("ids,fields", [
    (["One"], {"nonsense": 1}),
    (["One"], {"new_per_day": 12, "name": "Renamed"}),
    ([], {"new_per_day": 12}),
    (["One"], {}),
    (["One"], {"new_per_day": 12, "queue_mix": "not json"}),
])
def test_bad_input_is_400_and_writes_nothing(env, ids, fields):
    before = _state()
    r = client.post(URL, json={"preset_ids": [env[n] for n in ids], "fields": fields})
    assert r.status_code == 400
    assert _state() == before
