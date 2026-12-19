"""Archived content (podcasts, renditions, books, audio jobs) must never be
modified by init_db() (#1748, T06). These tests replace the old pins of the
startup purges: the legacy YouTube purge (#497/#688), the rendition/fulltext/
book cache flush (#1001), the zhconv transcript rewrite (#500) and the
audio_jobs 'running' reset (#1053)."""

import pytest

import database.core as core

_TABLES = ("podcast_episodes", "knowledge_renditions", "knowledge_fulltexts",
           "books", "book_renditions", "audio_jobs")

# Markers of the removed one-shot steps. Deleted before the second run so that
# a regression (re-introduced purge/flush) would fire again.
_OLD_MARKERS = ("purged_legacy_youtube_rows", "flushed_inline_gloss_caches")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DB_PATH", str(tmp_path / "archived.db"))
    core.init_db()
    return core


def _snapshot(conn):
    return {
        t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()]
        for t in _TABLES
    }


def _seed(conn):
    # Legacy YouTube-style row: kind 'podcast', 11-char id, never summarized.
    # Exactly what the removed purge used to delete. platform and
    # processed_at stay NULL: the removed backfill used to fill them.
    conn.execute(
        """INSERT INTO podcast_episodes
           (video_id, title, youtube_url, status, kind, transcript_zh)
           VALUES ('ZYXWVUTSRQP', 'legacy', 'https://y/ZYXWVUTSRQP', 'error',
                   'podcast', '這是 繁體 中文 的 逐字稿')""")
    # Transcript with spaces between Chinese characters (the zhconv rewrite).
    conn.execute(
        """INSERT INTO podcast_episodes
           (video_id, title, youtube_url, status, kind, transcript_zh)
           VALUES ('xmly_track_1', 'spaced', 'https://x/1', 'summarized',
                   'podcast', '你 好 世 界')""")
    ep_id = conn.execute(
        "SELECT id FROM podcast_episodes WHERE video_id = 'xmly_track_1'").fetchone()[0]
    conn.execute(
        "INSERT INTO knowledge_renditions (episode_id, lang, summary) VALUES (?, 'fr', 'résumé')",
        (ep_id,))
    conn.execute(
        "INSERT INTO knowledge_fulltexts (episode_id, lang, text) VALUES (?, 'fr', 'texte')",
        (ep_id,))
    conn.execute("INSERT INTO books (title, format) VALUES ('Book', 'epub')")
    book_id = conn.execute("SELECT id FROM books").fetchone()[0]
    conn.execute(
        "INSERT INTO book_renditions (book_id, page_no, lang, text) VALUES (?, 1, 'fr', 'page')",
        (book_id,))
    conn.execute(
        """INSERT INTO audio_jobs (owner_kind, owner_id, lang, audio_path, status, started_at)
           VALUES ('episode', ?, 'zh', '/tmp/a.mp3', 'running', '2026-01-01 00:00:00')""",
        (ep_id,))
    conn.commit()


def test_init_db_leaves_archived_rows_unchanged(db):
    conn = db.get_db()
    _seed(conn)
    before = _snapshot(conn)
    assert all(before[t] for t in _TABLES), "seed must put a row in every table"
    conn.close()

    for _ in range(2):
        conn = db.get_db()
        for key in _OLD_MARKERS:
            conn.execute("DELETE FROM app_settings WHERE key = ?", (key,))
        conn.commit()
        conn.close()
        db.init_db()

    conn = db.get_db()
    after = _snapshot(conn)
    conn.close()
    assert after == before


def test_podcast_config_is_not_seeded_and_gives_no_recipient(db):
    """#1748: init_db no longer writes podcast_config; on a fresh DB the legacy
    notify recipient is simply empty."""
    import database
    conn = db.get_db()
    rows = conn.execute("SELECT * FROM podcast_config").fetchall()
    conn.close()
    assert rows == []
    assert database.get_legacy_notify_email() == ""


def test_legacy_notify_email_is_read_from_archived_config(db):
    import database
    conn = db.get_db()
    conn.execute("INSERT OR REPLACE INTO podcast_config (key, value) VALUES ('email_to', ' me@example.org ')")
    conn.commit()
    conn.close()
    assert database.get_legacy_notify_email() == "me@example.org"
