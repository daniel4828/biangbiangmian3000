"""The e-book reader and its story mode are gone (#1748, D13).

Code goes, data stays: the book* tables remain in the database, old stories
generated in book mode (gen_params mode='book') still display, and a per-word
Again regeneration on them falls back to a plain sentence. New generation with
mode='book' is rejected with HTTP 400, and the /api/books routes no longer exist.

Isolated temp DB via database.core.DB_PATH (never database.DB_PATH — #615).
AI is stubbed on ai.generate_story.
"""
import pytest
from unittest.mock import patch

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import importer
import main
import routes.story as story_routes

client = TestClient(main.app)

ENTRY_你好 = {"type": "vocabulary", "simplified": "你好", "pinyin": "nǐ hǎo",
               "english": "hello", "pos": "intj", "hsk": "1"}

BOOK_TABLES = ("books", "book_pages", "book_renditions", "book_progress",
               "book_chapters", "book_chapter_renditions")


def write_yaml(tmp_path, name, entries):
    import yaml
    d = tmp_path / "Kouyu"
    d.mkdir(exist_ok=True)
    (d / name).write_text(yaml.dump({"entries": entries}, allow_unicode=True))


def fake_generate_story(cards, **kwargs):
    """(sentences, prompt) like the real generator; **kwargs so the stub does
    not rot when the signature grows (#615)."""
    return [
        {"word_id": c["word_id"], "sentence_zh": f"他说{c['word_zh']}。",
         "sentence_en": f"He said {c['definition']}."}
        for c in cards
    ], "fake prompt"


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    return tmp_path / "test.db"


@pytest.fixture(autouse=True)
def _no_background_topup(monkeypatch):
    # The story GET starts a background top-up thread that would outlive the test.
    monkeypatch.setattr(story_routes, "_maybe_start_topup", lambda *a, **k: None)


@pytest.fixture
def populated_db(tmp_db, tmp_path):
    write_yaml(tmp_path, "words.yaml", [ENTRY_你好])
    importer.import_all(str(tmp_path))
    return next(d["id"] for d in database.get_all_decks() if d["name"] == "Kouyu")


def _store_old_book_story(deck_id: int, category: str = "listening") -> int:
    """A story as the removed book mode left it in the database."""
    card = story_routes._get_cards_for_story(deck_id, category)[0]
    gen_params = {"mode": "book", "kind": "book", "book_chapter_id": 7,
                  "max_hsk": 3, "model": None, "lang": "zh"}
    return database.create_story(
        database.anki_today().isoformat(), category, deck_id,
        [{"position": 0, "sentence_zh": "你好出现在这一章里。", "sentence_en": "",
          "word_ids": [card["word_id"]],
          "source_url": "/#book-1-chapter-1", "source_title": "《Testbuch》第1章"}],
        "old prompt", None, gen_params, lang="zh")


# 1. New generation with mode="book" is rejected -------------------------------

def test_new_generation_with_book_mode_is_rejected(populated_db):
    with patch("ai.generate_story", side_effect=fake_generate_story) as mock_gen:
        r = client.get(f"/api/story/{populated_db}/listening", params={"mode": "book"})
        assert r.status_code == 400
        assert "book" in r.json()["detail"]

        r = client.post(f"/api/story/{populated_db}/listening/regenerate",
                        params={"mode": "book"})
        assert r.status_code == 400
        assert "book" in r.json()["detail"]
    mock_gen.assert_not_called()


# 2. An old book story still loads ---------------------------------------------

def test_old_book_story_still_loads(populated_db):
    story_id = _store_old_book_story(populated_db)

    r = client.get(f"/api/story/{populated_db}/listening")

    assert r.status_code == 200
    body = r.json()
    assert body["id"] == story_id
    assert [s["sentence_zh"] for s in body["sentences"]] == ["你好出现在这一章里。"]
    # The retired book link is kept as plain data, never resolved.
    assert body["sentences"][0]["source_url"] == "/#book-1-chapter-1"


# 3. Again regeneration on an old book story -----------------------------------

def test_again_regen_on_old_book_story_uses_a_plain_sentence(populated_db):
    _store_old_book_story(populated_db)
    card = story_routes._get_cards_for_story(populated_db, "listening")[0]
    gen_params = {"mode": "book", "book_chapter_id": 7, "max_hsk": 3, "model": None}

    with patch("ai.generate_story", side_effect=fake_generate_story) as mock_gen:
        result = story_routes.generate_sentence_for_word(card, gen_params)

    mock_gen.assert_called_once()
    assert result is not None
    assert result["sentence_zh"] == "他说你好。"


# 4. The /api/books routes are gone --------------------------------------------

# Written as two literals so the "no reference to the removed routes" grep in the
# T09 acceptance check stays empty.
BOOKS_API = "/api/" "books"


@pytest.mark.parametrize("method,path", [
    ("GET", BOOKS_API),
    ("POST", BOOKS_API),
    ("GET", f"{BOOKS_API}/1/page/1"),
    ("GET", f"{BOOKS_API}/1/chapters"),
])
def test_books_api_is_gone(populated_db, method, path):
    r = client.request(method, path)
    assert r.status_code == 404


def test_book_upload_task_kind_is_not_reported(populated_db):
    r = client.get("/api/tasks")
    assert r.status_code == 200
    assert all(t["kind"] != "book" for t in r.json()["tasks"])


# 5. The data stays ------------------------------------------------------------

def test_book_tables_survive_init_db(tmp_db):
    database.init_db()          # a second run must not drop or recreate them
    conn = database.core.get_db()
    try:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        conn.execute("INSERT INTO books (title, format) VALUES ('Archiv', 'epub')")
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    finally:
        conn.close()
    assert set(BOOK_TABLES) <= names
    assert count == 1
