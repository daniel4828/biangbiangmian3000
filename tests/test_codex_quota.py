"""Members on the owner's Codex subscription (#1748, T66, D14): weighted tokens,
calibration, daily share and quota enforcement, grants, requests, the routes and
the owner switch. Synthetic data only; Codex is faked one level BELOW the checks
(codex_sub.complete / codex_sub.stream / codex_sub.subprocess.Popen).
"""
import os
import sqlite3
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi import APIRouter

import account_context
import ai
import codex_quota
import codex_sub
import database
import limits
import web_auth
from database import accounts

# Fixtures and helpers of the cost-limit and auth tests.
from test_auth_routes import ORIGIN, PW2, alice, ben, logged_in, world  # noqa: F401
from test_codex_stream import _FakeProc, _j, _script
from test_cost_limits import (  # noqa: F401
    MSGS, _clean, _client, _spend, accts, provider,
)

_REAL_REFRESH = codex_quota.maybe_refresh_rate_limits

PRIMARY = "primary"


def _snap(used, resets=1000):
    primary = {"usedPercent": used, "windowDurationMins": 300}
    if resets is not None:
        primary["resetsAt"] = resets
    return {"rateLimits": {PRIMARY: primary}}


def _usage(tokens):
    """A usage dict whose weighted tokens are exactly `tokens` (output only)."""
    return {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": tokens}


@pytest.fixture(autouse=True)
def ctl(tmp_path, monkeypatch):
    """Own control database, Codex 'installed', no real background reads."""
    for name in ("MEMBER_CODEX_DAILY_PCT", "MEMBER_CODEX_GRANT_PCT", "CODEX_TOKENS_PER_PERCENT",
                 "CODEX_MIN_TOKENS_PER_PERCENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "ctl-accounts.db"))
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: "/fake/codex")
    monkeypatch.setattr(codex_quota, "maybe_refresh_rate_limits", lambda: False)
    monkeypatch.setattr(codex_quota, "_last_read", float("-inf"))


def _boom(*a, **k):
    raise AssertionError("must not be called")


def _record(account, tokens):
    with account_context.use(account):
        codex_quota.record_call(_usage(tokens))


# ---------------------------------------------------------------------------
# Weighted tokens, control settings, schema
# ---------------------------------------------------------------------------

def test_weighted_tokens_counts_cached_input_cheaply():
    usage = {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 50}
    assert codex_quota.weighted_tokens(usage) == pytest.approx(600 + 40 + 50)
    assert codex_quota.weighted_tokens({}) == 0
    assert codex_quota.weighted_tokens(None) == 0


def test_control_settings_roundtrip():
    assert accounts.get_control_setting("k") is None
    assert accounts.get_control_setting("k", "d") == "d"
    accounts.set_control_setting("k", "v1")
    accounts.set_control_setting("k", "v2")
    assert accounts.get_control_setting("k", "d") == "v2"


def test_version_1_control_database_is_upgraded(tmp_path, monkeypatch):
    # ein echtes Steuerarchiv anlegen, dann auf den Stand von Version 1 zurückbauen
    path = tmp_path / "old.db"
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(path))
    accounts.init_accounts_db()
    conn = sqlite3.connect(path)
    for table in ("control_settings", "codex_usage", "quota_requests"):
        conn.execute(f"DROP TABLE {table}")
    conn.execute("PRAGMA user_version=1")
    conn.commit()
    conn.close()
    accounts._ready.discard(str(path.resolve()))
    accounts._ready.discard(os.path.abspath(path))
    accounts.set_control_setting("x", "1")
    assert accounts.get_control_setting("x") == "1"
    assert accounts.list_pending_quota_requests("2026-01-01") == []


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------

def test_calibration_learns_from_a_rise_of_four_points(accts):
    assert codex_quota.note_rate_limits(_snap(10)) is None        # baseline
    _record(accts.owner, 60_000)                                   # the owner feeds it too
    _record(accts.m1, 40_000)
    assert codex_quota.note_rate_limits(_snap(14)) == pytest.approx(0.7 * 50000 + 0.3 * 25000)
    assert codex_quota.tokens_per_percent() == pytest.approx(42500)
    assert float(accounts.get_control_setting(codex_quota.KEY_COUNTER)) == pytest.approx(0)


