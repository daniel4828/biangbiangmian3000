"""Daily target fills cards (not words or rating presses), in an isolated DB."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

import database
import main
from test_browse_lang import _entry


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, 'DB_PATH', str(tmp_path / 'target.db'))
    database.init_db()
    database.get_or_create_deck("All")
    from database.decks import _invalidate_locked_deck_cache
    _invalidate_locked_deck_cache()


def card(word, source='active', category='listening', lang='zh', **fields):
    wid = _entry(word, lang)
    if source == 'saved':
        did = database.get_or_create_saved_deck(lang)
    else:
        root = {'zh': 'Practice', 'es': 'Español::Practice'}.get(lang, 'Français::Practice')
        parent = database.get_or_create_deck_path(root, lang=lang)
        did = database.get_or_create_category_decks(parent, 'Practice')[category]
    cid = database.insert_card(wid, category, did, state='suspended' if source != 'active' else 'review',
                               due=database.anki_today().isoformat())
    if source == 'leech':
        fields.update(is_leech=1, pre_suspend_state='review', lapses=9, repetitions=20,
                      stability=30, difficulty=8, learning_again_count=10,
                      last_review='2020-01-01', leeched_at='2020-01-01')
    if fields:
        conn = database.get_db()
        conn.execute('UPDATE cards SET ' + ', '.join(k+'=?' for k in fields) + ' WHERE id=?',
                     [*fields.values(), cid])
        conn.commit()
        conn.close()
    return cid


def seed_active(n):
    return [card(f'已有卡{i}') for i in range(n)]


def test_fills_gap_by_frequency_alternating_and_resets_only_selected_card():
    seed_active(47)
    low_l = card('完全不存在的测试词语', 'leech')
    high_l = card('的', 'leech')
    high_s = card('我', 'saved')
    low_s = card('另外不存在的测试词语', 'saved')
    # Same word's other card must retain its scheduling.
    sibling = database.insert_card(database.get_card(high_l)['word_id'], 'creating',
                                   database.get_card(high_l)['deck_id'], state='review', due='2099-01-01')
    assert database.ensure_daily_target() == 3
    assert database.get_card(high_l)['state'] == 'new'
    assert database.get_card(high_s)['state'] == 'new'
    assert database.get_card(low_l)['state'] == 'new'
    assert database.get_card(low_s)['state'] == 'suspended'
    reset = database.get_card(high_l)
    for field in ('interval', 'repetitions', 'lapses', 'learning_again_count', 'is_leech', 'step_index', 'probation'):
        assert reset[field] == 0
    for field in ('stability', 'difficulty', 'last_review', 'leeched_at', 'pre_suspend_state', 'buried_until'):
        assert reset[field] is None
    assert database.get_card(sibling)['due'] == '2099-01-01'
    assert database.ensure_daily_target() == 0


def test_completed_cards_count_once_and_use_anki_day_boundary():
    active = seed_active(49)
    saved = card('我', 'saved')
    conn = database.get_db()
    reviewed = active[0]
    conn.execute("UPDATE cards SET due='2099-01-01' WHERE id=?", (reviewed,))
    boundary = datetime.combine(database.anki_today(), time(database.get_day_cutoff_hour()))
    # review_log is UTC; use the same local->UTC conversion as SQLite stats.
    for _ in range(3):
        conn.execute("INSERT INTO review_log(card_id, rating, reviewed_at) VALUES (?,3,datetime(?, 'utc'))",
                     (reviewed, (boundary + timedelta(hours=1)).isoformat(' ')))
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 1
    assert database.get_card(saved)['state'] == 'new'
    assert database.ensure_daily_target() == 0


def test_does_not_touch_ineligible_cards_and_handles_empty_source():
    seed_active(48)
    eligible = card('我', 'saved')
    disabled = card('的', 'leech', category='reading')
    buried = card('你', 'leech', buried_until=database.anki_today().isoformat())
    deleted = card('他', 'leech', deleted_at='2020-01-01')
    french = card('bonjour', 'saved', lang='fr')
    manual = card('她', state='suspended')
    assert database.ensure_daily_target() == 1
    assert database.get_card(eligible)['state'] == 'new'
    for cid in (disabled, buried, deleted, french, manual):
        assert database.get_card(cid)['state'] == 'suspended'


def test_fill_respects_leaf_and_root_caps():
    """#1412: aufgefüllte Karten unterliegen immer den normalen Limits."""
    conn = database.get_db()
    conn.execute('UPDATE deck_presets SET new_per_day=2')
    conn.commit()
    conn.close()
    for i in range(60):
        card(f'待学词{i}', 'saved')
    assert database.ensure_daily_target() == 2
    root = database.get_all_deck_id()
    assert len(database.get_due_cards_any_cat(root, lang='zh')) == 2
    assert database.count_due_any_cat(root, lang='zh')['new'] == 2
    assert database.ensure_daily_target() == 0


