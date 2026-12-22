"""#1907: every parent deck on the home page shows the same totals as the header
of its mixed review (same word dedup, caps first)."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import database
import main
import routes.utils

KEYS = ("new", "learning", "review", "learning_soon")


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "home1907.db"))
    database.init_db()
    database.get_or_create_deck("All")
    from database.decks import _invalidate_locked_deck_cache
    _invalidate_locked_deck_cache()
    database.set_app_setting("daily_target_enabled", "0")
    database.set_app_setting("again_regen_enabled", "0")
    routes.utils.queue_mgr.invalidate()
    yield
    routes.utils.queue_mgr.invalidate()


def _sql(statement, *args):
    conn = database.get_db()
    conn.execute(statement, args)
    conn.commit()
    conn.close()


def _card(word_id, category, leaves, state, interval=0, minutes=-5):
    due = database.anki_today().isoformat()
    if state == "learning":
        due = (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
    cid = database.insert_card(word_id, category, leaves[category], state=state, due=due)
    if interval:
        _sql("UPDATE cards SET interval=? WHERE id=?", interval, cid)


def _fill(leaves, lang, prefix):
    def word(name):
        return database.insert_word({"word_zh": f"{prefix}{name}", "lang": lang})

    w = word("a")
    _card(w, "listening", leaves, "review", 30)
    _card(w, "creating", leaves, "new")
    w = word("b")
    _card(w, "listening", leaves, "review", 1)
    _card(w, "creating", leaves, "review", 30)
    w = word("c")
    _card(w, "listening", leaves, "new")
    _card(w, "creating", leaves, "new")
    w = word("d")
    _card(w, "listening", leaves, "learning")
    _card(w, "creating", leaves, "review", 1)
    _card(word("e"), "listening", leaves, "review", 1)
    _card(word("f"), "creating", leaves, "learning", minutes=10)
    for name in "ghij":  # more new cards than the cap
        _card(word(name), "listening", leaves, "new")


def _date_leaves(parent, name):
    deck = database.get_or_create_deck(name, parent_id=parent)
    return database.get_or_create_category_decks(deck, name)


def _setup():
    root = database.get_or_create_deck("All")
    zh = database.get_or_create_deck("中文", parent_id=root, lang="zh")
    es = database.get_or_create_deck("Español", parent_id=root, lang="es")
    _fill(_date_leaves(zh, "2026-01-01"), "zh", "一")
    _fill(_date_leaves(zh, "2026-01-02"), "zh", "二")
    _fill(_date_leaves(es, "2026-01-03"), "es", "palabra")
    _sql("UPDATE deck_presets SET new_per_day=3, bury_quick_mode='all'")
    return root


def _parents(nodes):
    for node in nodes:
        if node.get("children"):
            yield node
            yield from _parents(node["children"])


def _pick(counts):
    return {k: counts[k] for k in KEYS}


def _mixed(client, deck_id, lang):
    r = client.get(f"/api/today-mixed/{deck_id}", params={"lang": lang})
    assert r.status_code == 200, r.text
    return r.json()["counts"]


def test_parent_totals_match_mixed_review_header():
    root = _setup()
    client = TestClient(main.app)
    tree = client.get("/api/decks").json()

    parents = list(_parents(tree))
    assert len(parents) == 6  # All, 中文, Español, three dates
    for deck in parents:
        lang = "multi" if deck["id"] == root else deck["lang"]
        mixed = _mixed(client, deck["id"], lang)
        assert _pick(deck["counts"]) == _pick(mixed), deck["name"]
        for category, by_cat in mixed["by_cat"].items():
            shown = deck["cat_counts"][category]
            assert (shown["learning"], shown["review"]) == (
                by_cat["learning"], by_cat["review"]), (deck["name"], category)

    all_deck = next(d for d in parents if d["id"] == root)
    assert set(all_deck["lang_counts"]) == {"zh", "es"}
    for lang, counts in all_deck["lang_counts"].items():
        assert _pick(counts) == _pick(_mixed(client, root, lang)), lang
    # Words with two due cards are counted once.
    total = sum(all_deck["counts"][k] for k in ("new", "learning", "review"))
    summed = sum(c[k] for c in all_deck["cat_counts"].values()
                 for k in ("new", "learning", "review"))
    assert 0 < total < summed


def test_parents_without_cards_show_zero():
    root = database.get_or_create_deck("All")
    zh = database.get_or_create_deck("中文", parent_id=root, lang="zh")
    _date_leaves(zh, "2026-01-01")
    tree = TestClient(main.app).get("/api/decks").json()

    parents = list(_parents(tree))
    assert len(parents) == 3
    for deck in parents:
        assert _pick(deck["counts"]) == dict.fromkeys(KEYS, 0), deck["name"]