def test_a_rise_of_one_point_waits_and_accumulates(accts):
    codex_quota.note_rate_limits(_snap(10))
    _record(accts.m1, 100_000)
    assert codex_quota.note_rate_limits(_snap(11)) is None
    assert codex_quota.tokens_per_percent() == 50000
    assert float(accounts.get_control_setting(codex_quota.KEY_COUNTER)) == pytest.approx(100_000)
    # the difference is measured from the old snapshot: 10 -> 12 is two points
    assert codex_quota.note_rate_limits(_snap(12)) == pytest.approx(0.7 * 50000 + 0.3 * 50000)


def test_sparse_update_without_resets_at_is_the_same_window(accts):
    codex_quota.note_rate_limits(_snap(10, resets=1000))
    _record(accts.m1, 100_000)
    assert codex_quota.note_rate_limits(_snap(12, resets=None)) is not None


def test_new_window_only_resets_the_counter(accts):
    codex_quota.note_rate_limits(_snap(80, resets=1000))
    _record(accts.m1, 100_000)
    assert codex_quota.note_rate_limits(_snap(5, resets=2000)) is None   # other resetsAt
    assert codex_quota.tokens_per_percent() == 50000
    assert float(accounts.get_control_setting(codex_quota.KEY_COUNTER)) == pytest.approx(0)
    _record(accts.m1, 100_000)
    assert codex_quota.note_rate_limits(_snap(2, resets=2000)) is None   # lower usedPercent
    assert codex_quota.tokens_per_percent() == 50000


def test_calibration_is_clamped(accts):
    accounts.set_control_setting(codex_quota.KEY_TOKENS_PER_PERCENT, "20000")
    codex_quota.note_rate_limits(_snap(10))
    _record(accts.m1, 500_000)                         # sample 10000 = exactly 0.5 x factor: accepted
    assert codex_quota.note_rate_limits(_snap(60)) == codex_quota.MIN_TOKENS_PER_PERCENT   # 17000 -> 20000
    assert codex_quota.MIN_TOKENS_PER_PERCENT == 20000
    accounts.set_control_setting(codex_quota.KEY_TOKENS_PER_PERCENT, "5000000")
    _record(accts.m1, 10**12)
    assert codex_quota.note_rate_limits(_snap(62)) == codex_quota.MAX_TOKENS_PER_PERCENT


def test_sample_from_outside_use_is_ignored_but_resets_the_counter(accts, caplog):
    import logging
    codex_quota.note_rate_limits(_snap(10))
    _record(accts.m1, 20_000)                          # +4 points, but only 5000 tokens/point
    with caplog.at_level(logging.INFO, logger="codex_quota"):
        assert codex_quota.note_rate_limits(_snap(14)) is None
    assert "calibration sample ignored (outside use)" in caplog.text
    assert codex_quota.tokens_per_percent() == 50000               # unchanged
    assert float(accounts.get_control_setting(codex_quota.KEY_COUNTER)) == pytest.approx(0)
    assert '"used": 14' in accounts.get_control_setting(codex_quota.KEY_SNAPSHOT)


def test_factor_never_falls_below_the_env_minimum(accts, monkeypatch):
    monkeypatch.setenv("CODEX_MIN_TOKENS_PER_PERCENT", "45000")
    assert codex_quota.tokens_per_percent() == 50000
    accounts.set_control_setting(codex_quota.KEY_TOKENS_PER_PERCENT, "30000")
    assert codex_quota.tokens_per_percent() == 45000
    monkeypatch.delenv("CODEX_MIN_TOKENS_PER_PERCENT")
    assert codex_quota.tokens_per_percent() == 30000


def test_unusable_snapshots_are_ignored():
    assert codex_quota.note_rate_limits(None) is None
    assert codex_quota.note_rate_limits({"rateLimits": {}}) is None
    assert codex_quota.note_rate_limits({"rateLimits": {"primary": {"usedPercent": "x"}}}) is None


def test_env_default_for_tokens_per_percent(monkeypatch):
    monkeypatch.setenv("CODEX_TOKENS_PER_PERCENT", "1000000")
    assert codex_quota.tokens_per_percent() == 1_000_000
    accounts.set_control_setting(codex_quota.KEY_TOKENS_PER_PERCENT, "70000")
    assert codex_quota.tokens_per_percent() == 70000   # learned value wins