def test_disabled_setting_and_strict_api_boolean():
    candidate = card('我', 'saved')
    client = TestClient(main.app)
    assert client.get('/api/daily-target').json() == {'enabled': True, 'target': 50, 'creating_pct': None}
    assert client.put('/api/daily-target', json={'enabled': 'false'}).status_code == 400
    assert client.put('/api/daily-target', json={'enabled': False}).json() == {'enabled': False, 'target': 50, 'creating_pct': None}
    assert database.ensure_daily_target() == 0
    assert database.get_card(candidate)['state'] == 'suspended'
    assert client.put('/api/daily-target', json={'enabled': True}).status_code == 200
    client.get('/api/decks?lang=zh')
    assert database.get_card(candidate)['state'] == 'new'


def test_concurrent_fills_are_idempotent_and_preserve_alternation():
    seed_active(49)
    l1 = card('的', 'leech')
    s1 = card('我', 'saved')
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(lambda _: database.ensure_daily_target(), range(2)))
    assert sum(result) == 1
    assert database.get_card(l1)['state'] == 'new'
    # Add a new gap without serving the same source again.
    conn = database.get_db()
    conn.execute("UPDATE cards SET due='2099-01-01' WHERE id=(SELECT MIN(id) FROM cards WHERE state='review')")
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 1
    assert database.get_card(s1)['state'] == 'new'


def test_candidates_do_not_repeat_same_word_or_words_already_planned():
    seed_active(48)
    selected = card('我', 'leech')
    sibling = database.insert_card(database.get_card(selected)['word_id'], 'creating',
                                   database.get_card(selected)['deck_id'], state='suspended')
    conn = database.get_db()
    conn.execute('UPDATE cards SET is_leech=1 WHERE id=?', (sibling,))
    conn.commit()
    conn.close()
    extra = card('你', 'saved')
    assert database.ensure_daily_target() == 2
    assert database.get_card(selected)['state'] == 'new'
    assert database.get_card(extra)['state'] == 'new'
    assert database.get_card(sibling)['state'] == 'suspended'


def test_future_and_trashed_ancestor_decks_are_not_candidates_or_due():
    seed_active(49)
    future = card('的', 'leech')
    trash = card('我', 'leech')
    eligible = card('你', 'saved')
    day = (database.anki_today() + timedelta(days=1)).isoformat()
    future_deck, _ = database.get_or_create_daily_deck(day)
    future_leaf = database.get_or_create_category_decks(future_deck, day)['listening']
    trash_parent = database.get_or_create_deck_path('TrashParent')
    trash_leaf = database.get_or_create_category_decks(trash_parent, 'TrashParent')['listening']
    conn = database.get_db()
    conn.execute('UPDATE cards SET deck_id=? WHERE id=?', (future_leaf, future))
    conn.execute('UPDATE cards SET deck_id=? WHERE id=?', (trash_leaf, trash))
    conn.execute("UPDATE decks SET deleted_at='2020-01-01' WHERE id=?", (trash_parent,))
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 1
    assert database.get_card(eligible)['state'] == 'new'
    assert database.get_card(future)['state'] == 'suspended'
    assert database.get_card(trash)['state'] == 'suspended'


