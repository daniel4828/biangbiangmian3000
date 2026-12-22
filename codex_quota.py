"""Members on the owner's Codex subscription: daily share, calibration, extra
share on request (#1748, T66, D14).

Everything runs over the owner's ChatGPT/Codex subscription. A NON-OWNER account
of a multi-user installation may use at most a share of the subscription's
5-hour window per day (usage_limits.py: the value set in the UI, else
MEMBER_CODEX_DAILY_PCT, default 10 %). When it is used up
the member can ask the owner for more (a request, answered in the app or through
the Matrix bridge, matrix_bridge.py); an approval adds MEMBER_CODEX_GRANT_PCT
(default 10 %) for that day. The owner and single-user mode are unlimited.

Measurement. The subscription only reports `usedPercent` (integer, 1 % steps,
everybody's use together), so a member's share cannot be read from it. Instead
every Codex call is converted into WEIGHTED TOKENS

    input - cached + 0.1 * cached + output

and divided by a learned global factor `tokens_per_percent`:

  share_pct(account, day) = weighted tokens of the account's calls on `day` / tokens_per_percent

The factor starts at CODEX_TOKENS_PER_PERCENT (default 50000) and is calibrated
from rate-limit snapshots (note_rate_limits): all calls of ANY account (the
owner included) add their weighted tokens to a global counter; when a snapshot of
the same window shows that usedPercent rose by d >= 2 points, counter / d is one
sample and tokens_per_percent = 0.7 * old + 0.3 * sample (clamped). A new window
(other resetsAt, or a lower usedPercent) only resets counter and snapshot.

Everything is stored in the control database (database/accounts.py:
control_settings, codex_usage, quota_requests), so the owner sees all members
without opening their databases. Day = limits.today_key() (Europe/Berlin).
Only active in multi-user mode: single-user mode never touches the control
database from here.
"""

import json
import logging
import threading
import time
import uuid

import account_context
import codex_sub
import limits
import usage_limits
from database import accounts as accounts_db

logger = logging.getLogger(__name__)

DEFAULT_TOKENS_PER_PERCENT = 50000.0
DEFAULT_MIN_TOKENS_PER_PERCENT = 20000.0   # lower clamp, CODEX_MIN_TOKENS_PER_PERCENT
MIN_TOKENS_PER_PERCENT = DEFAULT_MIN_TOKENS_PER_PERCENT   # kept as the default's name
MAX_TOKENS_PER_PERCENT = 5_000_000.0
OUTSIDE_USE_RATIO = 0.5   # a sample below this share of the current factor is outside use
MAX_REQUESTS_PER_DAY = 3
DEFAULT_DAILY_PCT = 10.0
DEFAULT_GRANT_PCT = 10.0
CACHED_WEIGHT = 0.1
READ_INTERVAL_SECONDS = 120.0  # at most one background account/rateLimits/read per interval

SETTING_MEMBERS_USE_SUBSCRIPTION = "members_use_subscription"
KEY_TOKENS_PER_PERCENT = "codex_tokens_per_percent"
KEY_COUNTER = "codex_tokens_since_snapshot"
KEY_SNAPSHOT = "codex_snapshot"
KEY_RATE_LIMITS = "codex_rate_limits"  # latest state for the usage overview (#1859)

_cal_lock = threading.Lock()
_state_lock = threading.Lock()
_read_lock = threading.Lock()
_last_read = float("-inf")  # time.monotonic() of the last scheduled read


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

def env_daily_pct() -> float:
    """Fallback from the environment / code, without the UI limits."""
    return limits._env_number("MEMBER_CODEX_DAILY_PCT", DEFAULT_DAILY_PCT, float)


def daily_pct(account_id: str | None = None) -> float:
    """Daily share of the account; None: the default for all members."""
    return usage_limits.resolve("codex_pct", account_id, env_daily_pct())


def grant_pct() -> float:
    return limits._env_number("MEMBER_CODEX_GRANT_PCT", DEFAULT_GRANT_PCT, float)


def min_tokens_per_percent() -> float:
    value = limits._env_number("CODEX_MIN_TOKENS_PER_PERCENT",
                               DEFAULT_MIN_TOKENS_PER_PERCENT, float)
    return value if value > 0 else DEFAULT_MIN_TOKENS_PER_PERCENT


def _clamp(value: float) -> float:
    return max(min_tokens_per_percent(), min(MAX_TOKENS_PER_PERCENT, value))


