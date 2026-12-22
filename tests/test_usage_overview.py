"""Admin usage overview and per-account limits (#1859). Synthetic data only."""
import os

import time

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi import FastAPI

import account_context
import codex_quota
import database
import database.core as db_core
import limits
import usage_limits
import usage_overview
import web_auth
from database import accounts

# Fixtures of the auth, codex-quota and cost-limit tests (ctl is autouse).
from test_auth_routes import ORIGIN, PW2, alice, ben, logged_in, world  # noqa: F401
from test_codex_quota import ctl  # noqa: F401
from test_cost_limits import _clean, _spend, accts  # noqa: F401
from test_route_authorization import cookie_client


@pytest.fixture(autouse=True)
def _no_limit_env(monkeypatch):
    for name in ("AI_DAILY_BUDGET_USD", "TTS_DAILY_NEW_CHARS", "MEMBER_CODEX_DAILY_PCT"):
        monkeypatch.delenv(name, raising=False)


def _account(username):
    return accounts.get_account_by_key(username)


def _ctx(username):
    return web_auth.to_context_account(_account(username))


def _log(model, inp=0, out=0, purpose="story", prompt=None):
    database.log_api_call(model=model, input_tokens=inp, output_tokens=out,
                          purpose=purpose, prompt=prompt, response=prompt)


def _age_last_row(hours):
    conn = db_core.get_db()
    conn.execute("UPDATE api_call_log SET called_at = datetime('now', ?) "
                 "WHERE id = (SELECT MAX(id) FROM api_call_log)", (f"-{hours} hours",))
    conn.commit()
    conn.close()


def _snapshot(used, resets, mins=300):
    return {"rateLimits": {"primary": {"usedPercent": used, "resetsAt": resets,
                                       "windowDurationMins": mins}}}


# --- limits -------------------------------------------------------------------

def test_precedence_account_then_default_then_env(accts, monkeypatch):
    monkeypatch.setenv("AI_DAILY_BUDGET_USD", "0.3")
    assert limits.ai_budget_usd("m1") == 0.3
    usage_limits.set_default({"api_usd": 2, "tts_chars": 100})
    assert limits.ai_budget_usd("m1") == 2.0
    assert limits.tts_limit_chars("m1") == 100
    usage_limits.set_account("m1", {"api_usd": 5})
    assert limits.ai_budget_usd("m1") == 5.0
    assert limits.ai_budget_usd("m2") == 2.0
    assert limits.tts_limit_chars("m1") == 100            # unset field: default
    with account_context.use(accts.m1):
        assert limits.ai_budget_usd() == 5.0              # None = current account
    assert limits.ai_budget_usd() == 2.0                  # no account: default only
    assert codex_quota.daily_pct("m1") == 10
    usage_limits.set_account("m1", {})                    # replaces all
    assert usage_limits.get_account("m1") == {"codex_pct": None, "api_usd": None,
                                              "tts_chars": None}


def test_corrupt_settings_count_as_unset(accts):
    empty = {"codex_pct": None, "api_usd": None, "tts_chars": None}
    accounts.set_control_setting(usage_limits.KEY_DEFAULT, "{nope")
    assert usage_limits.get_default() == empty
    accounts.set_control_setting(usage_limits.KEY_DEFAULT,
                                 '{"codex_pct": true, "api_usd": -1, "tts_chars": "9"}')
    assert usage_limits.get_default() == empty
    assert limits.ai_budget_usd("m1") == limits.DEFAULT_AI_DAILY_BUDGET_USD


@pytest.mark.parametrize("values", [
    {"codex_pct": 501}, {"api_usd": -1}, {"api_usd": float("nan")}, {"tts_chars": 1.5},
    {"codex_pct": True}, {"codex_pct": "5"}, {"other": 1},
])
def test_invalid_limits_are_refused(accts, values):
    with pytest.raises(ValueError):
        usage_limits.set_default(values)


