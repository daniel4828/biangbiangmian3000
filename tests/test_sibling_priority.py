"""Sibling priority per language: which card of a word keeps its day.

Default for every language: creating → listening → reading (Daniel 2026-12-14).
Changeable per language in Settings (app_settings.sibling_priority).
"""
import pytest
from fastapi.testclient import TestClient

import database
from database.sibling_priority import sibling_rank


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    conn = database.get_db()
    conn.execute("UPDATE deck_presets SET bury_quick_mode='all'")
    conn.commit()
    conn.close()


def _word(lang, word, states):
    day = database.anki_today().isoformat()
    daily, _ = database.get_or_create_daily_deck(day, lang)
    leaves = database.get_or_create_category_decks(daily, day)
    wid = database.insert_word({"word_zh": word, "lang": lang})
    cards = {cat: database.insert_card(wid, cat, leaves[cat], state=st, due=day)
             for cat, st in states.items()}
    return wid, cards, leaves


def test_default_is_creating_first(tmp_db):
    for lang in ("zh", "es", "fr"):
        assert database.get_sibling_priority(lang) == ("creating", "listening", "reading")


def test_set_and_validate(tmp_db):
    database.set_sibling_priority("es", ["listening", "creating", "reading"])
    assert database.get_sibling_priority("es") == ("listening", "creating", "reading")
    assert database.get_sibling_priority("zh") == ("creating", "listening", "reading")
    with pytest.raises(ValueError):
        database.set_sibling_priority("es", ["creating", "creating", "reading"])
    with pytest.raises(ValueError):
        database.set_sibling_priority("es", "creating,listening")


def test_rank_learning_always_wins():
    cr = {"creating": 0, "listening": 1, "reading": 2}
    assert sibling_rank("learning", "listening", 9, cr) < sibling_rank("review", "creating", 1, cr)
    # category beats review/new
    assert sibling_rank("new", "creating", 9, cr) < sibling_rank("review", "listening", 1, cr)


def test_story_suppression_keeps_creating(tmp_db):
    wid, cards, leaves = _word("zh", "生态", {"listening": "review", "creating": "review"})
    lst = {c["id"] for c in database.get_due_cards(leaves["listening"], "listening", sibling_suppression=True)}
    cre = {c["id"] for c in database.get_due_cards(leaves["creating"], "creating", sibling_suppression=True)}
    assert cards["listening"] not in lst
    assert cards["creating"] in cre


def test_per_language_override(tmp_db):
    database.set_sibling_priority("zh", ["listening", "reading", "creating"])
    wid, cards, leaves = _word("zh", "生态", {"listening": "review", "creating": "review"})
    lst = {c["id"] for c in database.get_due_cards(leaves["listening"], "listening", sibling_suppression=True)}
    cre = {c["id"] for c in database.get_due_cards(leaves["creating"], "creating", sibling_suppression=True)}
    assert cards["listening"] in lst
    assert cards["creating"] not in cre


def test_mixed_session_shows_only_winner(tmp_db):
    root = database.get_or_create_deck("All")
    daily = database.get_or_create_deck("Daily · test", parent_id=root)
    leaves = database.get_or_create_category_decks(daily, "Daily · test")
    day = database.anki_today().isoformat()
    wid = database.insert_word({"word_zh": "生态", "lang": "zh"})
    cards = {"listening": database.insert_card(wid, "listening", leaves["listening"], state="review", due=day),
             "creating": database.insert_card(wid, "creating", leaves["creating"], state="new", due=day)}
    ids = [c["id"] for c in database.get_due_cards_any_cat(root)]
    assert cards["creating"] in ids
    assert cards["listening"] not in ids
    from routes.story import story_count
    assert story_count(root, "unified", lang="zh")["count"] == 1


def test_api_roundtrip(tmp_db):
    import main
    client = TestClient(main.app)
    r = client.get("/api/sibling-priority")
    assert r.status_code == 200
    assert r.json()["orders"]["es"] == ["creating", "listening", "reading"]
    r = client.put("/api/sibling-priority", json={"lang": "es", "order": ["reading", "listening", "creating"]})
    assert r.status_code == 200
    assert r.json()["orders"]["es"] == ["reading", "listening", "creating"]
    assert client.put("/api/sibling-priority", json={"lang": "xx", "order": ["a"]}).status_code == 400
    assert client.put("/api/sibling-priority", json={"lang": "es", "order": ["a"]}).status_code == 400


def test_setting_read_once_per_language_not_per_card(tmp_db, monkeypatch):
    """Regression: `ranks.setdefault(lg, sibling_category_ranks(lg))` evaluated its
    argument for every card - one app_settings query each, ~0.4 s per review."""
    import database.sibling_priority as sp
    root = database.get_or_create_deck("All")
    daily = database.get_or_create_deck("Daily · test", parent_id=root)
    leaves = database.get_or_create_category_decks(daily, "Daily · test")
    day = database.anki_today().isoformat()
    for i in range(30):
        wid = database.insert_word({"word_zh": f"词{i}", "lang": "zh"})
        for cat in ("listening", "reading", "creating"):
            database.insert_card(wid, cat, leaves[cat], state="review", due=day)
    calls = []
    real = sp.get_app_setting
    monkeypatch.setattr(sp, "get_app_setting",
                        lambda key, *a: calls.append(key) or real(key, *a))
    database.get_due_cards_any_cat(root)
    database.count_due_any_cat(root)
    database.get_due_cards(leaves["listening"], "listening", sibling_suppression=True)
    # a handful of calls (one per function and language), never one per card
    assert 0 < len(calls) <= 6
