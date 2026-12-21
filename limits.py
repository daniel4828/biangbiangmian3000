"""Cost limits per account (#1748, T43): daily AI budget and daily new-TTS characters.

The owner pays every provider key (RISKS.md R4), so each NON-OWNER account of a
multi-user installation gets two daily limits. The owner and single-user mode
(MULTI_USER off) are unlimited.

  AI_DAILY_BUDGET_USD   default 0.50  USD of model calls per account and day
  TTS_DAILY_NEW_CHARS   default 20000 characters of NEW (uncached) speech per day
  AI_MAX_CONCURRENT     default 4  parallel AI calls per member account (429 ai_busy)
  MEMBER_AI_MODELS      default gpt-6-luna  comma list of models members may use;
                        any other requested model is replaced by the first one

AI_DAILY_BUDGET_USD and TTS_DAILY_NEW_CHARS are only the fallback: the limits
the owner sets in the UI (usage_limits.py, #1859) win, a per-account value over
the default for all members.

"Day" is the calendar day of the application time zone (Europe/Berlin, set by
app_tz): midnight to midnight. Deliberately NOT database.anki_today(): that
day ends at the configurable cut-off hour (default 05:00), which is a learning
concept; a budget that "resets tomorrow" should reset at the date change users
see on their clock. The spend is summed from the account's own api_call_log
(UTC timestamps), so the local midnight is converted to UTC for the query.

Enforcement points: ai._call_api / ai._stream_api call check_ai_budget() before
any provider call; tts._ensure_cached calls check_tts_chars() / record_tts_chars()
around a real synthesis. Cached audio is never counted or blocked.

This module imports nothing from ai/tts at module level (they import it).
"""

import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime, time as dtime, timezone

from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse

import account_context
import database
import usage_limits

logger = logging.getLogger(__name__)

DEFAULT_AI_DAILY_BUDGET_USD = 0.50
DEFAULT_TTS_DAILY_NEW_CHARS = 20000
DEFAULT_MEMBER_AI_MODELS = ("gpt-6-luna",)

AI_BUDGET_MESSAGE = "Today's AI limit for your account is used up. It resets tomorrow."
TTS_LIMIT_MESSAGE = "Today's new-audio limit for your account is used up. It resets tomorrow."


class BudgetExceeded(Exception):
    """The account's daily AI budget is used up. str(e) is user-facing."""

    code = "ai_budget_exceeded"

    def __init__(self, message: str = AI_BUDGET_MESSAGE):
        super().__init__(message)


class AIBusy(BudgetExceeded):
    """Too many parallel AI requests for this account. A BudgetExceeded subclass
    on purpose: every existing `except BudgetExceeded: raise` keeps working."""

    code = "ai_busy"

    def __init__(self, message: str = "Too many AI requests at once. Try again in a moment."):
        super().__init__(message)


CODEX_QUOTA_MESSAGE = "Today's AI share is used up."


class CodexQuotaExceeded(BudgetExceeded):
    """A member used up today's share of the owner's Codex subscription (T66,
    codex_quota.py). A BudgetExceeded subclass on purpose: every existing
    `except BudgetExceeded: raise` keeps working. There is NO fallback to the
    paid API for this error."""

    code = "codex_quota"

    def __init__(self, message: str = CODEX_QUOTA_MESSAGE):
        super().__init__(message)


class TTSLimitExceeded(Exception):
    """The account's daily new-speech characters are used up. str(e) is user-facing."""

    code = "tts_limit_exceeded"

    def __init__(self, message: str = TTS_LIMIT_MESSAGE):
        super().__init__(message)


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

def _env_number(name: str, default, cast):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = cast(raw)
    except ValueError:
        logger.warning("%s=%r is not a number — using the default %s", name, raw, default)
        return default
    if value < 0:
        logger.warning("%s=%r is negative — using the default %s", name, raw, default)
        return default
    return value


def env_ai_budget_usd() -> float:
    """Fallback from the environment / code, without the UI limits."""
    return _env_number("AI_DAILY_BUDGET_USD", DEFAULT_AI_DAILY_BUDGET_USD, float)


def env_tts_limit_chars() -> int:
    return _env_number("TTS_DAILY_NEW_CHARS", DEFAULT_TTS_DAILY_NEW_CHARS, int)


def _context_account_id(account_id: str | None) -> str | None:
    if account_id is not None:
        return account_id
    account = account_context.current()
    return account.id if account else None


def ai_budget_usd(account_id: str | None = None) -> float:
    """Daily USD budget of the account (None: the current one; without any
    account only the default applies)."""
    return usage_limits.resolve("api_usd", _context_account_id(account_id), env_ai_budget_usd())


def tts_limit_chars(account_id: str | None = None) -> int:
    return usage_limits.resolve("tts_chars", _context_account_id(account_id),
                                env_tts_limit_chars())


def is_limited() -> bool:
    """True for a non-owner account in multi-user mode. Fails closed: in
    multi-user mode a missing account (a thread that lost its context) counts
    as limited. Single-user mode and CLIs (MULTI_USER off) are never limited."""
    if not account_context.multi_user_enabled():
        return False
    account = account_context.current()
    return account is None or not account.is_owner


def _now() -> datetime:
    """Current application time (a hook for tests)."""
    return datetime.now()


