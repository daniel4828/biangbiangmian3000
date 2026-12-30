from unittest.mock import patch

import ai
import database
import importer
import lang_detect
import tts


def test_english_card(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "english.db"))
    database.init_db()
    database.apply_onboarding(["en"], 5)
    assert database.get_enabled_langs() == ["zh", "en"]
    with patch("ai._call_api", return_value=ai._ENTRY_YAML_EXAMPLE_EN):
        content = ai.generate_word_entry_yaml("borrow", lang="en")
    deck = database.get_or_create_deck_path("English::Test", lang="en")
    result = importer.import_yaml_content(content, deck)
    assert result["imported"] == 1, result
    entry = database.get_word_by_zh("borrow")
    assert entry["lang"] == "en"
    assert entry["hsk_level"] == 2
    example = database.get_word_examples(entry["id"])[0]
    assert example["example_zh"] == "Can I borrow your pen?"
    assert example["example_de"] == "Kann ich mir deinen Stift ausleihen?"
    assert tts.voice_for("en").startswith("en-")


def test_english_target():
    assert lang_detect.looks_like_language("Can I borrow your pen?", "en")
    assert not lang_detect.looks_like_language("Kann ich mir deinen Stift ausleihen?", "en")
    for prompt in (ai._dictionary_prompt("borrow", "en"), ai._dictionary_rules("en")):
        assert "English dictionary" in prompt
        assert "German or English input" not in prompt