def tokens_per_percent() -> float:
    """The learned factor (control setting) or the env default."""
    raw = accounts_db.get_control_setting(KEY_TOKENS_PER_PERCENT)
    if raw is not None:
        try:
            value = float(raw)
        except ValueError:
            logger.warning("control setting %s=%r is not a number - using the default",
                           KEY_TOKENS_PER_PERCENT, raw)
        else:
            if value > 0:
                return _clamp(value)
    default = limits._env_number("CODEX_TOKENS_PER_PERCENT", DEFAULT_TOKENS_PER_PERCENT, float)
    return _clamp(default) if default > 0 else DEFAULT_TOKENS_PER_PERCENT


def weighted_tokens(usage: dict) -> float:
    """Weighted tokens of one Codex call (cached input is cheap)."""
    inp = int((usage or {}).get("input_tokens") or 0)
    cached = int((usage or {}).get("cached_input_tokens") or 0)
    out = int((usage or {}).get("output_tokens") or 0)
    return max(0, inp - cached) + CACHED_WEIGHT * cached + max(0, out)


def call_pct(usage: dict, factor: float | None = None) -> float:
    """Percent of the 5-hour window one call used; pass `factor`
    (tokens_per_percent()) when calling this in a loop."""
    return weighted_tokens(usage) / (factor or tokens_per_percent())


# ---------------------------------------------------------------------------
# Owner switch
# ---------------------------------------------------------------------------

def members_use_subscription() -> bool:
    """The owner's switch (control setting, default ON)."""
    return accounts_db.get_control_setting(SETTING_MEMBERS_USE_SUBSCRIPTION, "1") != "0"


def set_members_use_subscription(enabled: bool) -> None:
    accounts_db.set_control_setting(SETTING_MEMBERS_USE_SUBSCRIPTION, "1" if enabled else "0")


def members_can_use_subscription() -> bool:
    """True when members' GPT calls go through the subscription: the Codex CLI is
    installed AND the owner's switch is on. The CLI is checked first so an
    installation without Codex never touches the control database from here."""
    if codex_sub.codex_bin() is None:
        return False
    try:
        return members_use_subscription()
    except Exception:  # noqa: BLE001 - fail to the paid API with the USD budget, but say so
        logger.exception("could not read the members_use_subscription setting - using the API")
        return False


# ---------------------------------------------------------------------------
# Share / allowed
# ---------------------------------------------------------------------------

def share_pct(account_id: str, day: str | None = None) -> float:
    day = day or limits.today_key()
    return accounts_db.get_codex_tokens(account_id, day) / tokens_per_percent()


def allowed_pct(account_id: str, day: str | None = None) -> float:
    day = day or limits.today_key()
    return daily_pct(account_id) + accounts_db.sum_quota_grants(account_id, day)


def check_quota() -> None:
    """Raise limits.CodexQuotaExceeded when the current member has used up
    today's share. The owner and single-user mode are never blocked. Called
    before every Codex call of a member (ai.py); NO fallback to the paid API."""
    if not limits.is_limited():
        return
    account = account_context.require()
    used = share_pct(account.id)
    allowed = allowed_pct(account.id)
    if used >= allowed:
        logger.info("codex quota exhausted: account=%s share=%.2f%% allowed=%.2f%%",
                    account.id, used, allowed)
        raise limits.CodexQuotaExceeded()


def account_status() -> dict:
    """The `codex` part of GET /api/account/limits."""
    off = {"enabled": False, "share_pct": None, "allowed_pct": None, "request": None}
    if not limits.is_limited():
        return off
    account = account_context.require()
    if not members_can_use_subscription():
        return off
    day = limits.today_key()
    req = accounts_db.latest_quota_request(account.id, day)
    return {
        "enabled": True,
        "share_pct": round(share_pct(account.id, day), 1),
        "allowed_pct": allowed_pct(account.id, day),
        "request": {"id": req["id"], "status": req["status"]} if req else None,
    }


# ---------------------------------------------------------------------------
# Recording and calibration
# ---------------------------------------------------------------------------

def record_call(usage: dict, estimate: dict | None = None) -> None:
    """Count one finished Codex call (any account, owner included) for the quota
    and the calibration, then schedule a rate-limit read. Multi-user mode only.
    `estimate` (same keys as usage, chars/3 by the caller) is used when the
    provider reported no counts at all, so such a call is not free.
    A failure here must not lose the answer that was already produced: it is
    logged with the traceback, not raised."""
    if not account_context.multi_user_enabled():
        return
    account = account_context.current()
    if account is None:
        return
    tokens = weighted_tokens(usage)
    if tokens <= 0 and estimate:
        tokens = weighted_tokens(estimate)
    try:
        if tokens > 0:
            accounts_db.add_codex_tokens(account_id=account.id, day=limits.today_key(),
                                         tokens=tokens, counter_key=KEY_COUNTER)
    except Exception:  # noqa: BLE001
        logger.exception("could not record %.0f Codex tokens for account %s", tokens, account.id)
        return
    maybe_refresh_rate_limits()


