"""T66 review round 2: owner-only decisions, request limits, owner switch off,
the real allowed percent in the Matrix text. Synthetic data only."""
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import codex_quota
from database import accounts

# Fixtures of the other T66 tests (autouse `ctl` is repeated here).
from test_auth_routes import ORIGIN, PW2, alice, ben, logged_in, world  # noqa: F401
from test_codex_quota import ctl, notified, _ctx, _record  # noqa: F401
from test_cost_limits import accts  # noqa: F401


def test_non_owner_admin_cannot_approve_or_deny_but_owner_can(world, alice, ben, notified):
    ben_id = accounts.get_account_by_key("ben")["id"]
    assert alice.post(f"/api/admin/accounts/{ben_id}/admin", json={"is_admin": True},
                      headers=ORIGIN).status_code == 200
    admin_ben = logged_in("ben", PW2)
    req = admin_ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]
    for action in ("approve", "deny"):
        r = admin_ben.post(f"/api/admin/quota-requests/{req['id']}/{action}", headers=ORIGIN)
        assert r.status_code == 403, action
    assert admin_ben.get("/api/admin/quota").status_code == 200       # the overview stays ADMIN
    assert accounts.get_quota_request(req["id"])["status"] == "pending"
    r = alice.post(f"/api/admin/quota-requests/{req['id']}/approve", headers=ORIGIN)
    assert r.status_code == 200 and r.json()["request"]["status"] == "approved"


def test_route_policy_marks_decisions_as_owner_only():
    import route_policy
    for action in ("approve", "deny"):
        assert route_policy.POLICY[f"/api/admin/quota-requests/{{request_id}}/{action}"] == route_policy.OWNER
    assert route_policy.POLICY["/api/admin/quota"] == route_policy.ADMIN


def test_quota_request_is_refused_when_members_do_not_use_the_subscription(world, ben, notified):
    accounts.set_control_setting("members_use_subscription", "0")
    r = ben.post("/api/account/quota-request", headers=ORIGIN)
    assert r.status_code == 400 and r.json()["code"] == "codex_quota_off"
    assert notified == []


def test_at_most_three_requests_per_account_and_day(world, alice, ben, notified):
    ids = []
    for _ in range(3):
        req = ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]
        ids.append(req["id"])
        # a second click while pending returns the same request and is not counted again
        assert ben.post("/api/account/quota-request", headers=ORIGIN).json()["request"]["id"] == req["id"]
        assert alice.post(f"/api/admin/quota-requests/{req['id']}/deny", headers=ORIGIN).status_code == 200
    assert len(set(ids)) == 3
    r = ben.post("/api/account/quota-request", headers=ORIGIN)
    assert r.status_code == 409
    assert r.json() == {"code": "quota_request_limit", "detail": "Too many requests today."}


def test_dict_stream_error_event_carries_the_code(accts, monkeypatch):
    import json
    from routes import dictionary as dict_routes
    from test_cost_limits import _client
    monkeypatch.setattr(dict_routes, "ai_disabled", lambda: False)
    _record(accts.m1, 600_000)                         # 12 % of 10 %: used up
    client = _client(accts.m1, dict_routes.router)
    for path, body in (("/api/dict/lookup-stream", {"query": "你好", "lang": "zh"}),
                       ("/api/dict/chat-stream", {"messages": [{"role": "user", "content": "你好"}], "lang": "zh"})):
        r = client.post(path, json=body)
        assert r.status_code == 200, (path, r.text)
        events = [json.loads(line[len("data: "):]) for line in r.text.splitlines()
                  if line.startswith("data: ")]
        assert events and events[-1]["type"] == "error", (path, events)
        assert events[-1]["code"] == "codex_quota"
        assert events[-1]["detail"] == "Today's AI share is used up."


def test_notification_carries_the_real_allowed_percent_after_a_grant(accts, monkeypatch):
    first, _ = codex_quota.create_request(accts.m1.id)
    codex_quota.decide_request(first["id"], "approved", "owner")      # +10 -> 20 allowed
    second, _ = codex_quota.create_request(accts.m1.id)
    import matrix_bridge as real_bridge  # vor dem Ersetzen durch die Attrappe holen
    seen = []
    monkeypatch.setitem(sys.modules, "matrix_bridge", SimpleNamespace(
        send_quota_request=lambda r, a: seen.append(r) or "$e"))
    codex_quota.send_notification(second, {"username": "m1"})
    assert seen[0]["allowed_pct"] == 20
    assert "share_pct" in seen[0]
    text = real_bridge.request_text(seen[0], {"display_name": "M1", "username": "m1"})
    assert "erlaubt 20 %" in text
