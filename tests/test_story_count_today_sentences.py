"""#1817: /api/story/{deck}/{cat}/count reports how many cards already have a
sentence from today's stories (drives the "use today's sentences?" prompt)."""

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient
import database
import database.core
import main
from routes import story as story_routes

client = TestClient(main.app)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "t.db"))
    database.init_db()
    today = database.anki_today().isoformat()
    deck = database.get_or_create_deck("CountDeck")
    conn = database.get_db()
    for w in ("生态", "认真", "空白"):
        conn.execute("INSERT INTO entries (word_zh, lang, definition) VALUES (?, 'zh', 'x')", (w,))
    conn.commit()
    ids = {r["word_zh"]: r["id"] for r in conn.execute("SELECT id, word_zh FROM entries")}
    conn.close()

    def sent(zh, wid, pos=0):
        return {"position": pos, "sentence_zh": zh, "sentence_en": "", "sentence_de": "",
                "word_ids": [wid]}
    database.create_story("2000-01-01", "reading", deck,
                          [sent("旧的生态。", ids["生态"]), sent("旧的认真。", ids["认真"], 1)],
                          gen_params={"mode": "story"})
    database.create_story(today, "reading", deck, [sent("今天的生态。", ids["生态"])],
                          gen_params={"mode": "story"})
    cards = [{"id": i, "word_id": ids[w], "word_zh": w, "word_lang": "zh",
              "category": "reading", "note_type": "vocabulary"}
             for i, w in enumerate(("生态", "认真", "空白"), start=1)]
    monkeypatch.setattr(story_routes, "_get_cards_for_story", lambda d, c, lang=None: cards)
    return deck, ids


def test_count_reports_today_sentences(setup):
    deck, _ = setup
    r = client.get(f"/api/story/{deck}/reading/count?lang=zh").json()
    assert r["count"] == 3
    assert r["today_sentences"] == 1


def test_count_words_with_sentence_on_empty_list(setup):
    assert database.count_words_with_sentence_on([], "2000-01-01") == 0