def test_single_user_mode_resolves_without_the_control_database(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    assert usage_limits.resolve("api_usd", "x", 0.7) == 0.7
    assert not (tmp_path / "ctl-accounts.db").exists()


def test_enforcement_uses_the_account_override(accts):
    usage_limits.set_account("m1", {"codex_pct": 1, "api_usd": 0.1, "tts_chars": 5})
    for account in (accts.m1, accts.m2):
        with account_context.use(account):
            codex_quota.record_call({"output_tokens": 50_000})     # 1 %
            _spend(0.15)
    with account_context.use(accts.m1):
        with pytest.raises(limits.CodexQuotaExceeded):
            codex_quota.check_quota()
        with pytest.raises(limits.BudgetExceeded):
            limits.check_ai_budget()
        with pytest.raises(limits.TTSLimitExceeded):
            limits.check_tts_chars(6)
    with account_context.use(accts.m2):
        codex_quota.check_quota()
        limits.check_ai_budget()
        limits.check_tts_chars(6)


# --- request actions ------------------------------------------------------------

def test_request_action_groups_calls_and_nested_context_wins(accts):
    with account_context.use(accts.owner):
        with database.request_action():
            _log("gpt-6-luna", 10, 1, purpose="dict")
            _log("gpt-6-luna", 10, 1, purpose="dict")
            with database.action_context("Nested"):
                _log("gpt-6-luna", 10, 1, purpose="story")
        rows = database.get_api_usage_rows("2000-01-01 00:00:00")
        actions = database.get_api_costs()["actions"]
    nested, second, first = rows
    assert first["action_id"] == second["action_id"] != nested["action_id"]
    assert first["action_label"] is None and nested["action_label"] == "Nested"
    assert "prompt" not in first and "response" not in first
    assert sorted((a["label"], a["call_count"]) for a in actions) == [("Nested", 1), ("dict", 2)]


def test_middleware_opens_one_action_per_request(world, alice, ben):
    app = FastAPI()
    app.add_middleware(web_auth.WebAuthMiddleware)

    @app.get("/api/t")
    def two_calls():
        _log("gpt-6-luna", 1, 1)
        _log("gpt-6-luna", 1, 1)
        return {}

    client = cookie_client(ben, app)
    assert client.get("/api/t").status_code == 200
    assert client.get("/api/t").status_code == 200
    with account_context.use(_ctx("ben")):
        ids = [r["action_id"] for r in database.get_api_usage_rows("2000-01-01 00:00:00")]
    assert None not in ids and len(ids) == 4 and len(set(ids)) == 2


# --- rate limit state -----------------------------------------------------------

def test_rate_limit_state_sparse_updates_and_expiry():
    t = int(time.time())
    assert codex_quota.rate_limit_state() is None
    codex_quota.note_rate_limits({"rateLimits": {
        "primary": {"usedPercent": 10, "resetsAt": t + 5000, "windowDurationMins": 300},
        "secondary": {"usedPercent": 40, "resetsAt": t + 90000, "windowDurationMins": 10080}}})
    codex_quota.note_rate_limits({"rateLimits": {"primary": {"usedPercent": 20}}})
    state = codex_quota.rate_limit_state(now=t + 4000)
    assert state["primary"] == {"used": 20, "resets_at": t + 5000, "window_mins": 300,
                                "expired": False}
    assert state["secondary"]["used"] == 40
    state = codex_quota.rate_limit_state(now=t + 6000)
    assert state["primary"] == {"used": 0.0, "resets_at": None, "window_mins": 300,
                                "expired": True}
    assert state["secondary"]["expired"] is False


def test_sparse_update_after_reset_is_not_shown_as_expired():
    past = int(time.time()) - 10
    codex_quota.note_rate_limits({"rateLimits": {
        "primary": {"usedPercent": 90, "resetsAt": past, "windowDurationMins": 300}}})
    codex_quota.note_rate_limits({"rateLimits": {"primary": {"usedPercent": 3}}})
    assert codex_quota.rate_limit_state()["primary"] == {
        "used": 3, "resets_at": None, "window_mins": 300, "expired": False}


# --- routes and overview -------------------------------------------------------------

def test_route_guards_and_validation(world, alice, ben):
    ben_id = _account("ben")["id"]
    body = {"codex_pct": 5}
    for method, path in (("GET", "/api/admin/usage"),
                         ("PUT", "/api/admin/usage-limits/default"),
                         ("PUT", f"/api/admin/usage-limits/{ben_id}")):
        assert ben.request(method, path, json=body, headers=ORIGIN).status_code == 403

    for bad in ({"codex_pct": 501}, {"api_usd": -1}, {"tts_chars": 1.5},
                {"codex_pct": True}, {"codex_pct": "5"}):
        r = alice.put("/api/admin/usage-limits/default", json=bad, headers=ORIGIN)
        assert r.status_code == 400, (bad, r.text)
    r = alice.put("/api/admin/usage-limits/unknown", json=body, headers=ORIGIN)
    assert r.status_code == 404
    r = alice.put(f"/api/admin/usage-limits/{world['id']}", json=body, headers=ORIGIN)
    assert r.status_code == 400 and r.json()["detail"] == "The owner has no limits."
    assert alice.get("/api/admin/usage?range=year").status_code == 400
    assert alice.get("/api/admin/usage?account=unknown").status_code == 404

    r = alice.put(f"/api/admin/usage-limits/{ben_id}", json=body, headers=ORIGIN)
    assert r.json() == {"limits": {"codex_pct": 5.0, "api_usd": None, "tts_chars": None}}
    assert "usage_limits_changed" in [e["action"] for e in accounts.list_audit()]

    assert alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True},
                      headers=ORIGIN).status_code == 200
    admin_ben = logged_in("ben", PW2)
    assert admin_ben.get("/api/admin/usage").status_code == 200
    for path in ("default", ben_id):
        r = admin_ben.put(f"/api/admin/usage-limits/{path}", json=body, headers=ORIGIN)
        assert r.status_code == 403