def test_new_day_uses_persisted_alternate_source_and_only_new_shortfall(monkeypatch):
    seed_active(49)
    l = card('的', 'leech')
    s = card('我', 'saved')
    assert database.ensure_daily_target() == 1
    assert database.get_card(l)['state'] == 'new'
    tomorrow = database.anki_today() + timedelta(days=1)
    import database.daily_target as target
    monkeypatch.setattr(target, 'anki_today', lambda: tomorrow)
    # Yesterday's new card is still due, so no new card is added.
    assert database.ensure_daily_target() == 0
    conn = database.get_db()
    conn.execute("UPDATE cards SET due='2099-01-01' WHERE id=?", (l,))
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 1
    assert database.get_card(s)['state'] == 'new'


def test_auto_review_consumes_ordinary_new_limit():
    seed_active(49)
    saved = card('我', 'saved')
    assert database.ensure_daily_target() == 1
    chosen = database.get_card(saved)
    wid = _entry('另一个普通词', 'zh')
    normal = database.insert_card(wid, 'listening', chosen['deck_id'], due=database.anki_today().isoformat())
    conn = database.get_db()
    conn.execute('UPDATE deck_presets SET new_per_day=1')
    conn.execute("UPDATE cards SET state='learning',due='2099-01-01' WHERE id=?", (saved,))
    conn.execute("INSERT INTO review_log(card_id,rating,reviewed_at) VALUES (?,3,?)",
                 (saved, database.anki_today().isoformat() + ' 12:00:00'))
    conn.commit()
    conn.close()
    assert database.get_due_cards(chosen['deck_id'], 'listening') == []
    assert database.count_due(chosen['deck_id'], 'listening')['new'] == 0


def test_auto_reservation_still_respects_future_locks_and_disabled_categories():
    cid = card('我', 'saved')
    assert database.ensure_daily_target() == 1
    original = database.get_card(cid)
    tomorrow = (database.anki_today() + timedelta(days=1)).isoformat()
    future, _ = database.get_or_create_daily_deck(tomorrow)
    leaf = database.get_or_create_category_decks(future, tomorrow)['listening']
    conn = database.get_db()
    conn.execute('UPDATE cards SET deck_id=? WHERE id=?', (leaf, cid))
    conn.commit()
    conn.close()
    assert database.daily_target_new_counts() == {}
    assert database.count_due_multi([original['deck_id'], leaf], 'listening', root_deck_id=database.get_all_deck_id())['new'] == 0
    conn = database.get_db()
    conn.execute('UPDATE cards SET deck_id=? WHERE id=?', (original['deck_id'], cid))
    conn.execute('UPDATE deck_presets SET listening_enabled=0')
    conn.commit()
    conn.close()
    assert database.daily_target_new_counts() == {}


def test_root_category_override_zero_blocks_the_fill():
    root = database.get_all_deck_id()
    conn = database.get_db()
    root_preset = conn.execute("INSERT INTO deck_presets(name,new_per_day,listening_enabled) VALUES('Root target test',20,1)").lastrowid
    conn.execute('UPDATE decks SET preset_id=? WHERE id=?', (root_preset, root))
    conn.execute('INSERT INTO preset_category_overrides(preset_id,category,new_per_day) VALUES(?,?,?)', (root_preset, 'listening', 0))
    conn.commit()
    conn.close()
    for i in range(10):
        card(f'普通新卡{i}', state='new')
    for i in range(55):
        card(f'收藏词{i}', 'saved')
    before = len(database.get_due_cards_any_cat(root, lang='zh'))
    assert database.ensure_daily_target() == 0
    assert len(database.get_due_cards_any_cat(root, lang='zh')) == before


def test_natural_siblings_that_will_be_buried_do_not_inflate_target():
    for i in range(25):
        cid = card(f'原有兄弟词{i}')
        c = database.get_card(cid)
        did = database.get_or_create_category_decks(database.get_deck(c['deck_id'])['parent_id'], 'Practice')['creating']
        database.insert_card(c['word_id'], 'creating', did, state='review', due=database.anki_today().isoformat())
    for i in range(30):
        card(f'补充词{i}', 'saved')
    assert database.ensure_daily_target() == 25
    assert database.count_due_any_cat(database.get_all_deck_id(), lang='zh')['new'] == 25
    assert database.ensure_daily_target() == 0


