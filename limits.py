"""Cost limits per account (#1748, T43): daily AI budget and daily new-TTS characters.

The owner pays every provider key (RISKS.md R4), so each NON-OWNER account of a
multi-user installation gets two daily limits. The owner and single-user mode
(MULTI_USER off) are unlimited.

  AI_DAILY_BUDGET_USD   default 0.50  USD of model calls per account and day
  TTS_DAILY_NEW_CHARS   default 20000 characters of NEW (uncached) speech per day
  MEMBER_AI_MODELS      default gpt-6-luna  comma list of models members may use;
                        any other requested model is replaced by the first one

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
from datetime import datetime, time as dtime, timezone

from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse

import account_context
import database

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


def ai_budget_usd() -> float:
    return _env_number("AI_DAILY_BUDGET_USD", DEFAULT_AI_DAILY_BUDGET_USD, float)


def tts_limit_chars() -> int:
    return _env_number("TTS_DAILY_NEW_CHARS", DEFAULT_TTS_DAILY_NEW_CHARS, int)


def is_limited() -> bool:
    """True for a non-owner account in multi-user mode. No account (CLI, tests,
    single-user mode) is never limited."""
    if not account_context.multi_user_enabled():
        return False
    account = account_context.current()
    return account is not None and not account.is_owner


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
    budget = ai_budget_usd()
    spent = ai_spent_usd()
    if spent >= budget:
        account = account_context.current()
        logger.info("ai budget exhausted: account=%s spent=%.4f budget=%.2f",
                    account.id if account else "?", spent, budget)
        raise BudgetExceeded()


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
    return {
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
    app.add_exception_handler(TTSLimitExceeded, _handler)
    app.include_router(router)