def test_overview_content_privacy_filter_and_window(world, alice, ben):
    import time
    now = int(time.time())
    codex_quota.note_rate_limits(_snapshot(10, now + 3600))    # window began 4 h ago
    with account_context.use(_ctx("alice")):
        with database.action_context("Generate Story: Secret"):
            _log("codex:gpt-6-luna", 1000, 49_000, purpose="regen:秘密", prompt="PROMPTTEXT")
    with account_context.use(_ctx("ben")):
        _log("gpt-6-luna", 1_000_000, 0, purpose="dict")
        _log("some-new-model-9", 5, 5, purpose="dict")
        _log("codex:gpt-6-luna", 0, 100_000, purpose="story")
        _age_last_row(10)                                       # outside the window

    r = alice.get("/api/admin/usage?range=7d")
    assert r.status_code == 200, r.text
    for private in ("秘密", "Secret", "PROMPTTEXT"):
        assert private not in r.text
    body = r.json()
    assert [a["username"] for a in body["accounts"]] == ["alice", "ben"]
    owner, member = body["accounts"]
    assert owner["limits"] is None and owner["today"]["api_budget_usd"] is None
    assert member["today"]["api_budget_usd"] == 0.5
    assert member["today"]["codex_allowed_pct"] == 10
    assert member["backend"] == "subscription" and owner["backend"] == "api"
    assert owner["window_pct"] == 1.0 and member["window_pct"] == 0
    assert member["totals"]["codex_pct"] == 2.0
    assert member["totals"]["cost_usd"] == pytest.approx(0.1)
    assert member["totals"]["unpriced_calls"] == 1
    plan = body["plan"]
    assert plan["known"] and plan["used_pct"] == 10
    assert plan["app_pct"] == 1.0 and plan["outside_pct"] == 9.0
    assert body["totals"]["calls"] == 4 and body["actions_total"] == 4
    assert "Generate Story" in [a["label"] for a in body["by_action"]]
    assert {(m["backend"], m["model"]) for m in body["by_model"]} == {
        ("subscription", "gpt-6-luna"), ("api", "gpt-6-luna"), ("api", "some-new-model-9")}

    window = alice.get("/api/admin/usage?range=window").json()
    assert window["totals"]["calls"] == 3

    only = alice.get(f"/api/admin/usage?range=7d&account={_account('ben')['id']}").json()
    assert only["totals"]["calls"] == 3 and only["actions_total"] == 3
    assert len(only["accounts"]) == 2
    assert {a["account_id"] for a in only["actions"]} == {_account("ben")["id"]}


def test_missing_database_is_zero_and_not_created(world, alice, ben):
    path = _account("ben")["db_path"]
    os.remove(path)
    with account_context.use(_ctx("alice")):
        body = usage_overview.build("today")
    member = body["accounts"][1]
    assert member["totals"]["calls"] == 0 and member["error"] is False
    assert member["backend"] is None
    assert not os.path.exists(path)