def test_due_tagged_leech_already_counts_as_scheduled_without_reset():
    seed_active(49)
    tagged = card('我', 'leech')
    saved = card('你', 'saved')
    conn = database.get_db()
    conn.execute("UPDATE cards SET state='review' WHERE id=?", (tagged,))
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 0
    assert database.get_card(tagged)['stability'] == 30
    assert database.get_card(tagged)['is_leech'] == 1
    assert database.get_card(saved)['state'] == 'suspended'


def test_disabled_chinese_language_never_promotes_candidates():
    cid = card('我', 'saved')
    database.set_app_setting('disabled_langs', '["zh"]')
    assert database.ensure_daily_target() == 0
    assert database.get_card(cid)['state'] == 'suspended'


def test_french_new_reviews_do_not_consume_chinese_new_allowance():
    conn = database.get_db()
    conn.execute('UPDATE deck_presets SET new_per_day=20')
    conn.commit()
    conn.close()
    for i in range(10):
        card(f'自然中文新词{i}', state='new')
    fr = [card(f'french{i}', lang='fr', due='2099-01-01') for i in range(20)]
    conn = database.get_db()
    for cid in fr:
        conn.execute("INSERT INTO review_log(card_id,rating,reviewed_at) VALUES(?,3,?)", (cid, database.anki_today().isoformat() + ' 12:00:00'))
    conn.commit()
    conn.close()
    for i in range(55):
        card(f'中文收藏词{i}', 'saved')
    # Limit 20: 10 natürliche + 10 aufgefüllte; Französisch verbraucht nichts davon.
    assert database.ensure_daily_target() == 10
    assert len(database.get_due_cards_any_cat(database.get_all_deck_id(), lang='zh')) == 20


def test_deck_bury_override_keeps_both_sibling_cards_in_daily_total():
    for i in range(25):
        cid = card(f'允许重复词{i}')
        c = database.get_card(cid)
        did = database.get_or_create_category_decks(database.get_deck(c['deck_id'])['parent_id'], 'Practice')['creating']
        database.insert_card(c['word_id'], 'creating', did, state='review', due=database.anki_today().isoformat())
    candidate = card('我', 'saved')
    conn = database.get_db()
    conn.execute("UPDATE decks SET bury_quick_mode='none' WHERE category IS NOT NULL")
    conn.commit()
    conn.close()
    assert database.ensure_daily_target() == 0
    assert database.get_card(candidate)['state'] == 'suspended'


# ── Spanish (#1386) ─────────────────────────────────────────────────────────

@pytest.fixture
def es_lexicon():
    import lexicon
    lexicon.inject('es', {'version': 1,
                          'lemmas': {'comer': {'r': 10}, 'tener': {'r': 20},
                                     'raro': {'r': 500}},
                          'forms': {}, 'verbs': {}})
    yield
    lexicon.clear_cache()


def _deck_row(card_id):
    conn = database.get_db()
    try:
        did = database.get_card(card_id)['deck_id']
        return dict(conn.execute('SELECT * FROM decks WHERE id=?', (did,)).fetchone())
    finally:
        conn.close()


def test_spanish_is_off_by_default(es_lexicon):
    for i in range(10):
        card(f'activa{i}', lang='es')
    leech = card('comer', 'leech', lang='es')
    saved = card('tener', 'saved', lang='es')
    assert database.get_daily_target_settings('es')['enabled'] is False
    assert database.get_daily_target_settings()['enabled'] is True
    assert database.ensure_daily_target('es') == 0
    assert database.ensure_daily_targets('es') == 0
    assert database.get_card(leech)['state'] == 'suspended'
    assert database.get_card(saved)['state'] == 'suspended'


