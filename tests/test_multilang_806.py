"""Tests for issue #806: one scheduling preset per language, and the
Chinese-only story-mode gate. (The knowledge/book-mode sentence generation
tests that used to live here went with the generator, #1748.)

The preset half guards a specific past mistake (CLAUDE.md's #629 postmortem):
every Chinese deck is bound to preset id=2, and retuning the wrong preset once
already cost three weeks. French/Spanish decks therefore get their own preset
instead of sharing Chinese's.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database
import languages


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


def test_chinese_only_story_modes_stay_gated_by_language():
    assert languages.get_lang_config("fr")["features"]["extended_story_modes"] is False
    assert languages.get_lang_config("zh")["features"]["extended_story_modes"] is True


# ---------------------------------------------------------------------------
# One scheduling preset per language
# ---------------------------------------------------------------------------

def _preset_name(deck_id):
    deck = database.get_deck(deck_id)
    return next(p["name"] for p in database.list_presets() if p["id"] == deck["preset_id"])


def test_french_decks_get_their_own_preset(tmp_db):
    zh_deck, _ = database.get_or_create_daily_deck("2026-08-19", "zh")
    fr_deck, _ = database.get_or_create_daily_deck("2026-08-19", "fr")
    es_deck, _ = database.get_or_create_daily_deck("2026-08-19", "es")

    zh_preset = database.get_deck(zh_deck)["preset_id"]
    fr_preset = database.get_deck(fr_deck)["preset_id"]
    es_preset = database.get_deck(es_deck)["preset_id"]

    assert fr_preset != zh_preset
    assert es_preset != zh_preset
    assert fr_preset != es_preset
    assert _preset_name(fr_deck) == "Français"
    assert _preset_name(es_deck) == "Español"

    # The Chinese deck still uses the default preset — nothing about zh's
    # scheduling binding may change (#629).
    assert database.get_deck(zh_deck)["preset_id"] == zh_preset
    zh_deck2, _ = database.get_or_create_daily_deck("2026-08-20", "zh")
    assert database.get_deck(zh_deck2)["preset_id"] == zh_preset


def test_language_preset_is_created_once(tmp_db):
    a, _ = database.get_or_create_daily_deck("2026-08-19", "fr")
    b, _ = database.get_or_create_daily_deck("2026-08-20", "fr")
    saved = database.get_or_create_saved_deck("fr")

    ids = {database.get_deck(d)["preset_id"] for d in (a, b, saved)}
    assert len(ids) == 1
    assert sum(1 for p in database.list_presets() if p["name"] == "Français") == 1