# ---------------------------------------------------------------------------
# Share, quota, grants
# ---------------------------------------------------------------------------

def test_member_is_blocked_at_the_daily_share_owner_is_not(accts):
    _record(accts.m1, 499_999)                         # 9.99999 % of 50000 tokens/%
    with account_context.use(accts.m1):
        codex_quota.check_quota()
    _record(accts.m1, 1)                               # 10 %
    with account_context.use(accts.m1):
        with pytest.raises(limits.CodexQuotaExceeded) as e:
            codex_quota.check_quota()
        assert e.value.code == "codex_quota"
        assert str(e.value) == "Today's AI share is used up."
        assert isinstance(e.value, limits.BudgetExceeded)
    _record(accts.owner, 50_000_000)
    with account_context.use(accts.owner):
        codex_quota.check_quota()                      # unlimited
    with account_context.use(accts.m2):
        codex_quota.check_quota()                      # m2 has its own share


def test_single_user_mode_is_unlimited_and_touches_no_control_database(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    codex_quota.record_call(_usage(10**9))
    codex_quota.check_quota()
    assert not (tmp_path / "ctl-accounts.db").exists()


def test_grant_adds_to_the_allowed_share_for_today_only(accts):
    _record(accts.m1, 500_000)
    with account_context.use(accts.m1):
        req, created = codex_quota.create_request(accts.m1.id)
        assert created and req["status"] == "pending"
        with pytest.raises(limits.CodexQuotaExceeded):
            codex_quota.check_quota()                  # a pending request changes nothing
    decided = codex_quota.decide_request(req["id"], "approved", "owner-id")
    assert decided["status"] == "approved" and decided["grant_pct"] == 10
    with account_context.use(accts.m1):
        assert codex_quota.allowed_pct(accts.m1.id) == 20
        codex_quota.check_quota()
    _record(accts.m1, 500_000)                         # 20 %
    with account_context.use(accts.m1):
        with pytest.raises(limits.CodexQuotaExceeded):
            codex_quota.check_quota()
    assert codex_quota.allowed_pct(accts.m2.id) == 10  # other accounts unaffected
    tomorrow = limits._now() + timedelta(days=1)
    assert codex_quota.allowed_pct(accts.m1.id, tomorrow.date().isoformat()) == 10


def test_grant_and_daily_share_follow_the_env(accts, monkeypatch):
    monkeypatch.setenv("MEMBER_CODEX_DAILY_PCT", "2")
    monkeypatch.setenv("MEMBER_CODEX_GRANT_PCT", "5")
    _record(accts.m1, 100_000)                         # 2 %
    with account_context.use(accts.m1):
        with pytest.raises(limits.CodexQuotaExceeded):
            codex_quota.check_quota()
        req, _ = codex_quota.create_request(accts.m1.id)
    assert codex_quota.decide_request(req["id"], "approved", "o")["grant_pct"] == 5
    assert codex_quota.allowed_pct(accts.m1.id) == 7


def test_denied_request_grants_nothing(accts):
    req, _ = codex_quota.create_request(accts.m1.id)
    denied = codex_quota.decide_request(req["id"], "denied", "owner-id")
    assert denied["status"] == "denied" and denied["grant_pct"] == 0
    assert codex_quota.allowed_pct(accts.m1.id) == 10


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

def test_one_pending_request_per_account_and_day(accts):
    first, created1 = codex_quota.create_request(accts.m1.id)
    second, created2 = codex_quota.create_request(accts.m1.id)
    other, created3 = codex_quota.create_request(accts.m2.id)
    assert created1 and not created2 and created3
    assert second["id"] == first["id"] and other["id"] != first["id"]
    pending = codex_quota.pending_requests_today()
    assert {r["id"] for r in pending} == {first["id"], other["id"]}
    keys = {"id", "account_id", "username", "display_name", "day", "status",
            "share_at_request", "grant_pct", "matrix_event_id", "created_at"}
    assert keys <= set(pending[0])
    # after a decision the member may ask again
    codex_quota.decide_request(first["id"], "denied", "o")
    third, created4 = codex_quota.create_request(accts.m1.id)
    assert created4 and third["id"] != first["id"]


def test_share_at_request_is_stored(accts):
    _record(accts.m1, 250_000)                         # 5 %
    req, _ = codex_quota.create_request(accts.m1.id)
    assert req["share_at_request"] == pytest.approx(5.0)


def test_decide_is_idempotent_and_unknown_is_none(accts):
    req, _ = codex_quota.create_request(accts.m1.id)
    a = codex_quota.decide_request(req["id"], "approved", "o")
    b = codex_quota.decide_request(req["id"], "approved", "o")
    c = codex_quota.decide_request(req["id"], "denied", "o")     # too late: unchanged
    assert a == b == c and c["status"] == "approved"
    assert accounts.sum_quota_grants(accts.m1.id, limits.today_key()) == 10   # counted once
    assert codex_quota.decide_request("nope", "approved", "o") is None
    with pytest.raises(ValueError):
        codex_quota.decide_request(req["id"], "maybe", "o")
    actions = [e["action"] for e in accounts.list_audit()]
    assert actions.count("quota_approved") == 1
    assert "quota_denied" not in actions and "quota_requested" in actions


def test_requests_of_earlier_days_expire(accts, monkeypatch):
    real_now = limits._now
    monkeypatch.setattr(limits, "_now", lambda: real_now() - timedelta(days=1))
    old, _ = codex_quota.create_request(accts.m1.id)
    monkeypatch.setattr(limits, "_now", real_now)
    assert codex_quota.pending_requests_today() == []
    assert accounts.get_quota_request(old["id"])["status"] == "expired"
    assert codex_quota.decide_request(old["id"], "approved", "o") is None
    assert accounts.sum_quota_grants(accts.m1.id, limits.today_key()) == 0
    fresh, created = codex_quota.create_request(accts.m1.id)
    assert created and fresh["id"] != old["id"]


def test_decide_expires_a_stale_pending_request_lazily(accts, monkeypatch):
    real_now = limits._now
    monkeypatch.setattr(limits, "_now", lambda: real_now() - timedelta(days=1))
    old, _ = codex_quota.create_request(accts.m1.id)
    monkeypatch.setattr(limits, "_now", real_now)
    assert codex_quota.decide_request(old["id"], "approved", "o") is None   # no pending_requests_today() before
    assert accounts.get_quota_request(old["id"])["status"] == "expired"


# ---------------------------------------------------------------------------
# Enforcement in ai.py and gpt_backend
# ---------------------------------------------------------------------------

def _fake_complete(calls, tokens=600_000):
    def complete(model, messages, thinking=False, timeout=300):
        calls.append(model)
        return "from codex", {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": tokens}
    return complete


def test_members_use_the_subscription_when_the_owner_allows_it(accts, monkeypatch):
    with account_context.use(accts.m1):
        assert ai.gpt_backend() == "subscription"
        accounts.set_control_setting("members_use_subscription", "0")
        assert ai.gpt_backend() == "api"
        accounts.set_control_setting("members_use_subscription", "1")
        assert ai.gpt_backend() == "subscription"
        monkeypatch.setattr(codex_sub, "codex_bin", lambda: None)
        assert ai.gpt_backend() == "api"               # no Codex CLI
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: "/fake/codex")
    with account_context.use(accts.owner):             # the owner keeps their own setting
        database.set_app_setting("gpt_backend", "api")
        assert ai.gpt_backend() == "api"
        database.set_app_setting("gpt_backend", "subscription")
        assert ai.gpt_backend() == "subscription"
    # no account in multi-user mode: fails closed to the API
    assert ai.gpt_backend() == "api"


def test_member_call_is_recorded_then_blocked_without_api_fallback(accts, monkeypatch):
    calls = []
    monkeypatch.setattr(codex_sub, "complete", _fake_complete(calls))
    monkeypatch.setattr(ai, "_openai_client", _boom)   # a fallback to the paid API would fail loudly
    with account_context.use(accts.m1):
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "from codex"   # 12 % used
        with pytest.raises(limits.CodexQuotaExceeded):
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
    assert calls == ["gpt-6-luna"]
    assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) == pytest.approx(600_000)
    with account_context.use(accts.owner):             # the owner is never blocked ...
        database.set_app_setting("gpt_backend", "subscription")
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "from codex"
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "from codex"
    # ... but feeds the calibration counter and has its own usage row
    assert accounts.get_codex_tokens(accts.owner.id, limits.today_key()) == pytest.approx(1_200_000)