def test_spanish_fill_alternates_by_lemma_frequency_and_leaves_chinese_alone(es_lexicon):
    database.set_daily_target_enabled(True, 'es')
    for i in range(48):
        card(f'activa{i}', lang='es')
    rare_leech = card('raro', 'leech', lang='es')
    top_leech = card('comer', 'leech', lang='es')
    top_saved = card('tener', 'saved', lang='es')
    unlisted_saved = card('palabrainexistente', 'saved', lang='es')
    zh_saved = card('我', 'saved')
    assert database.ensure_daily_target('es') == 2
    assert database.get_card(top_leech)['state'] == 'new'
    assert database.get_card(top_saved)['state'] == 'new'
    assert database.get_card(rare_leech)['state'] == 'suspended'
    assert database.get_card(unlisted_saved)['state'] == 'suspended'
    assert database.get_card(zh_saved)['state'] == 'suspended'
    deck = _deck_row(top_leech)
    assert deck['lang'] == 'es'
    assert deck['category'] == 'listening'
    conn = database.get_db()
    parent = conn.execute('SELECT * FROM decks WHERE id=?', (deck['parent_id'],)).fetchone()
    root = conn.execute('SELECT * FROM decks WHERE id=?', (parent['parent_id'],)).fetchone()
    conn.close()
    assert parent['name'] == database.anki_today().isoformat() and parent['lang'] == 'es'
    assert root['name'] == 'Español'
    assert database.ensure_daily_target('es') == 0
    assert database.daily_target_card_ids() >= {top_leech, top_saved}


def test_ensure_daily_targets_runs_chinese_as_before_and_all_languages(es_lexicon):
    seed_active(49)
    zh = card('我', 'saved')
    assert database.ensure_daily_targets(None) == 1
    assert database.get_card(zh)['state'] == 'new'
    database.set_daily_target_enabled(True, 'es')
    for i in range(49):
        card(f'activa{i}', lang='es')
    es = card('comer', 'leech', lang='es')
    assert database.ensure_daily_targets('multi') == 1
    assert database.get_card(es)['state'] == 'new'


def test_custom_target_count_per_language(es_lexicon):
    database.set_daily_target_count(30)
    seed_active(25)
    for i in range(10):
        card(f'待学{i}', 'saved')
    assert database.ensure_daily_target() == 5
    assert database.get_daily_target_settings('es')['target'] == 50
    database.set_daily_target_settings('es', enabled=True, target=12)
    for i in range(10):
        card(f'activa{i}', lang='es')
    for i in range(5):
        card(f'guardada{i}', 'saved', lang='es')
    assert database.ensure_daily_target('es') == 2
    # Lowering never removes cards already added.
    database.set_daily_target_count(5)
    assert database.ensure_daily_target() == 0
    assert database.get_daily_target_settings()['target'] == 5


def test_daily_target_count_api_validation():
    client = TestClient(main.app)
    assert client.put('/api/daily-target', json={'target': 30}).json() | {'creating_pct': None} == {'enabled': True, 'target': 30, 'creating_pct': None}
    assert client.get('/api/daily-target').json()['target'] == 30
    assert client.get('/api/daily-target?lang=es').json()['target'] == 50
    for bad in (0, 501, -1, 2.5, '30', True):
        assert client.put('/api/daily-target', json={'target': bad}).status_code == 400
    assert client.put('/api/daily-target', json={}).status_code == 400
    # Nothing is written when one of two values is invalid.
    assert client.put('/api/daily-target', json={'enabled': False, 'target': 0}).status_code == 400
    assert client.get('/api/daily-target').json() | {'creating_pct': None} == {'enabled': True, 'target': 30, 'creating_pct': None}
    assert client.put('/api/daily-target', json={'enabled': False, 'target': 40}).json() == \
        {'enabled': False, 'target': 40, 'creating_pct': None}


