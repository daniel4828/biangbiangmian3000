"""Retired story modes (#1748): knowledge/podcast/contextsummary are gone.

Core guarantees:
- Asking for a retired mode answers with a clean HTTP 400 JSON error (no 500).
- Historical stories generated in a retired mode still display via GET
  /api/story (the stored gen_params are only data, nothing imports the removed
  modules).
"""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient
import database
import importer
import main
import routes.story as story_routes

client = TestClient(main.app)

ENTRY_你好 = {"type": "vocabulary", "simplified": "你好", "pinyin": "nǐ hǎo",
               "english": "hello", "pos": "intj", "hsk": "1"}


def write_yaml(tmp_path, name, entries):
    import yaml
    d = tmp_path / "Kouyu"
    d.mkdir(exist_ok=True)
    (d / name).write_text(yaml.dump({"entries": entries}, allow_unicode=True))


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setattr(database.core, "DB_PATH", str(db_file))
    database.init_db()
    return db_file


@pytest.fixture
def populated_db(tmp_db, tmp_path):
    write_yaml(tmp_path, "words.yaml", [ENTRY_你好])
    importer.import_all(str(tmp_path))
    return next(d["id"] for d in database.get_all_decks() if d["name"] == "Kouyu")


@pytest.mark.parametrize("mode", ["knowledge", "podcast", "contextsummary"])
def test_retired_mode_is_a_clean_400(populated_db, mode):
    r = client.get(f"/api/story/{populated_db}/listening", params={"mode": mode})
    assert r.status_code == 400
    assert r.json()


@pytest.mark.parametrize("mode", ["knowledge", "podcast", "contextsummary"])
def test_historical_story_in_retired_mode_still_displays(populated_db, mode):
    deck_id = populated_db
    card = story_routes._get_cards_for_story(deck_id, "listening")[0]
    today = database.anki_today().isoformat()
    database.create_story(
        today, "listening", deck_id,
        [{"position": 0, "sentence_zh": "你好出现在这一集里。", "sentence_en": "",
          "word_ids": [card["word_id"]]}],
        prompt_text=f"{mode} mode — episode 1",
        gen_params={"mode": mode, "episode_id": 1, "max_hsk": 3, "model": None,
                   "topic": None, "grammar_focus": None, "grammar_pct": 75,
                   "chapter_ids": None, "articles": None, "lang": "zh",
                   "origin": None, "batch_size": None},
        lang="zh")

    r = client.get(f"/api/story/{deck_id}/listening")
    assert r.status_code == 200
    body = r.json()
    assert body is not None
    assert len(body["sentences"]) == 1
    assert body["sentences"][0]["sentence_zh"] == "你好出现在这一集里。"