def test_codex_failure_still_falls_back_to_the_paid_api_with_the_usd_budget(accts, provider, monkeypatch):
    def fail(*a, **k):
        raise codex_sub.CodexError("boom")

    monkeypatch.setattr(codex_sub, "complete", fail)
    with account_context.use(accts.m1):
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
        assert len(provider) == 1
        _spend(0.60)                                    # USD budget used up
        with pytest.raises(limits.BudgetExceeded) as e:
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
        assert not isinstance(e.value, limits.CodexQuotaExceeded)
    assert len(provider) == 1


def test_switch_off_sends_members_to_the_paid_api(accts, provider, monkeypatch):
    monkeypatch.setattr(codex_sub, "complete", _boom)
    accounts.set_control_setting("members_use_subscription", "0")
    with account_context.use(accts.m1):
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


def test_non_gpt_models_never_use_codex(accts, provider, monkeypatch):
    monkeypatch.setattr(codex_sub, "complete", _boom)
    monkeypatch.setenv("MEMBER_AI_MODELS", "deepseek-v4-flash")
    with account_context.use(accts.m1):
        assert ai._call_api("deepseek-v4-flash", MSGS, 50, "test") == "ok"


def test_stream_is_recorded_blocked_and_gets_the_rate_limit_callback(accts, monkeypatch):
    seen = []

    def fake_stream(model, messages, thinking=False, timeout=300, usage_out=None, **kw):
        seen.append(kw)
        kw["on_rate_limits"](_snap(10))
        usage_out.update({"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 600_000})
        yield "a"
        yield "b"

    monkeypatch.setattr(codex_sub, "stream", fake_stream)
    monkeypatch.setattr(ai, "_openai_client", _boom)
    with account_context.use(accts.m1):
        assert "".join(ai._stream_api("gpt-6-luna", MSGS, 50, "test")) == "ab"
        assert callable(seen[0]["on_rate_limits"])
        with pytest.raises(limits.CodexQuotaExceeded):
            list(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
    assert len(seen) == 1
    assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) == pytest.approx(600_000)
    assert accounts.get_control_setting(codex_quota.KEY_SNAPSHOT)   # the callback calibrated


def test_aborted_codex_stream_still_counts(accts, monkeypatch):
    def fake_stream(*a, **k):
        yield "abcdef" * 100
        raise AssertionError("not reached: the consumer closes first")

    monkeypatch.setattr(codex_sub, "stream", fake_stream)
    with account_context.use(accts.m1):
        gen = ai._stream_api("gpt-6-luna", MSGS, 50, "test")
        next(gen)
        gen.close()
        assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) > 0


def _capture_api_log(monkeypatch):
    rows = []
    monkeypatch.setattr(database, "log_api_call", lambda **kw: rows.append(kw))
    return rows


def test_aborted_codex_stream_is_logged_as_a_codex_model_not_the_paid_api(accts, monkeypatch):
    rows = _capture_api_log(monkeypatch)

    def fake_stream(*a, **k):
        yield "abcdef" * 100
        raise AssertionError("not reached")

    monkeypatch.setattr(codex_sub, "stream", fake_stream)
    with account_context.use(accts.m1):
        gen = ai._stream_api("gpt-6-luna", MSGS, 50, "test")
        next(gen)
        gen.close()
    assert [r["model"] for r in rows] == ["codex:gpt-6-luna"]


def test_codex_stream_failing_before_the_first_delta_is_counted(accts, monkeypatch):
    rows = _capture_api_log(monkeypatch)

    def fake_stream(*a, **k):
        raise RuntimeError("cancelled before any text")
        yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr(codex_sub, "stream", fake_stream)
    with account_context.use(accts.m1):
        with pytest.raises(RuntimeError):
            list(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
        assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) > 0
    assert [r["model"] for r in rows] == ["codex:gpt-6-luna"]


def test_codex_error_before_the_first_delta_counts_the_input_then_falls_back(accts, monkeypatch):
    def fake_stream(*a, **k):
        raise codex_sub.CodexError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(codex_sub, "stream", fake_stream)
    monkeypatch.setattr(ai, "_openai_client", _boom)   # the paid fallback is reached (and stopped here)
    with account_context.use(accts.m1):
        with pytest.raises(Exception):
            list(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
        assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) > 0


def test_record_call_falls_back_to_the_estimate_when_usage_is_empty(accts):
    day = limits.today_key()
    with account_context.use(accts.m1):
        codex_quota.record_call({"input_tokens": 0, "output_tokens": None})
        assert accounts.get_codex_tokens(accts.m1.id, day) == 0
        codex_quota.record_call({}, estimate={"input_tokens": 300, "output_tokens": 100})
        assert accounts.get_codex_tokens(accts.m1.id, day) == pytest.approx(400)
        codex_quota.record_call(_usage(1000), estimate={"input_tokens": 300})   # real counts win
        assert accounts.get_codex_tokens(accts.m1.id, day) == pytest.approx(1400)


def test_codex_call_without_usage_counts_the_chars_estimate(accts, monkeypatch):
    def complete(model, messages, thinking=False, timeout=300):
        return "x" * 300, {}

    monkeypatch.setattr(codex_sub, "complete", complete)
    with account_context.use(accts.m1):
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "x" * 300
        assert accounts.get_codex_tokens(accts.m1.id, limits.today_key()) >= 100   # output 300 chars / 3


def test_http_429_with_code_codex_quota(accts, monkeypatch):
    monkeypatch.setattr(codex_sub, "complete", _fake_complete([], tokens=600_000))
    router = APIRouter()

    @router.get("/x")
    def x():
        return {"text": ai._call_api("gpt-6-luna", MSGS, 50, "test")}

    c = _client(accts.m1, router)
    assert c.get("/x").status_code == 200
    r = c.get("/x")
    assert r.status_code == 429
    assert r.json() == {"code": "codex_quota", "detail": "Today's AI share is used up."}


def test_limits_route_reports_the_codex_share(accts):
    _record(accts.m1, 125_000)                         # 2.5 %
    body = _client(accts.m1).get("/api/account/limits").json()
    assert body["codex"] == {"enabled": True, "share_pct": 2.5, "allowed_pct": 10, "request": None}
    owner = _client(accts.owner).get("/api/account/limits").json()
    assert owner["codex"] == {"enabled": False, "share_pct": None, "allowed_pct": None, "request": None}


# ---------------------------------------------------------------------------
# Rate-limit reads and the codex_sub protocol
# ---------------------------------------------------------------------------

def test_background_read_is_cached_for_120_seconds(accts, monkeypatch):
    spawned = []
    monkeypatch.setattr(account_context, "spawn", lambda fn, **kw: spawned.append(fn))
    monkeypatch.setattr(codex_quota, "_last_read", float("-inf"))
    assert _REAL_REFRESH() is True
    assert _REAL_REFRESH() is False
    assert len(spawned) == 1
    monkeypatch.setattr(codex_quota, "_last_read", float("-inf"))
    assert _REAL_REFRESH() is True
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: None)
    monkeypatch.setattr(codex_quota, "_last_read", float("-inf"))
    assert _REAL_REFRESH() is False                    # no Codex CLI: nothing to read