def today_key() -> str:
    return _now().date().isoformat()


def _day_start_utc() -> str:
    """Local midnight of today as UTC 'YYYY-MM-DD HH:MM:SS' (api_call_log format)."""
    local_midnight = datetime.combine(_now().date(), dtime.min)
    return local_midnight.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# AI
# ---------------------------------------------------------------------------

def ai_spent_usd() -> float:
    return database.get_api_cost_since(_day_start_utc())


def member_ai_models() -> tuple[str, ...]:
    raw = os.environ.get("MEMBER_AI_MODELS", "")
    models = tuple(m.strip() for m in raw.split(",") if m.strip())
    return models or DEFAULT_MEMBER_AI_MODELS


def effective_model(model: str) -> str:
    """The model actually used for the current account (review finding 5).

    Members may only use the cheap models in MEMBER_AI_MODELS: the owner pays,
    and the daily budget is checked before a call, so one expensive call could
    overshoot it by a lot. Anything else is replaced by the first allowed
    model. The owner and single-user mode keep their choice."""
    if not is_limited():
        return model
    allowed = member_ai_models()
    if model in allowed:
        return model
    logger.info("member model %s replaced by %s", model, allowed[0])
    return allowed[0]


def check_ai_budget() -> None:
    """Raise BudgetExceeded if the current account has used up today's budget."""
    if not is_limited():
        return
    account = account_context.require()  # multi-user without account: fail closed, no DB access
    budget = ai_budget_usd()
    spent = ai_spent_usd()
    if spent >= budget:
        logger.info("ai budget exhausted: account=%s spent=%.4f budget=%.2f",
                    account.id, spent, budget)
        raise BudgetExceeded()


# ---------------------------------------------------------------------------
# AI concurrency per account (review S2c)
# ---------------------------------------------------------------------------

# 4: the app itself runs up to 4 AI calls at once for one request (tense
# batches, ai._TENSE_MAX_WORKERS; story chunks 3). A lower default would make a
# member's own story generation fail with ai_busy.
DEFAULT_AI_MAX_CONCURRENT = 4
AI_SLOT_WAIT_SECONDS = 180.0  # a hook for tests

_slots: dict[str, tuple[int, threading.BoundedSemaphore]] = {}
_slots_lock = threading.Lock()


def ai_max_concurrent() -> int:
    return max(1, _env_number("AI_MAX_CONCURRENT", DEFAULT_AI_MAX_CONCURRENT, int))


def _slot_for(account_id: str) -> threading.BoundedSemaphore:
    limit = ai_max_concurrent()
    with _slots_lock:
        entry = _slots.get(account_id)
        if entry is None or entry[0] != limit:
            entry = (limit, threading.BoundedSemaphore(limit))
            _slots[account_id] = entry
        return entry[1]


@contextmanager
def ai_slot():
    """Hold one of the account's AI slots for the block. Limited accounts only
    (owner / single-user: no-op). Waits up to AI_SLOT_WAIT_SECONDS, then raises
    AIBusy (429, code ai_busy)."""
    if not is_limited():
        yield
        return
    account = account_context.require()
    sem = _slot_for(account.id)
    if not sem.acquire(timeout=AI_SLOT_WAIT_SECONDS):
        logger.info("ai busy: account=%s has %d requests in flight", account.id, ai_max_concurrent())
        raise AIBusy()
    try:
        yield
    finally:
        sem.release()


# ---------------------------------------------------------------------------
# TTS (new synthesis only)
# ---------------------------------------------------------------------------

def check_tts_chars(chars: int) -> None:
    """Raise TTSLimitExceeded if synthesizing `chars` NEW characters would pass
    today's limit."""
    if not is_limited():
        return
    if database.get_tts_chars_used(today_key()) + chars > tts_limit_chars():
        raise TTSLimitExceeded()


def record_tts_chars(chars: int) -> None:
    """Count `chars` successfully synthesized characters (call after the audio
    file exists)."""
    if not is_limited():
        return
    database.add_tts_chars_used(today_key(), chars)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def error_response(exc: Exception) -> JSONResponse:
    """429 JSON {code, detail} for BudgetExceeded / TTSLimitExceeded."""
    return JSONResponse(status_code=429, content={"code": exc.code, "detail": str(exc)})


router = APIRouter()


@router.get("/api/account/limits")
def account_limits():
    limited = is_limited()
    import codex_quota  # lazy: codex_quota imports this module
    return {
        "codex": codex_quota.account_status(),
        "ai": {
            "budget_usd": ai_budget_usd() if limited else None,
            "spent_usd": round(ai_spent_usd(), 4),
            "unlimited": not limited,
        },
        "tts": {
            "limit_chars": tts_limit_chars() if limited else None,
            "used_chars": database.get_tts_chars_used(today_key()),
            "unlimited": not limited,
        },
    }


def install(app: FastAPI) -> None:
    """Register the 429 handlers and the limits route on the app."""
    async def _handler(request, exc):
        return error_response(exc)

    app.add_exception_handler(BudgetExceeded, _handler)
    app.add_exception_handler(AIBusy, _handler)
    app.add_exception_handler(CodexQuotaExceeded, _handler)
    app.add_exception_handler(TTSLimitExceeded, _handler)
    app.include_router(router)
