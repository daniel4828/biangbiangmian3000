"""Reset a whole (language, category) to new (#1715)."""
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
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test_srs.db"))
    database.init_db()


def _entry(word, lang="zh"):
    conn = database.core.get_db()
    cur = conn.execute(
        "INSERT INTO entries (word_zh, pinyin, definition, note_type, lang) "
        "VALUES (?, 'x', ?, 'vocabulary', ?)", (word, word, lang))
    conn.commit()
    wid = cur.lastrowid
    conn.close()
    return wid


def _card(word, cat, deck, state, lang="zh"):
    cid = database.insert_card(_entry(word, lang), cat, deck, state=state, due="2020-01-01")
    conn = database.core.get_db()
    conn.execute("UPDATE cards SET stability=12.5, difficulty=6, lapses=2, interval=30, "
                 "last_review='2020-01-01' WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    return cid


def _row(cid):
    conn = database.core.get_db()
    r = dict(conn.execute("SELECT * FROM cards WHERE id=?", (cid,)).fetchone())
    conn.close()
    return r


def _setup():
    zh = database.get_or_create_deck("Daily · x")
    saved = database.get_or_create_deck("Saved")
    es = database.get_or_create_deck("EsDeck", lang="es")
    ids = {
        "rev": _card("复习", "creating", zh, "review"),
        "lrn": _card("学习", "creating", zh, "learning"),
        "rel": _card("重学", "creating", zh, "relearn"),
        "new": _card("新的", "creating", zh, "new"),
        "susp": _card("挂起", "creating", zh, "suspended"),
        "saved": _card("收藏", "creating", saved, "review"),
        "listen": _card("听力", "listening", zh, "review"),
        "es": _card("hablar", "creating", es, "review", lang="es"),
    }
    return zh, ids


def test_preview_counts_only_cards_with_progress(tmp_db):
    _, ids = _setup()
    p = database.category_reset_preview("zh", "creating")
    assert p["count"] == 3
    assert p["by_state"] == {"review": 1, "learning": 1, "relearn": 1}


def test_reset_touches_only_the_scope(tmp_db):
    zh, ids = _setup()
    r = database.reset_category_to_new("zh", "creating", 3)
    assert r["reset"] == 3
    today = database.anki_today().isoformat()
    for k in ("rev", "lrn", "rel"):
        row = _row(ids[k])
        assert row["state"] == "new" and row["due"] == today
        assert row["stability"] is None and row["last_review"] is None
        assert row["lapses"] == 0 and row["deck_id"] == zh
    for k in ("susp", "saved", "listen", "es"):
        assert _row(ids[k])["stability"] == 12.5
    assert database.category_reset_preview("zh", "creating")["count"] == 0


def test_wrong_expected_count_writes_nothing(tmp_db):
    _, ids = _setup()
    with pytest.raises(ValueError):
        database.reset_category_to_new("zh", "creating", 2)
    assert _row(ids["rev"])["state"] == "review"


def test_endpoints(tmp_db):
    _, ids = _setup()
    q = {"lang": "zh", "category": "creating"}
    assert client.get("/api/category-reset", params=q).json()["count"] == 3
    assert client.post("/api/category-reset", params=q, json={"expected": 5}).status_code == 409
    assert client.post("/api/category-reset", params=q, json={"expected": "3"}).status_code == 400
    assert client.post("/api/category-reset", params=q, json={}).status_code == 400
    r = client.post("/api/category-reset", params=q, json={"expected": 3})
    assert r.status_code == 200 and r.json()["reset"] == 3
    assert client.get("/api/category-reset",
                      params={"lang": "zh", "category": "x"}).status_code == 400