def test_read_and_note_calibrates_and_ignores_failures(accts, monkeypatch):
    monkeypatch.setattr(codex_sub, "read_rate_limits", lambda timeout=20: _snap(33))
    codex_quota._read_and_note()
    assert accounts.get_control_setting(codex_quota.KEY_SNAPSHOT)

    def fail(timeout=20):
        raise codex_sub.CodexError("down")

    monkeypatch.setattr(codex_sub, "read_rate_limits", fail)
    codex_quota._read_and_note()                       # no exception


def test_read_rate_limits_protocol(monkeypatch):
    proc = _FakeProc([
        _j(id=1, result={}),
        _j(method="mcpServer/startupStatus/updated", params={}),
        _j(id=2, result=_snap(46)),
    ])
    monkeypatch.setattr(codex_sub.subprocess, "Popen", lambda *a, **k: proc)
    out = codex_sub.read_rate_limits()
    assert out["rateLimits"]["primary"]["usedPercent"] == 46
    assert [m.get("method") for m in proc.stdin.messages()] == [
        "initialize", "initialized", "account/rateLimits/read"]
    assert proc.killed and proc.stdin.closed


def test_read_rate_limits_errors_raise_codex_error(monkeypatch):
    monkeypatch.setattr(codex_sub.subprocess, "Popen",
                        lambda *a, **k: _FakeProc([_j(id=1, error={"code": -1, "message": "nope"})]))
    with pytest.raises(codex_sub.CodexError):
        codex_sub.read_rate_limits()
    monkeypatch.setattr(codex_sub.subprocess, "Popen",
                        lambda *a, **k: _FakeProc([_j(id=1, result={}), _j(id=2, result={})]))
    with pytest.raises(codex_sub.CodexError):
        codex_sub.read_rate_limits()
    monkeypatch.setattr(codex_sub.subprocess, "Popen", lambda *a, **k: _FakeProc([_j(id=1, result={})]))
    with pytest.raises(codex_sub.CodexError):         # EOF before the answer
        codex_sub.read_rate_limits()
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: None)
    with pytest.raises(codex_sub.CodexError):
        codex_sub.read_rate_limits()


