"""Admin overview of the AI use per account, action and model (#1859).

PRIVACY (T71): the result holds counts, model ids and cleaned names only.
Prompts and responses are never read; purposes and action labels are cut at the
first ":" because the rest can be a word or a deck name.
"""

import logging
import os
import time
from collections import Counter
from datetime import datetime, time as dtime, timedelta, timezone

import account_context
import ai
import codex_quota
import codex_sub
import database
import database.stats
import limits
import log_privacy
import usage_limits
import web_auth
from database import accounts as accounts_db

logger = logging.getLogger(__name__)

RANGES = ("window", "today", "7d", "30d")
MAX_ACTIONS = 100
_FALLBACK_WINDOW_SECONDS = 5 * 3600
_TOTAL_KEYS = ("calls", "input_tokens", "cached_input_tokens", "output_tokens",
               "codex_pct", "cost_usd", "unpriced_calls")


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _local_midnight_utc(days_ago: int) -> str:
    day = limits._now().date() - timedelta(days=days_ago)
    return _fmt(datetime.combine(day, dtime.min))


def _window_start(primary: dict | None, now: int) -> str:
    if (primary and not primary["expired"] and primary.get("resets_at")
            and primary.get("window_mins")):
        start = primary["resets_at"] - primary["window_mins"] * 60
    else:
        start = now - _FALLBACK_WINDOW_SECONDS
    return _fmt(datetime.fromtimestamp(start, timezone.utc))


def _totals(calls: list[dict]) -> dict:
    """Unrounded sums of the call items (rounding happens in _rounded)."""
    total = dict.fromkeys(_TOTAL_KEYS, 0)
    total["codex_pct"] = total["cost_usd"] = 0.0
    for c in calls:
        total["calls"] += 1
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            total[key] += c[key]
        total["codex_pct"] += c["codex_pct"] or 0.0
        total["cost_usd"] += c["cost_usd"] or 0.0
        if c["backend"] == "api" and c["cost_usd"] is None:
            total["unpriced_calls"] += 1
    return total


def _rounded(total: dict) -> dict:
    return {**total, "codex_pct": round(total["codex_pct"], 3),
            "cost_usd": round(total["cost_usd"], 6)}


def _rank(total: dict) -> tuple:
    return (-total["codex_pct"], -total["cost_usd"],
            -(total["input_tokens"] + total["output_tokens"]))


def _call_item(row: dict, factor: float) -> dict:
    model = row["model"] or ""
    subscription = model.startswith("codex:")
    usage = {key: int(row[key] or 0)
             for key in ("input_tokens", "cached_input_tokens", "output_tokens")}
    return {
        "called_at": row["called_at"],
        "backend": "subscription" if subscription else "api",
        "model": model.removeprefix("codex:"),
        "purpose": log_privacy.safe_purpose(row["purpose"]),
        **usage,
        "codex_pct": codex_quota.call_pct(usage, factor) if subscription else None,
        "cost_usd": None if subscription else row["cost"],
        "action_id": row["action_id"],
        "action_label": str(row["action_label"] or "").split(":", 1)[0].strip(),
    }


def _label(calls: list[dict]) -> str:
    labels = Counter(c["action_label"] for c in calls if c["action_label"])
    if labels:
        return labels.most_common(1)[0][0]
    purposes = [c["purpose"] for c in calls]
    primary = [p for p in purposes if p not in database.stats._AUX_PURPOSES] or purposes
    return Counter(primary).most_common(1)[0][0]


def _group_actions(account_id: str, calls: list[dict]) -> list[dict]:
    """Actions of one account; `calls` are newest first, as read from the log."""
    groups: dict = {}
    for index, call in enumerate(reversed(calls)):  # oldest first
        key = call["action_id"] if call["action_id"] is not None else ("single", index)
        groups.setdefault(key, []).append(call)
    return [{"account_id": account_id, "label": _label(group),
             "started_at": group[0]["called_at"], "calls": group}
            for group in groups.values()]


def _read_account(account: dict, oldest: str, day_start: str, factor: float) -> dict:
    data = {"calls": [], "tts_chars": 0, "backend": None, "api_usd": 0.0, "error": False}
    try:
        ctx = web_auth.to_context_account(account)
        if not os.path.exists(ctx.db_path):
            return data  # no database yet: no use, and it must not be created here
        with account_context.use(ctx):
            rows = database.get_api_usage_rows(oldest)
            tts_chars = database.get_tts_chars_used(limits.today_key())
            backend = ai.gpt_backend()
            api_usd = database.get_api_cost_since(day_start)
        data.update(calls=[_call_item(r, factor) for r in rows], tts_chars=tts_chars,
                    backend=backend, api_usd=api_usd)
    except Exception:  # noqa: BLE001 - reported as "error", the other accounts continue
        logger.exception("could not read the usage of account %s", account["id"])
        data["error"] = True
    return data


