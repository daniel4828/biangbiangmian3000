"""Issue #1885: complete preset copies, preset name rules, protected defaults."""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import main

client = TestClient(main.app)

MIX = {"learning": [0, 50], "review": [20, 80], "new": [50, 100]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    src = database.insert_preset(
        {**database.default_preset(), "name": "Source", "learning_steps": "7m 9m"}
    )
    database.update_preset(src, {"queue_mix": MIX, "new_review_order_override": "new_first"})
    conn = database.get_db()
    conn.execute("UPDATE deck_presets SET enable_probation = 1 WHERE id = ?", (src,))
    conn.commit()
    conn.close()
    database.set_category_override(src, "creating", {"new_per_day": 3, "learning_steps": "2m"})
    database.set_category_override(src, "listening", {"reviews_per_day": 44})
    return {"src": src}


def _copyable(preset_id):
    return {k: v for k, v in database.get_preset(preset_id).items()
            if k not in ("id", "name", "is_default")}


def _by_name():
    return {p["name"]: p for p in client.get("/api/presets").json()}


def test_clone_copies_every_column_and_override(env):
    r = client.post("/api/presets", params={"name": "  Copy  ", "clone_from_id": env["src"]})
    assert r.status_code == 200
    copy = r.json()
    assert copy["name"] == "Copy"
    assert copy["id"] != env["src"]
    assert copy["is_default"] == 0
    assert copy["queue_mix"] is not None
    assert _copyable(copy["id"]) == _copyable(env["src"])
    assert database.get_category_overrides(copy["id"]) == database.get_category_overrides(env["src"])


def test_changing_the_copy_leaves_the_source_untouched(env):
    before = (database.get_preset(env["src"]), database.get_category_overrides(env["src"]))
    copy = database.clone_preset(env["src"], "Copy")
    database.update_preset(copy, {"learning_steps": "1m", "queue_mix": None})
    database.set_category_override(copy, "creating", {"new_per_day": 99})
    database.delete_category_override(copy, "listening")
    assert (database.get_preset(env["src"]),
            database.get_category_overrides(env["src"])) == before


def test_cloning_a_default_preset_does_not_copy_the_default_flag(env):
    default = database.get_default_preset()
    copy = database.clone_preset(default["id"], "Copy of default")
    assert database.get_preset(copy)["is_default"] == 0
    assert database.get_default_preset()["id"] == default["id"]


def test_unknown_clone_source_is_404(env):
    r = client.post("/api/presets", params={"name": "Nope", "clone_from_id": 99999})
    assert r.status_code == 404
    assert "Nope" not in _by_name()


@pytest.mark.parametrize("name,status", [
    ("   ", 400),
    ("source", 409),
    (" SOURCE ", 409),
    ("Español", 409),
    ("français", 409),
])
def test_create_name_rules(env, name, status):
    before = len(_by_name())
    r = client.post("/api/presets", params={"name": name, "clone_from_id": env["src"]})
    assert r.status_code == status
    assert len(_by_name()) == before


def test_rename_name_rules(env):
    other = database.clone_preset(env["src"], "Other")
    url = f"/api/presets/{other}"
    assert client.put(url, json={"name": " "}).status_code == 400
    assert client.put(url, json={"name": "SOURCE"}).status_code == 409
    assert client.put(url, json={"name": "Español"}).status_code == 409
    assert database.get_preset(other)["name"] == "Other"
    # own name in another case is not a duplicate
    assert client.put(url, json={"name": "OTHER"}).status_code == 200
    assert client.put(url, json={"name": "  Renamed "}).json()["name"] == "Renamed"


def test_language_preset_cannot_be_renamed(env):
    es = database.get_lang_preset("es", create=True)
    url = f"/api/presets/{es['id']}"
    r = client.put(url, json={"name": "Mine"})
    assert r.status_code == 409
    assert "cannot be renamed" in r.json()["detail"]
    # sending the unchanged name along with other fields still saves
    assert client.put(url, json={"name": "Español", "new_per_day": 7}).status_code == 200
    assert database.get_preset(es["id"])["new_per_day"] == 7


def test_default_preset_cannot_be_deleted(env):
    default = database.get_default_preset()
    r = client.delete(f"/api/presets/{default['id']}")
    assert r.status_code == 409
    assert r.json()["detail"] == "The default preset cannot be deleted"
    assert database.get_preset(default["id"])


def test_list_reports_bindings_and_language_root(env):
    database.get_lang_preset("es", create=True)
    database.set_category_preset("zh", "creating", env["src"])
    database.set_category_preset("es", "listening", env["src"])
    presets = _by_name()
    assert sorted(presets["Source"]["bindings"], key=lambda b: b["lang"]) == [
        {"lang": "es", "category": "listening"},
        {"lang": "zh", "category": "creating"},
    ]
    assert presets["Source"]["lang_root"] is None
    assert presets["Español"]["lang_root"] == "es"
    assert presets["Español"]["bindings"] == []


def test_renamed_built_in_presets_are_not_seeded_again(env):
    presets = _by_name()
    default_id = presets["Anki Default"]["id"]
    assert client.put(f"/api/presets/{default_id}", json={"name": "My default"}).status_code == 200
    assert client.put(f"/api/presets/{presets['Default']['id']}",
                      json={"name": "Plain"}).status_code == 200
    database.init_db()
    after = _by_name()
    assert "Anki Default" not in after
    assert "Default" not in after
    assert [p["id"] for p in after.values() if p["is_default"]] == [default_id]