def test_stream_passes_rate_limit_notifications_to_the_callback(monkeypatch):
    got = []
    updated = _j(method="account/rateLimits/updated", params=_snap(21))
    monkeypatch.setattr(codex_sub.subprocess, "Popen",
                        lambda *a, **k: _FakeProc(_script(extra=[updated])))
    assert list(codex_sub.stream("gpt-6-luna", MSGS, on_rate_limits=got.append)) == ["Hal", "lo"]
    assert got == [_snap(21)]


def test_a_failing_rate_limit_callback_does_not_break_the_stream(monkeypatch):
    def bad(params):
        raise RuntimeError("callback bug")

    updated = _j(method="account/rateLimits/updated", params=_snap(21))
    monkeypatch.setattr(codex_sub.subprocess, "Popen",
                        lambda *a, **k: _FakeProc(_script(extra=[updated])))
    assert list(codex_sub.stream("gpt-6-luna", MSGS, on_rate_limits=bad)) == ["Hal", "lo"]


# ---------------------------------------------------------------------------
# Notification to the Matrix bridge
# ---------------------------------------------------------------------------

def test_send_notification_stores_the_event_id(accts, monkeypatch):
    req, _ = codex_quota.create_request(accts.m1.id)
    sent = []

    def send(r, account):
        sent.append((r["id"], account["username"]))
        return "$event1"

    monkeypatch.setitem(sys.modules, "matrix_bridge", SimpleNamespace(send_quota_request=send))
    codex_quota.send_notification(req, {"username": "m1"})
    assert sent == [(req["id"], "m1")]
    assert accounts.get_quota_request(req["id"])["matrix_event_id"] == "$event1"


