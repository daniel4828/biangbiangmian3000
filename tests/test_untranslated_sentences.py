"""Sentences without a German translation (#1939): Google sometimes hands the
Chinese sentence back, which must never be stored or shown as the translation."""

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import ai
import database
import database.core
import main
import routes.utils
import translator

client = TestClient(main.app)

ZH = "那家公司的董事会要开会。"
ECHO = "那家公司的董事会要开会."
DE = "Der Vorstand der Firma will tagen."


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    # database.core.DB_PATH, not database.DB_PATH — see conftest.py (#615).
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


@pytest.fixture(autouse=True)
def stubs(monkeypatch):
    """No network and no real AI: every door fails unless a test opens it."""
    def closed(*args, **kwargs):
        raise RuntimeError("closed")

    monkeypatch.setattr(translator, "_cooldowns", {})
    monkeypatch.setattr(translator, "translate_batch",
                        lambda texts, **kw: list(texts))
    monkeypatch.setattr(translator, "_google_json", closed)
    monkeypatch.setattr(routes.utils, "ai_disabled", lambda: False)
    monkeypatch.setattr(ai, "_call_api", closed)


def _make_sentence(sentence_de):
    deck_id = database.get_or_create_deck("EchoDeck")
    story_id = database.create_story(
        "2026-08-11", "reading", deck_id,
        [{"position": 0, "sentence_zh": ZH, "sentence_de": sentence_de}],
        lang="zh")
    return story_id, database.get_story_sentences(story_id)[0]["id"]


def _stored(sentence_id):
    conn = database.get_db()
    row = conn.execute("SELECT sentence_de FROM story_sentences WHERE id = ?",
                       (sentence_id,)).fetchone()
    conn.close()
    return row["sentence_de"]


@pytest.mark.parametrize("original, translated, source, expected", [
    (ZH, ECHO, "zh-CN", True),
    (ZH, DE, "zh-CN", False),
    (ZH, "", "zh-CN", True),
    ("", "", "zh-CN", False),
    ("Ayer hablé mucho.", "Ayer hablé mucho", "es", True),
    ("Madrid.", "Madrid.", "es", False),
])
def test_looks_untranslated(original, translated, source, expected):
    assert translator.looks_untranslated(original, translated, source, "de") is expected


def test_echo_is_repaired_by_google_json(monkeypatch):
    monkeypatch.setattr(translator, "_google_json", lambda text, source, target: DE)
    assert translator.translate_sentences([ZH]) == [DE]


def test_echo_is_repaired_by_ai_when_google_json_fails(monkeypatch):
    monkeypatch.setattr(ai, "_call_api", lambda *a, **kw: f"1\t{DE}")
    assert translator.translate_sentences([ZH]) == [DE]


def test_total_failure_gives_empty_string_not_the_original():
    assert translator.translate_sentences([ZH, ""]) == ["", ""]


def test_stored_echo_reads_as_empty(tmp_db):
    story_id, sentence_id = _make_sentence(ECHO)
    assert database.get_story_sentences(story_id)[0]["sentence_de"] == ""
    assert database.get_story_sentence(sentence_id)["sentence_de"] == ""
    database.set_sentence_starred(sentence_id, True)
    assert database.get_starred_sentences()[0]["sentence_de"] == ""


def test_api_translates_once_and_stores(tmp_db, monkeypatch):
    _, sentence_id = _make_sentence(ECHO)
    calls = []

    def google(text, source, target):
        calls.append(text)
        return DE

    monkeypatch.setattr(translator, "_google_json", google)
    for _ in range(2):
        r = client.post(f"/api/story-sentence/{sentence_id}/translation")
        assert r.status_code == 200
        assert r.json() == {"sentence_de": DE}
    assert calls == [ZH]
    assert _stored(sentence_id) == DE


def test_api_failure_is_502_and_leaves_the_row(tmp_db):
    _, sentence_id = _make_sentence(ECHO)
    r = client.post(f"/api/story-sentence/{sentence_id}/translation")
    assert r.status_code == 502
    assert _stored(sentence_id) == ECHO


def test_api_unknown_sentence_404(tmp_db):
    assert client.post("/api/story-sentence/99999/translation").status_code == 404
