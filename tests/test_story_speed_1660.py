"""#1660: story generation speed — cached clients, parallel translation,
dedupe of duplicate background generations."""
import asyncio
import time
from unittest.mock import MagicMock, patch

import pytest

import ai
import database
import routes.review as review_routes
import routes.story as story_routes


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


# --- client cache -------------------------------------------------------------

def test_openai_client_is_cached_with_timeout(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-1660")
    ai._client_cache.clear()
    c1 = ai._openai_client("gpt-6-luna")
    c2 = ai._openai_client("gpt-6-luna")
    assert c1 is c2
    assert c1.timeout == 120.0
    assert c1.max_retries == 1
    # a different key gets its own client
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-other")
    assert ai._openai_client("gpt-6-luna") is not c1
    ai._client_cache.clear()


def test_patched_sdk_class_never_sees_cached_client(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-1660")
    ai._client_cache.clear()
    real = ai._openai_client("gpt-6-luna")
    fake = MagicMock()
    with patch("openai.OpenAI", return_value=fake):
        assert ai._openai_client("gpt-6-luna") is fake
    assert ai._openai_client("gpt-6-luna") is real
    ai._client_cache.clear()


# --- parallel translation -------------------------------------------------------

def test_translate_story_sentences_tense_overrides_google(monkeypatch):
    monkeypatch.setattr(ai, "_tense_cues_active", lambda *a: True)
    parsed = [{"word_ids": [i], "sentence_zh": f"Frase {i}.", "verb_slot": "ind_pret:1s"}
              for i in range(20)]
    parsed[3].pop("verb_slot")  # not slotted -> keeps Google's German
    batch_sizes = []

    def fill(sentences, progress_key=None, lang="zh"):
        time.sleep(0.05)
        for s in sentences:
            s["sentence_de"] = "GOOGLE"

    def tense(items, model=None):
        batch_sizes.append(len(items))
        # item 5 of the whole list fails -> keeps Google's
        return [None if it["sentence"] == "Frase 5." else
                {"de": "TENSE " + it["sentence"], "why": "w"} for it in items]

    monkeypatch.setattr(ai, "_fill_translations", fill)
    monkeypatch.setattr(ai, "translate_tense_sentences", tense)
    ai._translate_story_sentences(parsed, progress_key=None, lang="es")

    assert sorted(batch_sizes) == [3, 8, 8]  # 19 slotted sentences, batches of 8
    for i, s in enumerate(parsed):
        if i in (3, 5):
            assert s["sentence_de"] == "GOOGLE"
        else:
            assert s["sentence_de"] == f"TENSE Frase {i}."
            assert s["tense_reason"] == "w"


def test_translate_story_sentences_propagates_cancel(monkeypatch):
    monkeypatch.setattr(ai, "_tense_cues_active", lambda *a: True)
    parsed = [{"word_ids": [1], "sentence_zh": "Hola.", "verb_slot": "ind_pres:1s"}]
    monkeypatch.setattr(ai, "_fill_translations", lambda *a, **k: None)

    def boom(items, model=None):
        raise ai.StoryCancelled("x")
    monkeypatch.setattr(ai, "translate_tense_sentences", boom)
    with pytest.raises(ai.StoryCancelled):
        ai._translate_story_sentences(parsed, lang="es")


# --- Again regen dedupe -----------------------------------------------------------

def test_again_regen_not_spawned_twice_for_same_word(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, target=None, daemon=None):
            self.target = target

        def start(self):
            started.append(self.target)

    monkeypatch.setattr(review_routes, "ai_disabled", lambda: False)
    monkeypatch.setattr(review_routes.threading, "Thread", FakeThread)
    fake_tasks = MagicMock()
    monkeypatch.setattr(review_routes, "tasks", fake_tasks)
    review_routes._again_inflight.clear()
    card = {"word_id": 4242, "word_zh": "x", "category": "reading", "deck_id": 1}
    review_routes._spawn_again_regen(card)
    review_routes._spawn_again_regen(dict(card, category="listening"))
    assert len(started) == 1
    assert fake_tasks.register.call_count == 1
    review_routes._again_inflight.clear()


# --- pregen dedupe ------------------------------------------------------------------

def test_pregen_skips_key_already_generating(tmp_db, monkeypatch):
    key = {"deck_id": 7, "category": "reading", "lang": "zh", "gen_params": {}}
    monkeypatch.setattr(database, "ensure_daily_targets", lambda *a, **k: False)
    monkeypatch.setattr(database, "get_recent_story_keys", lambda today: [key])
    monkeypatch.setattr(database, "get_pregen_config", lambda: [])
    monkeypatch.setattr(database, "get_active_story", lambda *a, **k: None)
    monkeypatch.setattr(story_routes, "ai_disabled", lambda: False)
    monkeypatch.setattr(story_routes, "_get_cards_for_story",
                        lambda *a, **k: [{"word_id": 1, "word_zh": "x"}])

    def must_not_run(*a, **k):
        raise AssertionError("generation must be skipped")
    monkeypatch.setattr(story_routes, "_generate_and_store", must_not_run)

    story_routes._generating.add("7/reading/zh")
    try:
        result = asyncio.run(story_routes.pregen_today())
    finally:
        story_routes._generating.discard("7/reading/zh")
    assert result["generated"] == [] and result["failed"] == []