def test_send_notification_failures_are_logged_not_raised(accts, monkeypatch, caplog):
    req, _ = codex_quota.create_request(accts.m1.id)

    def send(r, account):
        raise RuntimeError("synapse down")

    monkeypatch.setitem(sys.modules, "matrix_bridge", SimpleNamespace(send_quota_request=send))
    codex_quota.send_notification(req, {})
    assert "could not announce quota request" in caplog.text
    monkeypatch.setitem(sys.modules, "matrix_bridge", None)   # import fails
    codex_quota.send_notification(req, {})
    assert accounts.get_quota_request(req["id"])["matrix_event_id"] is None


# ---------------------------------------------------------------------------
# Routes (full app, real sessions)
# ---------------------------------------------------------------------------

@pytest.fixture
def notified(monkeypatch):
    calls = []
    monkeypatch.setattr(codex_quota, "notify_owner", lambda req, account: calls.append((req, account)))
    return calls


def _ctx(username):
    return web_auth.to_context_account(accounts.get_account_by_key(username))


def test_member_requests_more_and_the_admin_approves(world, alice, ben, notified):
    _record(_ctx("ben"), 500_000)
    r = ben.get("/api/account/limits")
    assert r.json()["codex"] == {"enabled": True, "share_pct": 10.0, "allowed_pct": 10, "request": None}

    r = ben.post("/api/account/quota-request", headers=ORIGIN)
    assert r.status_code == 200, r.text
    req = r.json()["request"]
    assert req["status"] == "pending" and req["username"] == "ben"
    assert req["share_at_request"] == pytest.approx(10.0)
    again = ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]
    assert again["id"] == req["id"]
    assert len(notified) == 1 and notified[0][1]["username"] == "ben"   # only the first click announces
    assert ben.get("/api/account/limits").json()["codex"]["request"] == {
        "id": req["id"], "status": "pending"}

    quota = alice.get("/api/admin/quota").json()
    assert quota["members_use_subscription"] is True
    assert quota["daily_pct"] == 10 and quota["grant_pct"] == 10
    assert [m["username"] for m in quota["members"]] == ["ben"]
    assert quota["members"][0]["share_pct"] == 10.0 and quota["members"][0]["allowed_pct"] == 10
    assert [q["id"] for q in quota["requests"]] == [req["id"]]

    r = alice.post(f"/api/admin/quota-requests/{req['id']}/approve", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["request"]["status"] == "approved"
    assert alice.post(f"/api/admin/quota-requests/{req['id']}/approve", headers=ORIGIN).status_code == 200
    codex = ben.get("/api/account/limits").json()["codex"]
    assert codex["allowed_pct"] == 20 and codex["request"]["status"] == "approved"
    assert alice.get("/api/admin/quota").json()["requests"] == []
    audit = [e["action"] for e in alice.get("/api/admin/audit").json()["audit"]]
    assert audit.count("quota_approved") == 1 and "quota_requested" in audit


def test_deny_and_unknown_request(world, alice, ben, notified):
    req = ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]
    r = alice.post(f"/api/admin/quota-requests/{req['id']}/deny", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["request"]["status"] == "denied"
    assert ben.get("/api/account/limits").json()["codex"]["allowed_pct"] == 10
    r = alice.post("/api/admin/quota-requests/unknown/approve", headers=ORIGIN)
    assert r.status_code == 404


def test_member_cannot_decide_or_read_the_quota_overview(world, alice, ben, notified):
    req = ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]
    for method, path, kw in (
        ("GET", "/api/admin/quota", {}),
        ("POST", f"/api/admin/quota-requests/{req['id']}/approve", {}),
        ("POST", f"/api/admin/quota-requests/{req['id']}/deny", {}),
        ("PUT", "/api/admin/settings/members-use-subscription", {"json": {"enabled": False}}),
    ):
        r = ben.request(method, path, headers=ORIGIN, **kw)
        assert r.status_code == 403, f"{method} {path} -> {r.status_code}"
    assert alice.get("/api/admin/quota").json()["requests"][0]["status"] == "pending"


