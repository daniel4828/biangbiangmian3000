"""Per-account usage limits that the owner edits in the UI (#1859).

Stored in the control database as control settings (JSON holding only the set
fields):

  usage_limits:default       applies to every member
  usage_limits:account:<id>  overrides the default for one account

Precedence: account override -> default -> the caller's fallback (environment
variable or code default). limits.py and codex_quota.py import this module, so
it must not import them.
"""

import json
import logging

import account_context
from database import accounts as accounts_db

logger = logging.getLogger(__name__)

# field -> (type, maximum); the minimum is 0 for all of them.
FIELDS = {
    "codex_pct": (float, 500),            # % of one 5-hour window per day
    "api_usd": (float, 1000),             # paid API, USD per day
    "tts_chars": (int, 10_000_000),       # new TTS characters per day
}

KEY_DEFAULT = "usage_limits:default"
_KEY_ACCOUNT_PREFIX = "usage_limits:account:"


def _check(field: str, value):
    """The value converted to the field's type; ValueError with a readable text."""
    kind, maximum = FIELDS[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number.")
    if not 0 <= value <= maximum:  # also rejects NaN and infinity
        raise ValueError(f"{field} must be between 0 and {maximum}.")
    if kind is int and value != int(value):
        raise ValueError(f"{field} must be a whole number.")
    return kind(value)


def _load(key: str) -> dict:
    result = dict.fromkeys(FIELDS)
    raw = accounts_db.get_control_setting(key)
    if raw is None:
        return result
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        logger.warning("control setting %s is not a JSON object - ignored", key)
        return result
    for field in FIELDS:
        if data.get(field) is None:
            continue
        try:
            result[field] = _check(field, data[field])
        except ValueError as e:
            logger.warning("control setting %s: %s - treated as not set", key, e)
    return result


def _store(key: str, values: dict) -> None:
    unknown = set(values) - set(FIELDS)
    if unknown:
        raise ValueError(f"Unknown limit: {', '.join(sorted(unknown))}.")
    clean = {f: _check(f, values[f]) for f in FIELDS if values.get(f) is not None}
    accounts_db.set_control_setting(key, json.dumps(clean))


def get_default() -> dict:
    """All three fields; None = not set."""
    return _load(KEY_DEFAULT)


def get_account(account_id: str) -> dict:
    """The account's own overrides; None = not set."""
    return _load(_KEY_ACCOUNT_PREFIX + account_id)


def set_default(values: dict) -> None:
    """Replace the default limits (a missing or None field is unset)."""
    _store(KEY_DEFAULT, values)


def set_account(account_id: str, values: dict) -> None:
    """Replace the account's overrides (a missing or None field is unset)."""
    _store(_KEY_ACCOUNT_PREFIX + account_id, values)


def resolve(field: str, account_id: str | None, fallback):
    """Account override -> default -> fallback. Single-user mode returns the
    fallback without touching the control database."""
    if not account_context.multi_user_enabled():
        return fallback
    if account_id is not None:
        value = get_account(account_id)[field]
        if value is not None:
            return value
    value = get_default()[field]
    return fallback if value is None else value
