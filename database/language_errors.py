"""Collected language errors and their daily analysis (#1935).

All timestamps written here are UTC (SQLite datetime('now'))."""
import json

from .core import get_db


def add_language_errors(items: list[dict]) -> int:
    """Insert the (already validated) items; known ids are ignored. Returns
    the number of new rows."""
    conn = get_db()
    added = 0
    for item in items:
        cur = conn.execute(
            "INSERT OR IGNORE INTO language_errors "
            "(id, lang, occurred_at, wrong, correct, pinyin, explanation, message) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (item["id"], item["lang"], item["occurred_at"], item["wrong"],
             item["correct"], item["pinyin"], item["explanation"], item["message"]),
        )
        added += cur.rowcount
    conn.commit()
    conn.close()
    return added


def language_error_stats(lang: str) -> dict:
    conn = get_db()
    row = conn.execute(
        "SELECT COUNT(*) AS count, MAX(received_at) AS last_received_at "
        "FROM language_errors WHERE lang = ?", (lang,),
    ).fetchone()
    conn.close()
    return dict(row)


def language_errors_received_after(lang: str, utc_ts: str) -> int:
    conn = get_db()
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM language_errors WHERE lang = ? AND received_at > ?",
        (lang, utc_ts),
    ).fetchone()
    conn.close()
    return row["n"]


def list_language_errors(lang: str, limit: int) -> list[dict]:
    """Newest first (by occurred_at)."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM language_errors WHERE lang = ? "
        "ORDER BY occurred_at DESC, id DESC LIMIT ?", (lang, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_language_error_report(lang: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM language_error_reports WHERE lang = ?", (lang,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    report = dict(row)
    if report["payload"] is not None:
        report["payload"] = json.loads(report["payload"])
    return report


def save_language_error_report(lang: str, payload: dict, errors_analyzed: int) -> None:
    conn = get_db()
    conn.execute(
        "INSERT INTO language_error_reports "
        "(lang, analyzed_at, errors_analyzed, payload, attempted_at, last_error) "
        "VALUES (?, datetime('now'), ?, ?, datetime('now'), NULL) "
        "ON CONFLICT(lang) DO UPDATE SET analyzed_at = excluded.analyzed_at, "
        "errors_analyzed = excluded.errors_analyzed, payload = excluded.payload, "
        "attempted_at = excluded.attempted_at, last_error = NULL",
        (lang, errors_analyzed, json.dumps(payload, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def save_language_error_failure(lang: str, error: str) -> None:
    conn = get_db()
    conn.execute(
        "INSERT INTO language_error_reports (lang, attempted_at, last_error) "
        "VALUES (?, datetime('now'), ?) "
        "ON CONFLICT(lang) DO UPDATE SET attempted_at = excluded.attempted_at, "
        "last_error = excluded.last_error",
        (lang, error),
    )
    conn.commit()
    conn.close()


def langs_with_language_errors() -> list[str]:
    conn = get_db()
    rows = conn.execute("SELECT DISTINCT lang FROM language_errors ORDER BY lang").fetchall()
    conn.close()
    return [r["lang"] for r in rows]