def test_owner_has_no_share_to_ask_for(world, alice, notified):
    assert alice.post("/api/account/quota-request", headers=ORIGIN).status_code == 400
    assert notified == []
    assert alice.get("/api/account/limits").json()["codex"]["enabled"] is False


def test_owner_switch_is_owner_only_and_turns_the_share_off(world, alice, ben, notified):
    ben_id = accounts.get_account_by_key("ben")["id"]
    assert alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True},
                      headers=ORIGIN).status_code == 200
    admin_ben = logged_in("ben", PW2)                  # a fresh session sees the admin flag
    r = admin_ben.put("/api/admin/settings/members-use-subscription",
                      json={"enabled": False}, headers=ORIGIN)
    assert r.status_code == 403 and r.json()["detail"] == "Owner access required."
    assert admin_ben.get("/api/admin/quota").status_code == 200   # but may read the overview

    r = alice.put("/api/admin/settings/members-use-subscription",
                  json={"enabled": False}, headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"members_use_subscription": False}
    assert alice.get("/api/admin/quota").json()["members_use_subscription"] is False
    assert ben.get("/api/account/limits").json()["codex"]["enabled"] is False
    with account_context.use(_ctx("ben")):
        assert ai.gpt_backend() == "api"
    r = alice.put("/api/admin/settings/members-use-subscription",
                  json={"enabled": True}, headers=ORIGIN)
    assert r.json() == {"members_use_subscription": True}
    with account_context.use(_ctx("ben")):
        assert ai.gpt_backend() == "subscription"
    actions = [e["action"] for e in alice.get("/api/admin/audit").json()["audit"]]
    assert actions.count("members_use_subscription_changed") == 2
