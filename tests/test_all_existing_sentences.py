"""#1723: All → "Use existing sentences": each due card gets the newest sentence
ever generated for its word (today's first, otherwise older). No AI call."""

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient
import database
import database.core
import main
from routes import story as story_routes

client = TestClient(main.app)


def _boom(*a, **k):
    raise AssertionError("must not generate")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "t.db"))
    database.init_db()
    monkeypatch.setattr(story_routes.ai, "generate_story", _boom)
    monkeypatch.setattr(story_routes, "generate_sentence_for_word", _boom)
    today = database.anki_today().isoformat()
    deck = database.get_or_create_deck("ExistDeck")
    conn = database.get_db()
    for w in ("生态", "认真", "空白"):
        conn.execute("INSERT INTO entries (word_zh, lang, definition) VALUES (?, 'zh', 'x')", (w,))
    conn.commit()
    ids = {r["word_zh"]: r["id"] for r in conn.execute("SELECT id, word_zh FROM entries")}
    conn.close()

    def sent(zh, wid, pos=0):
        return {"position": pos, "sentence_zh": zh, "sentence_en": "", "sentence_de": "",
                "word_ids": [wid]}
    # 生态: old + today → today wins. 认真: only old. 空白: never generated.
    database.create_story("2000-01-01", "unified", deck,
                          [sent("旧的生态。", ids["生态"]), sent("旧的认真。", ids["认真"], 1)],
                          gen_params={"mode": "story"})
    database.create_story(today, "unified", deck, [sent("今天的生态。", ids["生态"])],
                          gen_params={"mode": "story"})
    cards = [{"id": i, "word_id": ids[w], "word_zh": w, "word_lang": "zh",
              "category": "reading", "note_type": "vocabulary"}
             for i, w in enumerate(("生态", "认真", "空白"), start=1)]
    monkeypatch.setattr(story_routes, "_get_cards_for_story", lambda d, c, lang=None: cards)
    return deck, ids


def test_existing_prefers_today_then_older(setup):
    deck, ids = setup
    r = client.get(f"/api/story/{deck}/unified/existing?lang=zh").json()
    assert r["existing"] is True and r["id"] is None
    by_word = {s["word_ids"][0]: s["sentence_zh"] for s in r["sentences"]}
    assert by_word == {ids["生态"]: "今天的生态。", ids["认真"]: "旧的认真。"}
    assert [s["position"] for s in r["sentences"]] == [0, 1]
    assert all(s["tokens"] for s in r["sentences"])


def test_existing_writes_nothing(setup):
    deck, _ = setup
    conn = database.get_db()
    before = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    conn.close()
    client.get(f"/api/story/{deck}/unified/existing?lang=zh")
    conn = database.get_db()
    after = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    conn.close()
    assert before == after


def test_latest_sentence_skips_legacy_followups(setup):
    _, ids = setup
    conn = database.get_db()
    sid = conn.execute(
        "SELECT ss.id FROM story_sentences ss WHERE ss.sentence_zh='今天的生态。'").fetchone()[0]
    conn.execute("UPDATE story_sentences SET followup_word_id = ? WHERE id = ?", (ids["生态"], sid))
    conn.commit()
    conn.close()
    assert database.get_latest_sentence_for_word(ids["生态"])["sentence_zh"] == "旧的生态。"
    assert database.get_latest_sentences_for_words([ids["生态"]])[ids["生态"]]["sentence_zh"] == "旧的生态。"


def test_batch_matches_single_lookup(setup):
    """The batched lookup used by /existing picks the same sentence per word."""
    _, ids = setup
    batch = database.get_latest_sentences_for_words(list(ids.values()))
    for wid in ids.values():
        assert batch.get(wid) == database.get_latest_sentence_for_word(wid)
    assert ids["空白"] not in batch
