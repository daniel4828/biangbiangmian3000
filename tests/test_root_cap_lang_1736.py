"""#1736: Das Neu/Tag-Limit der Wurzel (All = Chinesisch-Preset) gilt nur fuer
Blaetter in der Sprache der Wurzel. Franzoesisch/Spanisch haben ihr eigenes
Sprach-Preset (das, was das Zahnrad zeigt), auch ohne (Sprache, Kategorie)-Bindung.
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import database
import main
from test_browse_lang import _entry


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, 'DB_PATH', str(tmp_path / 'rootcap.db'))
    database.init_db()
    database.get_or_create_deck("All")
    from database.decks import _invalidate_locked_deck_cache
    _invalidate_locked_deck_cache()


def _find(nodes, name):
    for n in nodes:
        if n.get('name') == name:
            return n
        found = _find(n.get('children') or [], name)
        if found:
            return found
    return None


def _set_all_presets(n):
    conn = database.get_db()
    conn.execute('UPDATE deck_presets SET new_per_day=?', (n,))
    conn.commit()
    conn.close()


def _set_lang_preset(lang, n):
    preset = database.get_lang_preset(lang, create=True)
    conn = database.get_db()
    conn.execute('UPDATE deck_presets SET new_per_day=? WHERE id=?', (n, preset['id']))
    conn.commit()
    conn.close()


def _leaves(lang, prefix, n_decks=3, per_deck=5, word_prefix='w'):
    today = database.anki_today().isoformat()
    leaves, cards = [], []
    for d in range(n_decks):
        parent = database.get_or_create_deck_path(f'{prefix}::Tag{d}', lang=lang)
        leaf = database.get_or_create_category_decks(parent, f'Tag{d}')['listening']
        leaves.append(leaf)
        for i in range(per_deck):
            cards.append(database.insert_card(
                _entry(f'{word_prefix}{d}x{i}', lang), 'listening', leaf,
                state='new', due=today))
    return leaves, cards


def _introduce_today(card_id):
    tomorrow = (database.anki_today() + timedelta(days=2)).isoformat()
    conn = database.get_db()
    conn.execute("UPDATE cards SET state='learning', due=? WHERE id=?",
                 (tomorrow + 'T10:00:00', card_id))
    conn.execute("INSERT INTO review_log(card_id, rating, reviewed_at) VALUES (?,3,?)",
                 (card_id, database.anki_today().isoformat() + ' 12:00:00'))
    conn.commit()
    conn.close()


def _new(cards):
    return [c for c in cards if c['state'] == 'new']


def test_french_cap_comes_from_french_preset_not_all_root():
    root = database.get_all_deck_id()
    fr, _ = _leaves('fr', 'Français', word_prefix='mot')
    _set_all_presets(2)
    _set_lang_preset('fr', 10)

    assert database.count_due_multi(fr, 'listening', root_deck_id=root)['new'] == 10
    queue = database.get_due_cards_multi(fr, 'listening', root_deck_id=root)
    assert len(_new(queue)) == 10


def test_changing_french_preset_changes_result():
    root = database.get_all_deck_id()
    fr, _ = _leaves('fr', 'Français', word_prefix='mot')
    _set_all_presets(2)
    _set_lang_preset('fr', 4)

    assert database.count_due_multi(fr, 'listening', root_deck_id=root)['new'] == 4
    assert len(_new(database.get_due_cards_multi(fr, 'listening', root_deck_id=root))) == 4

    _set_lang_preset('fr', 7)
    assert database.count_due_multi(fr, 'listening', root_deck_id=root)['new'] == 7
    assert len(_new(database.get_due_cards_multi(fr, 'listening', root_deck_id=root))) == 7


def test_chinese_still_capped_by_all_root():
    root = database.get_all_deck_id()
    zh, cards = _leaves('zh', 'Daily', word_prefix='ci')
    _set_all_presets(3)

    assert database.count_due_multi(zh, 'listening', root_deck_id=root)['new'] == 3
    assert len(_new(database.get_due_cards_multi(zh, 'listening', root_deck_id=root))) == 3

    _introduce_today(cards[0])
    assert database.count_due_multi(zh, 'listening', root_deck_id=root)['new'] == 2
    assert len(_new(database.get_due_cards_multi(zh, 'listening', root_deck_id=root))) == 2


def test_mixed_languages_each_use_their_own_cap():
    root = database.get_all_deck_id()
    zh, _ = _leaves('zh', 'Daily', word_prefix='ci')
    fr, _ = _leaves('fr', 'Français', word_prefix='mot')
    _set_all_presets(2)
    _set_lang_preset('fr', 10)

    ids = zh + fr
    assert database.count_due_multi(ids, 'listening', root_deck_id=root)['new'] == 2 + 10
    queue = database.get_due_cards_multi(ids, 'listening', root_deck_id=root)
    new = _new(queue)
    assert len(new) == 12
    fr_set = set(fr)
    assert sum(1 for c in new if c['deck_id'] in fr_set) == 10
    assert sum(1 for c in new if c['deck_id'] not in fr_set) == 2


def test_api_decks_all_row_french_pill_uses_french_cap():
    _leaves('fr', 'Français', word_prefix='mot')
    _set_all_presets(2)
    _set_lang_preset('fr', 10)

    client = TestClient(main.app)
    all_deck = _find(client.get('/api/decks').json(), 'All')
    assert all_deck['lang_cat_counts']['fr']['listening']['new'] == 10