def _load_snapshot() -> dict | None:
    raw = accounts_db.get_control_setting(KEY_SNAPSHOT)
    if not raw:
        return None
    try:
        snap = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(snap, dict) or not isinstance(snap.get("used"), (int, float)):
        return None
    return snap


def _counter() -> float:
    try:
        return float(accounts_db.get_control_setting(KEY_COUNTER, "0") or 0)
    except ValueError:
        return 0.0


def note_rate_limits(params) -> float | None:
    """Take a rate-limit snapshot (`account/rateLimits/updated` params or the
    result of `account/rateLimits/read`) and calibrate. Returns the new
    tokens_per_percent if it changed, else None. Never raises: this runs inside
    a Codex stream and must not break it (failures are logged)."""
    try:
        _store_rate_limits(params)
    except Exception:  # noqa: BLE001 - must not break the calibration below
        logger.exception("could not store the Codex rate-limit state")
    try:
        rl = params.get("rateLimits") if isinstance(params, dict) else None
        primary = rl.get("primary") if isinstance(rl, dict) else None
        if not isinstance(primary, dict):
            return None
        used = primary.get("usedPercent")
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            return None
        resets = primary.get("resetsAt")
        with _cal_lock:
            return _calibrate(float(used), resets)
    except Exception:  # noqa: BLE001
        logger.exception("could not process a Codex rate-limit snapshot")
        return None


def _load_rate_limits() -> dict | None:
    raw = accounts_db.get_control_setting(KEY_RATE_LIMITS)
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except ValueError:
        logger.warning("control setting %s is not valid JSON - ignored", KEY_RATE_LIMITS)
        return None
    return state if isinstance(state, dict) else None


def _merge_window(new, old) -> dict | None:
    """One window of the stored state: a sparse update keeps the previous value
    of every field it does not carry."""
    old = old if isinstance(old, dict) else None
    if not isinstance(new, dict):
        return old
    merged = dict(old or {"used": None, "resets_at": None, "window_mins": None})
    if merged.get("resets_at") is not None and merged["resets_at"] <= time.time():
        merged["resets_at"] = None  # that window has ended: the new value belongs to the next one
    for source, target in (("usedPercent", "used"), ("resetsAt", "resets_at"),
                           ("windowDurationMins", "window_mins")):
        value = new.get(source)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            merged[target] = value
    return merged if merged["used"] is not None else old


def _store_rate_limits(params) -> None:
    rl = params.get("rateLimits") if isinstance(params, dict) else None
    if not isinstance(rl, dict):
        return
    with _state_lock:
        old = _load_rate_limits() or {}
        primary = _merge_window(rl.get("primary"), old.get("primary"))
        secondary = _merge_window(rl.get("secondary"), old.get("secondary"))
        if primary is None and secondary is None:
            return
        accounts_db.set_control_setting(KEY_RATE_LIMITS, json.dumps(
            {"at": int(time.time()), "primary": primary, "secondary": secondary}))


def rate_limit_state(now: float | None = None) -> dict | None:
    """The last reported state of the subscription's windows, or None. A window
    whose reset time has passed is returned as used 0 with "expired": true."""
    state = _load_rate_limits()
    if state is None:
        return None
    now = time.time() if now is None else now
    result = {"at": state.get("at"), "primary": None, "secondary": None}
    for name in ("primary", "secondary"):
        window = state.get(name)
        if not isinstance(window, dict):
            continue
        expired = window.get("resets_at") is not None and window["resets_at"] <= now
        result[name] = {**window, "expired": expired}
        if expired:
            result[name].update(used=0.0, resets_at=None)
    return result