def test_daily_target_api_is_per_language():
    client = TestClient(main.app)
    assert client.get('/api/daily-target?lang=es').json() == {'enabled': False, 'target': 50, 'creating_pct': 50}
    assert client.put('/api/daily-target', json={'enabled': True, 'lang': 'es'}).json() == \
        {'enabled': True, 'target': 50, 'creating_pct': 50}
    assert client.get('/api/daily-target?lang=es').json()['enabled'] is True
    assert client.get('/api/daily-target').json()['enabled'] is True
    assert client.put('/api/daily-target', json={'enabled': False, 'lang': 'es'}).json()['enabled'] is False
    assert client.get('/api/daily-target').json()['enabled'] is True
    assert client.get('/api/daily-target?lang=xx').status_code == 400
    assert client.put('/api/daily-target', json={'enabled': True, 'lang': 'xx'}).status_code == 400


def test_spanish_fill_splits_half_creating_and_rebalances_today(es_lexicon):
    database.set_daily_target_settings('es', enabled=True, target=10)
    assert database.get_daily_target_settings('es')['creating_pct'] == 50
    assert database.get_daily_target_settings()['creating_pct'] is None
    words = [f'palabra{i}' for i in range(12)]
    ids = {}
    for w in words:
        for cat in ('listening', 'creating'):
            ids[(w, cat)] = card(w, 'saved', category=cat, lang='es')
    # Simulate today's old behaviour: everything went to creating.
    database.set_daily_target_settings('es', creating_pct=100)
    assert database.ensure_daily_target('es') == 10
    batch = database.daily_target_card_ids()
    cats = [database.get_card(i)['category'] for i in batch]
    assert cats.count('creating') == 10
    # Switching to 50 % swaps today's untouched cards, same words.
    database.set_daily_target_settings('es', creating_pct=50)
    assert database.ensure_daily_target('es') == 5
    batch = database.daily_target_card_ids()
    cats = [database.get_card(i)['category'] for i in batch]
    assert len(batch) == 10 and cats.count('creating') == 5
    for i in batch:
        assert database.get_card(i)['state'] == 'new'
    swapped_out = [c for (w, c2), c in ids.items() if c2 == 'creating' and c not in batch
                   and database.get_card(ids[(w, 'listening')])['id'] in batch]
    assert len(swapped_out) == 5
    for cid in swapped_out:
        assert database.get_card(cid)['state'] == 'suspended'
        assert _deck_row(cid)['name'] == 'Saved'
    assert database.ensure_daily_target('es') == 0


def test_fresh_fill_alternates_categories(es_lexicon):
    database.set_daily_target_settings('es', enabled=True, target=6)
    for i in range(10):
        for cat in ('listening', 'creating'):
            card(f'palabra{i}', 'saved', category=cat, lang='es')
    assert database.ensure_daily_target('es') == 6
    cats = [database.get_card(i)['category'] for i in database.daily_target_card_ids()]
    assert cats.count('creating') == 3


def test_creating_pct_api_validation():
    client = TestClient(main.app)
    assert client.put('/api/daily-target', json={'lang': 'es', 'creating_pct': 30}).json()['creating_pct'] == 30
    assert client.put('/api/daily-target', json={'lang': 'es', 'creating_pct': None}).json()['creating_pct'] is None
    for bad in (-1, 101, 2.5, '50', True):
        assert client.put('/api/daily-target', json={'lang': 'es', 'creating_pct': bad}).status_code == 400


def test_category_limit_zero_hides_todays_auto_cards_of_that_category(es_lexicon):
    """Neue Karten/Tag = 0 für Listening blendet bereits aufgefüllte Listening-Karten aus."""
    for i in range(6):
        card(f'palabra{i}', 'saved', category='listening', lang='es')
        card(f'cosa{i}', 'saved', category='creating', lang='es')
    client = TestClient(main.app)
    assert client.put('/api/daily-target', json={'lang': 'es', 'enabled': True, 'target': 4}).status_code == 200
    database.ensure_daily_target('es')
    conn = database.get_db()
    row = conn.execute("SELECT deck_id FROM cards WHERE category='listening' AND state='new'").fetchone()
    assert row
    pid = conn.execute('SELECT preset_id FROM decks WHERE id=?', (row[0],)).fetchone()[0]
    conn.execute('INSERT INTO preset_category_overrides(preset_id,category,new_per_day) VALUES(?,?,0)',
                 (pid, 'listening'))
    conn.commit()
    conn.close()
    assert database.count_due(row[0], 'listening')['new'] == 0
    database.ensure_daily_target('es')
    root = database.get_all_deck_id()
    due = database.get_due_cards_any_cat(root, lang='es')
    assert {c['category'] for c in due} == {'creating'} and len(due) == 4


