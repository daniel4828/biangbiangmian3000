"""Language errors of the owner (#1935): ingest token, daily analysis, view.

Owner account only. Design: docs/architecture/language-errors.md.
Error texts and messages are never logged.

Imports of database / ai / web_auth are late: web_auth imports this module and
must stay importable without the schema.
"""
import hashlib
import hmac
import html
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

import account_context
import languages

logger = logging.getLogger("language_errors")

INGEST_PATH = "/api/language-errors/ingest"
TOKEN_SETTING = "language_error_token_sha256"
TOKEN_PREFIX = "bbmle_"

MAX_ERRORS = 250
MAX_MESSAGES = 80
_MESSAGE_CHARS = 500
_ID_CHARS = 100
_OCCURRED_CHARS = 40
_PHRASE_CHARS = 500
_EXPLANATION_CHARS = 1000
_STORED_MESSAGE_CHARS = 20000

FIRST_CHECK_SECONDS = 120
CHECK_SECONDS = 600
_QUIET_AFTER_IMPORT = timedelta(minutes=5)     # imports come in batches
_RETRY_AFTER_FAILURE = timedelta(hours=6)
_EARLIEST_HOUR = 5


def is_supported(lang) -> bool:
    return isinstance(lang, str) and languages.is_valid_lang(lang)


# ---------------------------------------------------------------- messages

_WAKE_RE = re.compile(r'<message\b[^>]*\btrigger="true"[^>]*>(.*?)(?:</message>|\Z)', re.DOTALL)