def _calibrate(used: float, resets) -> float | None:
    snap = _load_snapshot()
    counter = _counter()
    if snap is not None and resets is None:
        resets = snap.get("resets_at")  # sparse update: same window as before
    new_window = (
        snap is None
        or (resets is not None and snap.get("resets_at") not in (None, resets))
        or used < snap["used"]
    )
    if new_window:
        if counter:
            accounts_db.add_control_number(KEY_COUNTER, -counter)
        accounts_db.set_control_setting(
            KEY_SNAPSHOT, json.dumps({"resets_at": resets, "used": used}))
        return None
    delta = used - snap["used"]
    if delta < 2:
        return None  # keep the old snapshot so the difference can grow to 2
    new = None
    if counter > 0:
        sample = counter / delta
        current = tokens_per_percent()
        if sample < OUTSIDE_USE_RATIO * current:
            # usedPercent also counts the owner's use elsewhere (CLI, other apps);
            # such a rise would push the factor down and shrink the members' share
            logger.info("calibration sample ignored (outside use): sample=%.0f current=%.0f",
                        sample, current)
        else:
            new = _clamp(0.7 * current + 0.3 * sample)
            accounts_db.set_control_setting(KEY_TOKENS_PER_PERCENT, repr(new))
            logger.info("codex calibration: %.0f tokens over +%.0f points -> tokens_per_percent=%.0f",
                        counter, delta, new)
        accounts_db.add_control_number(KEY_COUNTER, -counter)
    accounts_db.set_control_setting(
        KEY_SNAPSHOT, json.dumps({"resets_at": resets, "used": used}))
    return new


def maybe_refresh_rate_limits() -> bool:
    """Start a background `account/rateLimits/read` (at most once per
    READ_INTERVAL_SECONDS); never blocks the caller. Returns True if one was started."""
    global _last_read
    if codex_sub.codex_bin() is None:
        return False
    now = time.monotonic()
    with _read_lock:
        if now - _last_read < READ_INTERVAL_SECONDS:
            return False
        _last_read = now
    try:
        account_context.spawn(_read_and_note, name="codex-rate-limits")
    except Exception:  # noqa: BLE001
        logger.exception("could not start the rate-limit read")
        return False
    return True


def _read_and_note() -> None:
    try:
        params = codex_sub.read_rate_limits(timeout=20)
    except (codex_sub.CodexError, ValueError) as e:
        logger.warning("codex rate-limit read failed: %s", e)
        return
    note_rate_limits(params)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

class QuotaRequestLimit(Exception):
    """The account already made MAX_REQUESTS_PER_DAY requests today."""

    def __init__(self, message: str = "Too many requests today."):
        super().__init__(message)


def create_request(account_id: str) -> tuple[dict, bool]:
    """Today's pending request of the account (created or the existing one).
    Raises QuotaRequestLimit when a NEW one would be the 4th of the day."""
    day = limits.today_key()
    pending = accounts_db.latest_quota_request(account_id, day)
    if ((pending is None or pending["status"] != "pending")
            and accounts_db.count_quota_requests(account_id, day) >= MAX_REQUESTS_PER_DAY):
        raise QuotaRequestLimit()
    return accounts_db.create_quota_request(
        request_id=uuid.uuid4().hex, account_id=account_id, day=day,
        share_at_request=round(share_pct(account_id, day), 1))


def decide_request(request_id: str, status: str, decided_by: str) -> dict | None:
    """Approve ('approved': +MEMBER_CODEX_GRANT_PCT for the request's day) or deny
    a request. Idempotent; None if the request is unknown or expired."""
    if status not in ("approved", "denied"):
        raise ValueError(f"invalid decision: {status!r}")
    return accounts_db.decide_quota_request(
        request_id=request_id, status=status, decided_by=decided_by,
        grant_pct=grant_pct(), today=limits.today_key())


def pending_requests_today() -> list[dict]:
    day = limits.today_key()
    accounts_db.expire_quota_requests(day)
    return accounts_db.list_pending_quota_requests(day)


def set_matrix_event(request_id: str, event_id: str) -> None:
    accounts_db.set_quota_request_event(request_id, event_id)


def send_notification(req: dict, account: dict) -> None:
    """Tell the owner (matrix_bridge, T66 B). Failures are logged and ignored:
    the request exists and can be answered in the app."""
    try:
        import matrix_bridge
    except ImportError:
        logger.warning("matrix_bridge is not available - quota request %s is not announced",
                       req.get("id"))
        return
    try:
        # the real figures (a grant raises the allowed share), not the env defaults
        req = {**req, "allowed_pct": allowed_pct(req["account_id"], req.get("day")),
               "share_pct": share_pct(req["account_id"], req.get("day"))}
        event_id = matrix_bridge.send_quota_request(req, account)
        if event_id:
            set_matrix_event(req["id"], event_id)
    except Exception:  # noqa: BLE001
        logger.exception("could not announce quota request %s", req.get("id"))


def notify_owner(req: dict, account: dict) -> None:
    """send_notification in a background thread (the request must not wait for Matrix)."""
    account_context.spawn(send_notification, args=(req, account), name="quota-notify")
