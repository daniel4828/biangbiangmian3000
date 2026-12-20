"""#1793: a legacy `char_only:` component is linked to an already-known
character, so the Word Analysis block is not left bare."""

import pytest

import database
import importer


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    # Patch database.core.DB_PATH, not database.DB_PATH (issue #615).
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    return tmp_path


def _word(word_zh):
    return {
        "word_zh": word_zh, "pinyin": None, "definition": None, "pos": None,
        "hsk_level": 4, "traditional": None, "definition_zh": None,
        "source": "test", "note_type": "vocabulary",
        "source_sentence": None, "grammar_notes": None,
    }


def _component_id(parent_id):
    conn = database.get_db()
    row = conn.execute(
        "SELECT word_id FROM entry_components WHERE note_id = ?", (parent_id,)
    ).fetchone()
    conn.close()
    return row["word_id"]


def test_char_only_links_existing_character(tmp_db):
    database.upsert_character({
        "char": "挥", "traditional": "揮", "pinyin": "huī", "hsk_level": 4,
        "etymology": "Handradikal 扌 plus 军.", "other_meanings": "[]",
    })
    parent_id = database.insert_word(_word("挥手"))

    importer._process_char_only_component(
        {"char_only": "挥", "pinyin": "huī", "hsk": "4"}, parent_id, 0, "test")

    chars = database.get_word_characters(_component_id(parent_id))
    assert [c["char"] for c in chars] == ["挥"]


def test_char_only_without_known_character_stays_unlinked(tmp_db):
    parent_id = database.insert_word(_word("挥手"))

    importer._process_char_only_component(
        {"char_only": "挥", "pinyin": "huī", "hsk": "4"}, parent_id, 0, "test")

    assert database.get_word_characters(_component_id(parent_id)) == []
