"""Tests for #1775: /api/browse-words pages over entries (newest first)."""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database
import main


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    # database.core.DB_PATH, never database.DB_PATH (#615).
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


def _entry(word: str, lang: str) -> int:
    return database.insert_word({
        "word_zh": word, "lang": lang, "pinyin": None, "definition": "",
        "pos": None, "hsk_level": None, "traditional": None, "definition_zh": None,
        "source": "test", "note_type": "vocabulary", "notes": None, "date_yaml": None,
        "source_sentence": None, "grammar_notes": None, "register": None,
        "definition_de": None, "definition_fr": None,
    })


@pytest.fixture
def client(tmp_db):
    deck_id = database.get_or_create_deck("Paging", lang="zh")
    ids = []
    for i in range(7):
        wid = _entry(f"词{i}", "zh")
        ids.append(wid)
        # Two cards on every word: a page must never split them.
        database.insert_card(wid, "listening", deck_id)
        database.insert_card(wid, "reading", deck_id)
    for i in range(3):
        _entry(f"mot{i}", "fr")
    c = TestClient(main.app)
    c.zh_ids = ids
    return c


def test_pages_cover_all_entries_once_newest_first(client):
    seen = []
    offset = 0
    while True:
        r = client.get(f"/api/browse-words?lang=zh&offset={offset}&limit=3").json()
        assert r["total"] == 7
        assert r["offset"] == offset
        if not r["words"]:
            break
        for w in r["words"]:
            assert len(w["cards"]) == 2
        seen.extend(w["id"] for w in r["words"])
        offset += 3
    assert seen == sorted(client.zh_ids, reverse=True)


def test_total_respects_lang(client):
    assert client.get("/api/browse-words?lang=fr&limit=10").json()["total"] == 3
    assert client.get("/api/browse-words?limit=10").json()["total"] == 10


def test_lang_filter_in_pages(client):
    r = client.get("/api/browse-words?lang=fr&limit=2").json()
    assert len(r["words"]) == 2
    assert all(w["word_zh"].startswith("mot") for w in r["words"])


def test_without_limit_still_a_list(client):
    words = client.get("/api/browse-words?lang=zh").json()
    assert isinstance(words, list)
    assert len(words) == 7
