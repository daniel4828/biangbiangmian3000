"""#1867: the three big header numbers are the whole deck's deduplicated
remaining cards, also in a single-category session.

And count_due_deduped() applies the new caps before the word dedup, so a
creating card over the cap (not shown today) no longer hides the same word's
due listening card.
"""
import pytest
from fastapi.testclient import TestClient

import database
import main
import routes.utils


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "header1867.db"))
    database.init_db()
    database.get_or_create_deck("All")
    from database.decks import _invalidate_locked_deck_cache
    _invalidate_locked_deck_cache()
    database.set_app_setting("daily_target_enabled", "0")
    database.set_app_setting("again_regen_enabled", "0")
    _sql("UPDATE deck_presets SET bury_quick_mode='all'")
    routes.utils.queue_mgr.invalidate()
    yield
    routes.utils.queue_mgr.invalidate()


def _sql(statement, *args):
    conn = database.get_db()
    conn.execute(statement, args)
    conn.commit()
    conn.close()


def _decks():
    root = database.get_or_create_deck("All")
    daily = database.get_or_create_deck("Daily · test", parent_id=root)
    return root, database.get_or_create_category_decks(daily, "Daily · test")


def _card(word_id, category, leaves, state):
    day = database.anki_today().isoformat()
    cid = database.insert_card(word_id, category, leaves[category], state=state, due=day)
    if state == "review":
        _sql("UPDATE cards SET interval=30 WHERE id=?", cid)
    return cid


def _word(word):
    return database.insert_word({"word_zh": word, "lang": "zh"})


def _listening_reviews_and_creating_new():
    root, leaves = _decks()
    for word in ("听一", "听二", "听三"):
        _card(_word(word), "listening", leaves, "review")
    for word in ("写一", "写二"):
        _card(_word(word), "creating", leaves, "new")
    return root, leaves


def test_single_category_session_reports_whole_deck_totals():
    root, _ = _listening_reviews_and_creating_new()
    client = TestClient(main.app)

    data = client.get(f"/api/today/{root}/creating").json()
    counts = data["counts"]
    assert (counts["new"], counts["review"]) == (2, 0)   # this session only
    assert counts["total"]["review"] == 3
    assert counts["total"]["new"] == 2
    assert counts["by_cat"]["listening"]["review"] == 3
    assert counts["by_cat"]["creating"]["new"] == 2

    r = client.post("/api/review", params={
        "card_id": data["card"]["id"], "rating": 3, "parent_deck_id": root})
    assert r.status_code == 200, r.text
    counts = r.json()["counts"]
    assert counts["total"]["review"] == 3
    assert counts["total"]["new"] == 1

    r = client.post("/api/review/undo")
    assert r.status_code == 200, r.text
    counts = r.json()["counts"]
    assert counts["total"]["review"] == 3
    assert counts["total"]["new"] == 2
    assert counts["by_cat"]["listening"]["review"] == 3
    assert counts["by_cat"]["creating"]["new"] == 2


def test_capped_new_card_does_not_hide_due_sibling():
    _sql("UPDATE deck_presets SET new_per_day=1")
    root, leaves = _decks()
    for word in ("一", "二", "三"):
        wid = _word(word)
        _card(wid, "listening", leaves, "review")
        _card(wid, "creating", leaves, "new")

    queue = [c["state"] for c in database.get_due_cards_any_cat(root, lang="zh")]
    counts = database.count_due_any_cat(root, lang="zh")

    assert (queue.count("new"), queue.count("review")) == (1, 2)
    assert (counts["new"], counts["review"]) == (1, 2)


def test_category_leaf_deck_shows_both_categories():
    _, leaves = _listening_reviews_and_creating_new()
    leaf = leaves["creating"]
    client = TestClient(main.app)

    data = client.get(f"/api/today/{leaf}/creating").json()
    r = client.post("/api/review", params={"card_id": data["card"]["id"], "rating": 3})
    assert r.status_code == 200, r.text

    for counts, new_left in ((data["counts"], 2), (r.json()["counts"], 1)):
        assert counts["by_cat"]["listening"]["review"] == 3
        assert counts["by_cat"]["creating"]["new"] == new_left
        assert counts["total"]["review"] == 3
        assert counts["total"]["new"] == new_left