def test_rebalance_never_swaps_into_a_category_bound_to_limit_zero(es_lexicon):
    """#1414: Listening an ein Preset mit Neue/Tag = 0 gebunden (#1372). Der
    Ausgleich auf 50 % darf Creating-Karten nicht gegen Listening tauschen –
    die getauschte Karte wäre unsichtbar, und jedes Speichern im Deck-⚙ ließ
    Creating weiter schrumpfen (Produktion 2026-11-02: nur noch 3 Karten)."""
    for i in range(12):
        card(f'palabra{i}', 'saved', category='listening', lang='es')
        card(f'palabra{i}', 'saved', category='creating', lang='es')
    database.set_daily_target_settings('es', enabled=True, target=6, creating_pct=100)
    assert database.ensure_daily_target('es') == 6
    conn = database.get_db()
    conn.execute("INSERT INTO deck_presets(name,new_per_day,reviews_per_day) VALUES('es listening',0,9999)")
    pid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    conn.commit()
    conn.close()
    database.set_category_preset('es', 'listening', pid)
    database.set_daily_target_settings('es', creating_pct=50)
    root = database.get_all_deck_id()
    for _ in range(3):  # jedes Speichern ruft ensure_daily_target erneut auf
        database.ensure_daily_target('es')
        due = database.get_due_cards_any_cat(root, lang='es')
        assert sum(1 for c in due if c['category'] == 'creating') == 6
    cats = [database.get_card(i)['category'] for i in database.daily_target_card_ids()]
    assert cats == ['creating'] * 6


def test_full_category_does_not_block_sibling_of_other_category(es_lexicon):
    """#1416: Listening an Preset mit Neue/Tag = 0 gebunden. Früher sperrte der
    erste Listening-Kandidat das ganze Wort, die Creating-Schwesterkarte kam nie dran."""
    for i in range(12):
        card(f'palabra{i}', 'saved', category='listening', lang='es')
        card(f'palabra{i}', 'saved', category='creating', lang='es')
    conn = database.get_db()
    conn.execute("INSERT INTO deck_presets(name,new_per_day,reviews_per_day) VALUES('es listening',0,9999)")
    pid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    conn.commit()
    conn.close()
    database.set_category_preset('es', 'listening', pid)
    database.set_daily_target_settings('es', enabled=True, target=6, creating_pct=50)
    assert database.ensure_daily_target('es') == 6
    root = database.get_all_deck_id()
    due = database.get_due_cards_any_cat(root, lang='es')
    assert len(due) == 6 and {c['category'] for c in due} == {'creating'}
    cats = [database.get_card(i)['category'] for i in database.daily_target_card_ids()]
    assert cats == ['creating'] * 6


def test_fill_rows_skips_cards_the_fill_never_uses():
    """Speed (#1753): the fill loads only queue/leech/Saved/today's
    added cards, not every card of the language. A far-future review card that
    is no leech and not in Saved is left out; the others are loaded."""
    from database.daily_target import _fill_rows
    due = card('今天到期')
    future = card('以后才到期', due='2099-01-01')
    leech = card('难记的词', 'leech')
    saved = card('收藏的词', 'saved')
    added = card('今天加的词', due='2099-01-01')
    conn = database.get_db()
    try:
        saved_ids = [r['id'] for r in conn.execute("SELECT id FROM decks WHERE name='Saved'")]
        end = (datetime.combine(database.anki_today() + timedelta(days=1), time(4))).isoformat()
        ids = {r['id'] for r in _fill_rows(conn, 'zh', end, saved_ids, {added})}
    finally:
        conn.close()
    assert {due, leech, saved, added} <= ids
    assert future not in ids