def build(range_key: str, account_id: str | None = None) -> dict:
    """The overview for one of RANGES. `account_id` filters totals, by_action,
    by_model and actions. ValueError: unknown range; LookupError: unknown account."""
    if range_key not in RANGES:
        raise ValueError(f"Unknown range. Use one of: {', '.join(RANGES)}.")
    accounts = accounts_db.list_accounts()
    if account_id is not None and account_id not in {a["id"] for a in accounts}:
        raise LookupError("Account not found")

    now = int(time.time())
    refreshing = codex_quota.maybe_refresh_rate_limits()
    state = codex_quota.rate_limit_state(now)
    primary = state["primary"] if state else None
    weekly = state["secondary"] if state else None
    factor = codex_quota.tokens_per_percent()

    window_start = _window_start(primary, now)
    day_start = limits._day_start_utc()
    if range_key == "window":
        since = window_start
    elif range_key == "today":
        since = day_start
    else:
        since = _local_midnight_utc(6 if range_key == "7d" else 29)
    oldest = min(since, window_start, day_start)

    views = []
    selected: list[dict] = []
    actions: list[dict] = []
    app_pct = 0.0
    for a in accounts:
        data = _read_account(a, oldest, day_start, factor)
        calls = [c for c in data["calls"] if c["called_at"] >= since]
        window_pct = sum(c["codex_pct"] or 0.0 for c in data["calls"]
                         if c["called_at"] >= window_start)
        app_pct += window_pct
        if account_id is None or a["id"] == account_id:
            selected.extend(calls)
            actions.extend(_group_actions(a["id"], calls))

        owner = a["is_owner"]
        share = 0.0 if data["error"] else codex_quota.share_pct(a["id"])
        totals = _totals(calls)
        views.append({
            "id": a["id"], "username": a["username"], "display_name": a["display_name"],
            "is_owner": owner, "is_admin": a["is_admin"],
            "disabled": a["disabled_at"] is not None,
            "error": data["error"], "backend": data["backend"],
            "totals": _rounded(totals),
            "window_pct": round(window_pct, 3),
            "today": {
                "codex_pct": round(share, 3),
                "codex_allowed_pct": None if owner else round(codex_quota.allowed_pct(a["id"]), 3),
                "api_usd": round(data["api_usd"], 6),
                "api_budget_usd": None if owner else limits.ai_budget_usd(a["id"]),
                "tts_chars": data["tts_chars"],
                "tts_limit_chars": None if owner else limits.tts_limit_chars(a["id"]),
            },
            "limits": None if owner else usage_limits.get_account(a["id"]),
        })
    views.sort(key=lambda v: (not v["is_owner"],
                              -(v["totals"]["codex_pct"] + v["totals"]["cost_usd"])))

    by_label: dict[str, list] = {}
    for action in actions:
        by_label.setdefault(action["label"], []).append(action)
    by_action = []
    for label, group in by_label.items():
        by_action.append({"label": label, "actions": len(group),
                          **_totals([c for action in group for c in action["calls"]])})
    by_action.sort(key=_rank)

    by_key: dict[tuple, list] = {}
    for c in selected:
        by_key.setdefault((c["backend"], c["model"]), []).append(c)
    by_model = [{"backend": backend, "model": model, **_totals(group)}
                for (backend, model), group in by_key.items()]
    by_model.sort(key=_rank)

    actions.sort(key=lambda action: action["started_at"], reverse=True)
    action_views = []
    for action in actions[:MAX_ACTIONS]:
        calls = []
        for c in action["calls"]:
            item = {k: v for k, v in c.items() if k not in ("action_id", "action_label")}
            if item["codex_pct"] is not None:
                item["codex_pct"] = round(item["codex_pct"], 4)
            if item["cost_usd"] is not None:
                item["cost_usd"] = round(item["cost_usd"], 6)
            calls.append(item)
        action_views.append({
            "account_id": action["account_id"], "label": action["label"],
            "started_at": action["started_at"], **_rounded(_totals(action["calls"])),
            "calls": calls,
        })

    used = primary["used"] if primary else None
    return {
        "range": range_key,
        "since": since,
        "now": now,
        "plan": {
            "available": codex_sub.codex_bin() is not None,
            "known": primary is not None,
            "used_pct": used,
            "resets_at": primary.get("resets_at") if primary else None,
            "window_mins": primary.get("window_mins") if primary else None,
            "as_of": state["at"] if state else None,
            "app_pct": round(app_pct, 3),
            "outside_pct": None if used is None else round(max(0.0, used - app_pct), 3),
            "weekly": None if weekly is None else {
                "used_pct": weekly["used"], "resets_at": weekly.get("resets_at"),
                "window_mins": weekly.get("window_mins")},
        },
        "refreshing": refreshing,
        "tokens_per_percent": round(factor),
        "members_use_subscription": codex_quota.members_use_subscription(),
        "defaults": usage_limits.get_default(),
        "builtin_defaults": {
            "codex_pct": codex_quota.env_daily_pct(),
            "api_usd": limits.env_ai_budget_usd(),
            "tts_chars": limits.env_tts_limit_chars(),
        },
        "accounts": views,
        "totals": _rounded(_totals(selected)),
        "by_action": [_rounded(row) for row in by_action],
        "by_model": [_rounded(row) for row in by_model],
        "actions": action_views,
        "actions_total": len(actions),
    }
