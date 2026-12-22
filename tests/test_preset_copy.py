"""Issue #1885/#1900: complete preset copies, name rules, rename and delete."""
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
    assert database.get_preset(other)["name"] == "Other"
    # own name in another case is not a duplicate
    assert client.put(url, json={"name": "OTHER"}).status_code == 200
    assert client.put(url, json={"name": "  Renamed "}).json()["name"] == "Renamed"


def _count_presets():
    return len(database.list_presets())


def _new_deck_preset_id(name, lang):
    return database.get_deck(database.get_or_create_deck_path(name, lang=lang))["preset_id"]


def _state():
    conn = database.get_db()
    state = {
        table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2")]
        for table in ("deck_presets", "decks", "lang_presets",
                      "category_presets", "preset_category_overrides")
    }
    conn.close()
    return state


def test_migration_adopts_the_name_matched_preset_once(env):
    conn = database.get_db()
    conn.execute("DROP TABLE lang_presets")
    conn.commit()
    conn.close()
    es = database.insert_preset({**database.default_preset(), "name": "Español"})

    database.init_db()
    assert database.get_lang_preset("es")["id"] == es
    assert database.get_lang_preset("fr") is None

    database.update_preset(es, {"name": "Spanish"})
    # A later preset that takes the old name must not be adopted.
    database.insert_preset({**database.default_preset(), "name": "Français"})
    before = _count_presets()
    database.init_db()
    assert database.get_lang_preset("es")["id"] == es
    assert database.get_lang_preset("fr") is None
    assert _count_presets() == before


def test_renamed_language_preset_is_still_the_language_default(env):
    es = database.get_lang_preset("es", create=True)
    url = f"/api/presets/{es['id']}"
    assert client.put(url, json={"name": "Mine"}).status_code == 200
    before = _count_presets()
    assert _new_deck_preset_id("Español::New", "es") == es["id"]
    assert database.get_lang_preset("es", create=True)["id"] == es["id"]
    assert _count_presets() == before


def test_new_language_preset_avoids_a_taken_name(env):
    taken = database.clone_preset(env["src"], "español")
    es = database.get_lang_preset("es", create=True)
    assert es["id"] != taken
    assert es["name"] == "Español 2"


def test_delete_with_replacement_moves_everything(env):
    src = env["src"]
    default_id = database.get_default_preset()["id"]
    es = database.get_lang_preset("es", create=True)["id"]
    deck = database.get_or_create_deck_path("Español::Test", lang="es")
    database.set_category_preset("es", "listening", es)
    database.set_category_override(es, "creating", {"new_per_day": 2})

    r = client.delete(f"/api/presets/{es}", params={"replacement_id": src})
    assert r.status_code == 200
    assert database.get_preset(es) is None
    assert database.get_deck(deck)["preset_id"] == src
    assert database.get_lang_preset("es")["id"] == src
    assert database.get_category_binding("es", "listening") is None
    assert database.get_category_overrides(es) == {}
    assert database.get_default_preset()["id"] == default_id

    r = client.delete(f"/api/presets/{default_id}", params={"replacement_id": src})
    assert r.status_code == 200
    assert database.get_default_preset()["id"] == src
    assert database.get_preset(default_id) is None


def test_delete_unused_preset_drops_its_bindings(env):
    database.set_category_preset("zh", "creating", env["src"])
    assert client.delete(f"/api/presets/{env['src']}").status_code == 200
    assert database.get_category_binding("zh", "creating") is None
    assert database.get_category_overrides(env["src"]) == {}


@pytest.mark.parametrize("use", ["deck", "trashed deck", "default", "language default"])
def test_delete_of_a_used_preset_needs_a_replacement(env, use):
    target = env["src"]
    if use == "default":
        database.set_default_preset(target)
    elif use == "language default":
        target = database.get_lang_preset("es", create=True)["id"]
    else:
        deck = database.get_or_create_deck_path("Daily::Test", lang="zh")
        database.assign_preset_to_deck(deck, target)
        if use == "trashed deck":
            conn = database.get_db()
            conn.execute("UPDATE decks SET deleted_at = datetime('now') WHERE id = ?", (deck,))
            conn.commit()
            conn.close()
    before = _state()
    r = client.delete(f"/api/presets/{target}")
    assert r.status_code == 409
    assert "choose a replacement" in r.json()["detail"]
    assert _state() == before


@pytest.mark.parametrize("replacement", ["itself", "unknown"])
def test_delete_rejects_a_bad_replacement(env, replacement):
    database.set_category_preset("zh", "creating", env["src"])
    replacement_id = env["src"] if replacement == "itself" else 99999
    before = _state()
    r = client.delete(f"/api/presets/{env['src']}", params={"replacement_id": replacement_id})
    assert r.status_code == 409
    assert _state() == before


def test_the_last_preset_cannot_be_deleted(env):
    default_id = database.get_default_preset()["id"]
    for p in database.list_presets():
        if p["id"] != default_id:
            database.delete_preset(p["id"], default_id)
    r = client.delete(f"/api/presets/{default_id}")
    assert r.status_code == 409
    assert r.json()["detail"] == "The last preset cannot be deleted"
    assert database.get_preset(default_id)


def test_deleting_an_unknown_preset_is_404(env):
    assert client.delete("/api/presets/99999").status_code == 404


def test_list_reports_bindings_and_language_defaults(env):
    database.get_lang_preset("es", create=True)
    database.set_category_preset("zh", "creating", env["src"])
    database.set_category_preset("es", "listening", env["src"])
    presets = _by_name()
    assert sorted(presets["Source"]["bindings"], key=lambda b: b["lang"]) == [
        {"lang": "es", "category": "listening"},
        {"lang": "zh", "category": "creating"},
    ]
    assert presets["Source"]["lang_defaults"] == []
    assert presets["Español"]["lang_defaults"] == ["es"]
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
