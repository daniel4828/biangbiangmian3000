"""#1655: a card whose word is not in today's story must not show a sentence
from an older story (another topic); /api/sentence-for-word writes a fresh one."""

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
    monkeypatch.setattr(story_routes, "ai_disabled", lambda: False)
    today = database.anki_today().isoformat()
    deck = database.get_or_create_deck("StaleDeck")
    conn = database.get_db()
    conn.execute("INSERT INTO entries (word_zh, lang, definition) VALUES ('hablar','zh','x')")
    conn.commit()
    wid = conn.execute("SELECT id FROM entries WHERE word_zh='hablar'").fetchone()["id"]
    conn.close()
    card_id = database.insert_card(wid, "creating", deck)
    sent = lambda zh: {"position": 0, "sentence_zh": zh, "sentence_en": "", "sentence_de": "",
                       "word_ids": [wid]}
    database.create_story("2000-01-01", "unified", deck, [sent("Zeus alt.")],
                          gen_params={"mode": "story", "topic": "Zeus"})
    database.create_story(today, "unified", deck, [{"position": 0, "sentence_zh": "andere",
                          "sentence_en": "", "sentence_de": "", "word_ids": []}],
                          gen_params={"mode": "story", "topic": "Dusche"})
    return wid, card_id


def _cards(wid, card_id):
    return [{"id": card_id, "word_id": wid, "word_zh": "hablar", "deck_id": 1,
             "category": "creating", "note_type": "vocabulary"}]


def test_topup_generates_one_batch_in_todays_topic(setup, monkeypatch):
    wid, card_id = setup
    today = database.anki_today().isoformat()
    story = database.get_active_story(today, "unified", database.get_or_create_deck("StaleDeck"))
    story["sentences"] = database.get_story_sentences(story["id"])
    calls = []

    def fake_story(cards, **kw):
        calls.append(kw.get("topic"))
        return [{"word_ids": [cards[0]["word_id"]], "sentence_zh": "En la ducha hablo.",
                 "sentence_en": "", "sentence_de": "Unter der Dusche rede ich."}], "p"

    monkeypatch.setattr(story_routes, "_get_cards_for_story",
                        lambda d, c, lang=None: _cards(wid, card_id))
    monkeypatch.setattr(story_routes.ai, "generate_story", fake_story)
    story_routes._run_topup("k", story, story["deck_id"], "unified", "zh", today)
    assert calls == ["Dusche"]
    # the review card / fallback endpoint now get today's sentence, not Zeus
    r = client.get(f"/api/sentence-for-word/{wid}?card_id={card_id}").json()
    assert r["sentence"]["sentence_zh"] == "En la ducha hablo."
    # a second run finds nothing missing → no new AI call
    story_routes._run_topup("k", story, story["deck_id"], "unified", "zh", today)
    assert len(calls) == 1


def test_topup_skips_patched_fallback(setup, monkeypatch):
    wid, card_id = setup
    today = database.anki_today().isoformat()
    story = database.get_active_story(today, "unified", database.get_or_create_deck("StaleDeck"))
    story["sentences"] = []
    import languages
    monkeypatch.setattr(story_routes, "_get_cards_for_story",
                        lambda d, c, lang=None: _cards(wid, card_id))
    monkeypatch.setattr(story_routes.ai, "generate_story", lambda cards, **kw: (
        [{"word_ids": [wid], "sentence_zh": languages.fallback_sentence("hablar", "zh")}], "p"))
    monkeypatch.setattr(story_routes, "generate_sentence_for_word", lambda c, g: None)
    story_routes._run_topup("k2", story, story["deck_id"], "unified", "zh", today)
    assert database.get_again_sentence_for_word(wid, today) is None


def test_fallback_endpoint_never_generates(setup, monkeypatch):
    wid, card_id = setup
    def boom(*a, **k):
        raise AssertionError("must not generate synchronously")
    monkeypatch.setattr(story_routes, "generate_sentence_for_word", boom)
    monkeypatch.setattr(story_routes.ai, "generate_story", boom)
    r = client.get(f"/api/sentence-for-word/{wid}?card_id={card_id}").json()
    assert r["sentence"]["sentence_zh"] == "Zeus alt."


def test_without_card_id_old_behaviour(setup):
    wid, _ = setup
    r = client.get(f"/api/sentence-for-word/{wid}").json()
    assert r["sentence"]["sentence_zh"] == "Zeus alt."