def clean_message(text) -> str | None:
    """The part of a stored message the owner actually wrote, or None."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if text.startswith("<wake"):
        match = _WAKE_RE.search(text)
        if not match:
            return None
        text = html.unescape(match.group(1)).strip()
    return text[:_MESSAGE_CHARS] or None


# ---------------------------------------------------------------- token

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_token() -> str:
    """A new write-only ingest token; the old one stops working. Only the hash
    is stored."""
    from database import accounts
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    accounts.set_control_setting(TOKEN_SETTING, _hash(token))
    return token


def token_configured() -> bool:
    from database import accounts
    return bool(accounts.get_control_setting(TOKEN_SETTING))


def token_valid(token: str | None) -> bool:
    from database import accounts
    stored = accounts.get_control_setting(TOKEN_SETTING)
    if not stored or not token:
        return False
    return hmac.compare_digest(_hash(token), stored)


def owner_account() -> dict | None:
    """Public account dict of the enabled owner, else None."""
    from database import accounts
    return next((a for a in accounts.list_accounts()
                 if a["is_owner"] and not a["disabled_at"]), None)


# ---------------------------------------------------------------- ingest

def _text(value, limit: int, required: bool = False) -> str | None:
    """Trimmed string, or None if the item is unusable. A required field must
    be non-empty and within the cap; an optional one is cut at the cap."""
    if value is None:
        value = ""
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        value.encode("utf-8")  # a lone surrogate cannot be stored
    except UnicodeEncodeError:
        return None
    if required:
        return value if value and len(value) <= limit else None
    return value[:limit]


def _item(raw) -> dict | None:
    if not isinstance(raw, dict) or not is_supported(raw.get("lang")):
        return None
    item = {
        "id": _text(raw.get("id"), _ID_CHARS, required=True),
        "lang": raw["lang"],
        "occurred_at": _text(raw.get("occurred_at"), _OCCURRED_CHARS, required=True),
        "wrong": _text(raw.get("wrong"), _PHRASE_CHARS, required=True),
        "correct": _text(raw.get("correct"), _PHRASE_CHARS, required=True),
        "pinyin": _text(raw.get("pinyin"), _PHRASE_CHARS),
        "explanation": _text(raw.get("explanation"), _EXPLANATION_CHARS),
        "message": _text(raw.get("message"), _STORED_MESSAGE_CHARS),
    }
    if any(v is None for v in item.values()):
        return None
    item["message"] = item["message"] or None
    return item


def ingest(items: list) -> dict:
    import database
    usable = [item for item in map(_item, items) if item is not None]
    added = database.add_language_errors(usable)
    return {"received": len(items), "added": added, "skipped": len(items) - len(usable)}


# ---------------------------------------------------------------- analysis

_running: set[str] = set()
_running_lock = threading.Lock()


def claim(lang: str) -> bool:
    """Mark `lang` as running. False if it already is."""
    with _running_lock:
        if lang in _running:
            return False
        _running.add(lang)
        return True


def release(lang: str) -> None:
    with _running_lock:
        _running.discard(lang)


def is_running(lang: str) -> bool:
    with _running_lock:
        return lang in _running


def run_analysis(lang: str, claimed: bool = False) -> bool:
    """Analyse the errors of `lang` in the current account and save the report.
    False if an analysis of this language is already running. `claimed`: the
    caller has already called claim(). A failure is logged, stored and raised."""
    if not claimed and not claim(lang):
        return False
    import ai
    import database
    try:
        rows = database.list_language_errors(lang, MAX_ERRORS)  # newest first
        if not rows:
            raise ValueError("There are no errors to analyse.")
        messages = list(dict.fromkeys(
            m for m in (clean_message(r["message"]) for r in rows) if m))[:MAX_MESSAGES]
        old = database.get_language_error_report(lang)
        previous = [t["title"] for t in ((old or {}).get("payload") or {}).get("top_errors", [])]
        known = [w["word_zh"] for w in database.list_known_words(lang)]
        report = ai.analyze_language_errors(
            lang, rows[::-1], messages[::-1], previous, known)
        have = database.entry_ids_for_forms([w["word"] for w in report["words"]], lang)
        for word in report["words"]:
            word["in_collection"] = word["word"] in have
        database.save_language_error_report(lang, report, len(rows))
    except Exception as e:
        # Only our own ValueError messages are known to be free of content.
        reason = str(e)[:200] if type(e) is ValueError else f"Analysis failed ({type(e).__name__})."
        logger.exception("language error analysis failed (lang=%s)", lang)
        database.save_language_error_failure(lang, reason)
        raise
    finally:
        release(lang)
    return True


def _utc(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def is_due(lang: str, now_local: datetime | None = None) -> bool:
    """Should the daily analysis of `lang` run now? `now_local` is in the
    process time zone (Europe/Berlin, app_tz.py)."""
    import database
    now = (now_local or datetime.now()).astimezone()
    stats = database.language_error_stats(lang)
    if not stats["count"] or now - _utc(stats["last_received_at"]) < _QUIET_AFTER_IMPORT:
        return False
    report = database.get_language_error_report(lang)
    if report is None:
        return True
    if report["last_error"] and now - _utc(report["attempted_at"]) < _RETRY_AFTER_FAILURE:
        return False
    if report["analyzed_at"] is None:
        return True
    return (now.hour >= _EARLIEST_HOUR
            and _utc(report["analyzed_at"]).astimezone().date() < now.date()
            and database.language_errors_received_after(lang, report["analyzed_at"]) > 0)


# ---------------------------------------------------------------- view

def _iso(ts: str | None) -> str | None:
    return ts.replace(" ", "T") + "Z" if ts else None


def view(lang: str) -> dict:
    """Answer of GET /api/language-errors."""
    import database
    stats = database.language_error_stats(lang)
    row = database.get_language_error_report(lang)
    report = None
    if row and row["payload"] is not None:
        payload = row["payload"]
        known = {w["word_zh"].casefold() for w in database.list_known_words(lang)}
        ids = database.entry_ids_for_forms([w["word"] for w in payload["words"]], lang)
        words = []
        for w in payload["words"]:
            # gone: marked as known since, or added by him since the analysis
            if w["word"].casefold() in known or (not w["in_collection"] and w["word"] in ids):
                continue
            words.append({"word": w["word"], "pinyin": w["pinyin"], "meaning": w["meaning"],
                          "reason": w["reason"], "word_id": ids.get(w["word"])})
        report = {
            "analyzed_at": _iso(row["analyzed_at"]),
            "errors_analyzed": row["errors_analyzed"],
            "summary": payload["summary"],
            "top_errors": payload["top_errors"],
            "words": words,
        }
    return {
        "connected": token_configured() or stats["count"] > 0,
        "count": stats["count"],
        "last_received_at": _iso(stats["last_received_at"]),
        "running": is_running(lang),
        "last_error": row["last_error"] if row else None,
        "report": report,
    }


# ---------------------------------------------------------------- daily loop

_loop_thread: threading.Thread | None = None
_loop_lock = threading.Lock()


def run_due() -> None:
    """One round of the loop: analyse every language of the owner that is due."""
    import database
    import web_auth
    account = owner_account()
    if account is None or not os.path.exists(account["db_path"]):
        return
    with account_context.use(web_auth.to_context_account(account)):
        for lang in database.langs_with_language_errors():
            try:
                # one action per language in the AI usage overview
                with database.request_action():
                    if is_supported(lang) and is_due(lang):
                        run_analysis(lang)
            except Exception:  # noqa: BLE001 - the other languages still run
                logger.exception("language error check failed (lang=%s)", lang)


def _loop() -> None:
    time.sleep(FIRST_CHECK_SECONDS)
    while True:
        try:
            run_due()
        except Exception:  # noqa: BLE001 - the loop must survive anything
            logger.exception("language error loop failed")
        time.sleep(CHECK_SECONDS)


def start_loop() -> bool:
    """Start the daily-analysis thread once (idempotent). False if already running."""
    global _loop_thread
    with _loop_lock:
        if _loop_thread is not None and _loop_thread.is_alive():
            return False
        # the thread sets the owner's account context itself
        _loop_thread = threading.Thread(target=_loop, name="language-errors", daemon=True)
        _loop_thread.start()
    return True
