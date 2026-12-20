"""Tables of the removed features (podcasts, knowledge base, mailbox, e-books,
audio) are no longer created by init_db() (#1752). A database that still has
some of them (until deploy/alte-daten-loeschen.sh ran) must survive init_db()
untouched: the data is only removed by that explicit script."""

import pytest

import database
import database.core as core

_OBSOLETE_TABLES = (
    "podcast_episodes", "podcast_config", "podcast_feeds", "mail_senders",
    "knowledge_renditions", "knowledge_fulltexts", "knowledge_tags",
    "knowledge_item_tags", "knowledge_lists", "knowledge_list_items",
    "knowledge_chats", "knowledge_chat_messages",
    "books", "book_pages", "book_renditions", "book_progress",
    "book_chapters", "book_chapter_renditions",
    "audio_tracks", "audio_jobs", "audio_progress", "audio_bookmarks",
)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DB_PATH", str(tmp_path / "archived.db"))
    core.init_db()
    return core


def _table_names(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_fresh_init_db_creates_no_obsolete_tables(db):
    conn = db.get_db()
    names = _table_names(conn)
    conn.close()
    assert not (set(_OBSOLETE_TABLES) & names)


def test_old_tables_survive_init_db_unchanged(db):
    conn = db.get_db()
    conn.execute("""CREATE TABLE podcast_episodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL, title TEXT NOT NULL)""")
    conn.execute("CREATE TABLE podcast_config (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO podcast_episodes (video_id, title) VALUES ('v1', 'alt')")
    conn.execute("INSERT INTO podcast_config (key, value) VALUES ('email_to', 'me@example.org')")
    conn.commit()
    before = (
        [tuple(r) for r in conn.execute("SELECT * FROM podcast_episodes").fetchall()],
        [tuple(r) for r in conn.execute("SELECT * FROM podcast_config").fetchall()],
    )
    conn.close()

    db.init_db()
    db.init_db()

    conn = db.get_db()
    after = (
        [tuple(r) for r in conn.execute("SELECT * FROM podcast_episodes").fetchall()],
        [tuple(r) for r in conn.execute("SELECT * FROM podcast_config").fetchall()],
    )
    conn.close()
    assert after == before


def test_legacy_notify_email_comes_from_app_settings(db):
    assert database.get_legacy_notify_email() == ""
    database.set_app_setting("notify_email_to", " a@b.c ")
    assert database.get_legacy_notify_email() == "a@b.c"
