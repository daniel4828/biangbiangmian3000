"""Per-(language, category) new card order (#1713)."""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database
import database.core
from fastapi.testclient import TestClient
import main

client = TestClient(main.app)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    """Must patch database.core.DB_PATH (see conftest.py and #615)."""
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test_srs.db"))
    database.init_db()


def _add_entry(word: str) -> int:
    conn = database.core.get_db()
    cur = conn.execute(
        "INSERT INTO entries (word_zh, pinyin, definition, note_type, lang) "
        "VALUES (?, 'x', ?, 'vocabulary', 'zh')", (word, word))
    conn.commit()
    wid = cur.lastrowid
    conn.close()
    return wid


def _leaf(name, parent, cat="creating"):
    return database.get_or_create_deck(name, parent_id=parent, category=cat)


def _setup(n_per_deck=3):
    """Two leaf decks under one parent; the older deck holds the older cards."""
    root = database.get_or_create_deck("OrderRoot")
    d1 = _leaf("Old · Creating", root)
    d2 = _leaf("New · Creating", root)
    today = database.anki_today().isoformat()
    past = (datetime.datetime.now() - datetime.timedelta(minutes=5)).isoformat(timespec="seconds")
    learn = database.insert_card(_add_entry("学"), "creating", d1, state="learning", due=past)
    ids = []
    for d, tag in ((d1, "旧"), (d2, "新")):
        for i in range(n_per_deck):
            ids.append(database.insert_card(_add_entry(f"{tag}{i}"), "creating", d, state="new", due=today))
    return root, d1, d2, learn, ids


def _new_order(cards):
    return [c["id"] for c in cards if c["state"] == "new"]


def test_inherit_is_the_old_behaviour(tmp_db):
    root, d1, d2, _, ids = _setup()
    before = _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root))
    assert database.get_category_new_order("zh", "creating")["order"] == "inherit"
    assert before == ids  # per-deck ascending, decks in the given order


def test_newest_first_across_leaves(tmp_db):
    root, d1, d2, _, ids = _setup()
    database.set_category_new_order("zh", "creating", "newest")
    assert _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root)) \
        == sorted(ids, reverse=True)
    assert _new_order(database.get_due_cards(d1, "creating")) == sorted(ids[:3], reverse=True)


def test_newest_first_decides_which_cards_pass_the_cap(tmp_db):
    root, d1, d2, _, ids = _setup()
    database.update_preset(database.get_preset_for_deck(root, "creating")["id"], {"new_per_day": 2})
    database.set_category_new_order("zh", "creating", "newest")
    got = _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root))
    assert got == sorted(ids, reverse=True)[:2]


def test_order_does_not_touch_learning_cards_or_other_categories(tmp_db):
    root, d1, d2, learn, ids = _setup()
    database.set_category_new_order("zh", "creating", "newest")
    cards = database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root)
    assert cards[0]["id"] == learn  # learning first, as before
    database.set_category_new_order("zh", "listening", "oldest")
    assert database.get_category_new_order("zh", "creating")["order"] == "newest"


def test_random_is_stable_within_a_day(tmp_db):
    root, d1, d2, _, ids = _setup(n_per_deck=6)
    database.set_category_new_order("zh", "creating", "random")
    a = _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root))
    b = _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root))
    assert a == b and sorted(a) == sorted(ids)


def test_any_cat_session_uses_the_order(tmp_db):
    root, d1, d2, _, ids = _setup()
    database.set_category_new_order("zh", "creating", "newest")
    got = [c["id"] for c in database.get_due_cards_any_cat(root) if c["state"] == "new"]
    assert got == sorted(ids, reverse=True)


def test_endpoints(tmp_db):
    r = client.get("/api/category-new-order", params={"lang": "zh", "category": "creating"})
    assert r.status_code == 200 and r.json()["order"] == "inherit"
    r = client.put("/api/category-new-order", params={"lang": "zh", "category": "creating"},
                   json={"order": "newest"})
    assert r.status_code == 200 and r.json()["order"] == "newest"
    r = client.put("/api/category-new-order", params={"lang": "zh", "category": "creating"},
                   json={"order": "inherit"})
    assert r.json()["order"] == "inherit"
    assert client.put("/api/category-new-order", params={"lang": "zh", "category": "creating"},
                      json={"order": "sideways"}).status_code == 400
    assert client.get("/api/category-new-order",
                      params={"lang": "zh", "category": "bogus"}).status_code == 400


def test_corrupt_setting_counts_as_inherit(tmp_db):
    root, d1, d2, _, ids = _setup()
    database.set_app_setting("new_order_cat", "not json")
    assert _new_order(database.get_due_cards_multi([d1, d2], "creating", root_deck_id=root)) == ids
