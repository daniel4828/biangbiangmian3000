"""#1942: new cards per day in three scopes (preset / this deck / today only) and
parent decks as gates. Queue, review header and home page must agree."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import database
import main
from test_browse_lang import _entry
from test_root_cap_lang_1736 import _find, _introduce_today, _new, _set_all_presets

CAT = 'listening'


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, 'DB_PATH', str(tmp_path / 'limits.db'))
    database.init_db()
    database.get_or_create_deck("All")
    from database.decks import _invalidate_locked_deck_cache
    _invalidate_locked_deck_cache()
    _set_all_presets(3)


def _deck(path, n=5, lang='zh', cat=CAT):
    """(deck id, category leaf id, card ids) with n new cards."""
    today = database.anki_today().isoformat()
    deck = database.get_or_create_deck_path(path, lang=lang)
    leaf = database.get_or_create_category_decks(deck, path.split('::')[-1])[cat]
    cards = [database.insert_card(_entry(f'{path}{i}', lang), cat, leaf, state='new', due=today)
             for i in range(n)]
    return deck, leaf, cards


def _leaves(root, lang=None):
    return [d for d, c in database.cards._leaf_decks_with_category(root, lang=lang) if c == CAT]


def _numbers(root, lang=None):
    """The number of new cards of a session from `root`, asked in every way."""
    ids = _leaves(root, lang)
    client = TestClient(main.app)
    tree = client.get('/api/decks').json()
    name = database.get_deck(root)['name']
    node = _find(tree, name)
    home = node['lang_cat_counts'][lang] if lang else node['cat_counts']
    params = {'lang': lang} if lang else {}
    out = {
        'queue': len(_new(database.get_due_cards_multi(ids, CAT, root_deck_id=root))),
        'mixed queue': len(_new(database.get_due_cards_any_cat(root, lang=lang))),
        'header': database.count_due_multi(ids, CAT, root_deck_id=root)['new'],
        'mixed header': database.count_due_any_cat(root, lang=lang)['new'],
        'by category': database.count_due_by_category(root, lang=lang)[CAT]['new'],
        'home pill': home[CAT]['new'],
        'home total': (node['lang_counts'][lang] if lang else node['counts'])['new'],
        'today': client.get(f'/api/today/{root}/{CAT}', params=params).json()['counts']['new'],
    }
    assert len(set(out.values())) == 1, out
    return out['queue']


def _leaf_new(leaf):
    queue = len(_new(database.get_due_cards(leaf, CAT)))
    assert database.count_due(leaf, CAT)['new'] == queue
    counts, _ = database.count_due_all_decks()
    assert counts[(leaf, CAT)]['new'] == queue
    return queue


def test_nothing_set_keeps_the_preset():
    _deck('P::a')
    _deck('P::b')
    parent = database.get_or_create_deck_path('P')
    assert database.load_new_limits() == {}
    assert _numbers(parent) == 3


def test_deck_number_raises_only_that_deck():
    a, leaf_a, _ = _deck('P::a')
    _, leaf_b, _ = _deck('P::b')
    database.set_new_limit(CAT, 'deck', 4, deck_id=a)
    assert (_leaf_new(leaf_a), _leaf_new(leaf_b)) == (4, 3)
    assert _numbers(a) == 4


def test_today_beats_deck_and_expires():
    a, leaf, _ = _deck('P::a')
    database.set_new_limit(CAT, 'deck', 4, deck_id=a)
    database.set_new_limit(CAT, 'today', 1, deck_id=a)
    assert _leaf_new(leaf) == 1
    conn = database.get_db()
    conn.execute("UPDATE new_card_limits SET today_date = ?",
                 ((database.anki_today() - timedelta(days=1)).isoformat(),))
    conn.commit()
    conn.close()
    assert _leaf_new(leaf) == 4
    assert database.get_new_limits(deck_id=a)['rows'][0]['today'] is None
    database.set_new_limit(CAT, 'today', 0, deck_id=a)
    assert _leaf_new(leaf) == 0
    database.set_new_limit(CAT, 'today', None, deck_id=a)
    database.set_new_limit(CAT, 'deck', None, deck_id=a)
    assert _leaf_new(leaf) == 3
    assert database.load_new_limits() == {}


def test_parent_lets_only_a_part_through():
    _, leaf_a, _ = _deck('P::a')
    _deck('P::b')
    parent = database.get_or_create_deck_path('P')
    database.set_new_limit(CAT, 'today', 2, deck_id=parent)
    assert _numbers(parent) == 2
    assert _leaf_new(leaf_a) == 3  # studied on its own, a child keeps its number


def test_parent_cannot_force_more_than_the_children_give():
    _deck('P::a')
    _deck('P::b')
    parent = database.get_or_create_deck_path('P')
    database.set_new_limit(CAT, 'today', 100, deck_id=parent)
    assert _numbers(parent) == 6


def test_middle_deck_is_a_gate_from_above():
    _deck('G::P::a')
    _deck('G::P::b')
    _deck('G::c')
    grand = database.get_or_create_deck_path('G')
    database.set_new_limit(CAT, 'deck', 1, deck_id=database.get_or_create_deck_path('G::P'))
    database.set_new_limit(CAT, 'deck', 50, deck_id=grand)
    assert _numbers(grand) == 1 + 3
    database.set_new_limit(CAT, 'today', 2, deck_id=grand)
    assert _numbers(grand) == 2


def test_introduced_cards_use_up_the_gate():
    _, _, cards = _deck('P::a')
    _deck('P::b')
    parent = database.get_or_create_deck_path('P')
    database.set_new_limit(CAT, 'today', 4, deck_id=parent)
    _introduce_today(cards[0])
    assert _numbers(parent) == 3


def test_single_leaf_still_obeys_the_grandparent():
    _deck('G::P::a')
    grand = database.get_or_create_deck_path('G')
    database.set_new_limit(CAT, 'today', 1, deck_id=grand)
    assert _numbers(grand) == 1


@pytest.mark.parametrize('lang,other', [('zh', 'es'), ('es', 'zh')])
def test_language_row(lang, other):
    for lg in ('zh', 'es'):
        for d in 'ab':
            _deck(f'{lg}root::{lg}{d}', lang=lg)
    root = database.get_all_deck_id()
    before = _numbers(root, other)
    assert _numbers(root, lang) == 3
    database.set_new_limit(CAT, 'today', 5, lang=lang)   # above the preset of the row
    assert _numbers(root, lang) == 5
    database.set_new_limit(CAT, 'today', 50, lang=lang)  # the decks give 3 each
    assert _numbers(root, lang) == 6
    database.set_new_limit(CAT, 'today', 1, lang=lang)
    assert _numbers(root, lang) == 1
    assert _numbers(root, other) == before


def test_daily_target_uses_the_number_of_the_language_row():
    """The automatic refill never adds cards the row would hide."""
    today = database.anki_today().isoformat()
    saved = database.get_or_create_deck_path('Saved', lang='zh')
    for i in range(6):
        database.insert_card(_entry(f'存{i}', 'zh'), CAT, saved, state='suspended', due=today)
    database.set_daily_target_settings('zh', enabled=True, target=5)
    database.set_new_limit(CAT, 'today', 2, lang='zh')
    assert database.ensure_daily_targets('zh') == 2


def test_api():
    a, _, _ = _deck('P::a')
    client = TestClient(main.app)
    url = '/api/new-limits'
    pick = lambda r: next(x for x in r.json()['rows'] if x['category'] == CAT)
    row = pick(client.get(url, params={'deck_id': a}))
    assert (row['category'], row['preset'], row['deck'], row['today'], row['effective']) \
        == (CAT, 3, None, None, 3)
    put = lambda **b: client.put(url, json={'category': CAT, **b})
    assert pick(put(deck_id=a, scope='today', value=2))['effective'] == 2
    assert pick(put(lang='zh', scope='deck', value=9))['deck'] == 9
    assert pick(put(deck_id=a, scope='today', value=None))['effective'] == 3
    # The preset scope changes this category only.
    assert pick(put(deck_id=a, scope='preset', value=7))['preset'] == 7
    pid = database.get_deck(a)['preset_id']
    assert database.get_preset(pid)['new_per_day'] == 3
    assert database.get_category_overrides(pid)[CAT]['new_per_day'] == 7
    for bad in (dict(deck_id=a, scope='deck', value=-1), dict(deck_id=a, scope='deck', value=True),
                dict(deck_id=a, scope='deck', value=1.5), dict(deck_id=a, scope='x', value=1),
                dict(deck_id=a, scope='preset', value=None), dict(scope='deck', value=1),
                dict(deck_id=a, lang='zh', scope='deck', value=1),
                dict(lang='xx', scope='deck', value=1),
                dict(deck_id=a, scope='deck', value=1, category='x')):
        assert put(**bad).status_code == 400, bad
    assert client.get(url, params={'deck_id': 99999}).status_code == 404
