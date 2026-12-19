"""Review findings S1/S2 of the multi-user release (#1748): translation fallback
runs with the caller's account, limits fail closed without an account, aborted
streams still cost budget, per-account AI concurrency, request input caps.
Synthetic data only; the provider is a fake client below ai._call_api.
"""
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import account_context
import ai
import database
import limits
import translator
from routes import dictionary as dict_routes

# Reuse the fixtures and helpers of the main cost-limit tests.
from test_cost_limits import (  # noqa: F401
    MSGS, _clean, _client, _spend, accts, provider,
)


def _log_rows() -> list[dict]:
    conn = database.get_db()
    rows = [dict(r) for r in conn.execute(
        "SELECT model, input_tokens, output_tokens, purpose FROM api_call_log").fetchall()]
    conn.close()
    return rows


def _wait_for(cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


# ---------------------------------------------------------------------------
# S1: translation fallback + fail-closed without an account
# ---------------------------------------------------------------------------

def _paid_fallback(text):
    return ai._call_api("deepseek-v4-pro", MSGS, 50, "translate_fallback")


def test_translation_fallback_runs_with_the_members_account(accts, provider):
    t = SimpleNamespace(translate=_paid_fallback)
    with account_context.use(accts.m1):
        assert translator._translate_with_timeout(t, "x") == "ok"
        assert limits.ai_spent_usd() > 0          # cost landed in the member's own DB
    assert provider[0]["model"] == "gpt-6-luna"   # member model limit applied
    with account_context.use(accts.owner):
        assert limits.ai_spent_usd() == 0


def test_translation_fallback_enforces_the_budget(accts, provider):
    t = SimpleNamespace(translate=_paid_fallback)
    with account_context.use(accts.m1):
        _spend(0.60)
        with pytest.raises(limits.BudgetExceeded):
            translator._translate_with_timeout(t, "x")
    assert provider == []


def test_translation_without_account_in_multi_user_mode_fails(accts, provider):
    t = SimpleNamespace(translate=_paid_fallback)
    with pytest.raises(account_context.NoAccountError):
        translator._translate_with_timeout(t, "x")
    assert provider == []


def test_no_account_in_multi_user_mode_fails_closed(accts, provider):
    assert account_context.current() is None
    assert limits.is_limited() is True
    assert limits.effective_model("gpt-6-astra") == "gpt-6-luna"
    with pytest.raises(account_context.NoAccountError):
        limits.check_ai_budget()
    with pytest.raises(account_context.NoAccountError):
        ai._call_api("gpt-6-luna", MSGS, 50, "test")
    assert provider == []


def test_no_account_in_single_user_mode_stays_unlimited(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    assert limits.is_limited() is False
    assert limits.effective_model("gpt-6-astra") == "gpt-6-astra"
    limits.check_ai_budget()  # no exception


# ---------------------------------------------------------------------------
# S2a: an aborted stream is still accounted
# ---------------------------------------------------------------------------

def _delta(text=None, usage=None):
    choices = [] if text is None else [
        SimpleNamespace(finish_reason=None, delta=SimpleNamespace(content=text))]
    return SimpleNamespace(usage=usage, choices=choices)


@pytest.fixture
def stream_provider(monkeypatch):
    state = SimpleNamespace(fail_after=None, chunks=["a", "b", "c"])

    def create(**kw):
        def gen():
            for i, t in enumerate(state.chunks):
                if state.fail_after is not None and i >= state.fail_after:
                    raise RuntimeError("provider died")
                yield _delta(t)
            yield _delta(None, SimpleNamespace(prompt_tokens=10, completion_tokens=5))
        return gen()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(ai, "_openai_client", lambda model: client)
    monkeypatch.setattr(ai, "gpt_backend", lambda: "api")
    return state


def test_complete_stream_logs_exactly_once(accts, stream_provider):
    with account_context.use(accts.m1):
        assert "".join(ai._stream_api("gpt-6-luna", MSGS, 50, "test")) == "abc"
        rows = _log_rows()
    assert len(rows) == 1
    assert (rows[0]["input_tokens"], rows[0]["output_tokens"]) == (10, 5)


def test_aborted_stream_logs_an_estimate(accts, stream_provider):
    with account_context.use(accts.m1):
        gen = ai._stream_api("gpt-6-luna", MSGS, 50, "test")
        assert next(gen) == "a"
        gen.close()
        rows = _log_rows()
        assert limits.ai_spent_usd() > 0
    assert len(rows) == 1
    assert rows[0]["purpose"] == "test" and rows[0]["model"] == "gpt-6-luna"
    assert rows[0]["input_tokens"] > 0 and rows[0]["output_tokens"] > 0


def test_stream_provider_error_is_logged_and_still_raised(accts, stream_provider):
    stream_provider.fail_after = 1
    with account_context.use(accts.m1):
        with pytest.raises(RuntimeError):
            list(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
        assert len(_log_rows()) == 1


# ---------------------------------------------------------------------------
# S2c: per-account concurrency
# ---------------------------------------------------------------------------

@pytest.fixture
def gated(monkeypatch):
    """Fake provider; calls from threads named 'hold-*' wait for `gate`."""
    gate = threading.Event()
    entered = []

    def create(**kw):
        if threading.current_thread().name.startswith("hold-"):
            entered.append(1)
            assert gate.wait(10)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", reasoning_content=None),
                                     finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(ai, "_openai_client", lambda model: client)
    monkeypatch.setattr(limits, "AI_SLOT_WAIT_SECONDS", 0.2)
    monkeypatch.setenv("AI_MAX_CONCURRENT", "2")   # explicit: the default is 4
    return SimpleNamespace(gate=gate, entered=entered)


def test_third_concurrent_call_of_a_member_gets_ai_busy(accts, gated):
    results = []

    def work():
        try:
            results.append(ai._call_api("gpt-6-luna", MSGS, 50, "test"))
        except Exception as e:  # noqa: BLE001 — the test inspects it
            results.append(e)

    with account_context.use(accts.m1):
        threads = [account_context.spawn(work, name=f"hold-{i}") for i in range(2)]
        _wait_for(lambda: len(gated.entered) == 2)
        with pytest.raises(limits.AIBusy) as ei:
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
        assert ei.value.code == "ai_busy"
        assert str(ei.value) == "Too many AI requests at once. Try again in a moment."
        assert isinstance(ei.value, limits.BudgetExceeded)
    with account_context.use(accts.m2):          # other accounts are unaffected
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    with account_context.use(accts.owner):       # the owner is not limited
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    gated.gate.set()
    for t in threads:
        t.join(10)
    assert results == ["ok", "ok"]
    with account_context.use(accts.m1):          # slots were released
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"


def test_open_stream_holds_its_slot_until_closed(accts, stream_provider, monkeypatch):
    monkeypatch.setenv("AI_MAX_CONCURRENT", "1")
    monkeypatch.setattr(limits, "AI_SLOT_WAIT_SECONDS", 0.1)
    with account_context.use(accts.m1):
        first = ai._stream_api("gpt-6-luna", MSGS, 50, "test")
        next(first)
        with pytest.raises(limits.AIBusy):
            next(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
        first.close()
        assert "".join(ai._stream_api("gpt-6-luna", MSGS, 50, "test")) == "abc"


def test_owner_and_single_user_have_no_slot_limit(accts, monkeypatch):
    monkeypatch.setenv("AI_MAX_CONCURRENT", "1")
    monkeypatch.setattr(limits, "AI_SLOT_WAIT_SECONDS", 0.05)
    with account_context.use(accts.owner):
        with limits.ai_slot(), limits.ai_slot(), limits.ai_slot():
            pass
    monkeypatch.delenv("MULTI_USER", raising=False)
    with limits.ai_slot(), limits.ai_slot():
        pass


def test_ai_busy_maps_to_http_429(accts, monkeypatch):
    monkeypatch.setattr(dict_routes, "ai_disabled", lambda: False)

    def busy(*a, **k):
        raise limits.AIBusy()

    monkeypatch.setattr(ai, "dictionary_lookup", busy)
    r = _client(accts.m1, dict_routes.router).post(
        "/api/dict/lookup", json={"query": "你好", "lang": "zh"})
    assert r.status_code == 429
    assert r.json() == {"code": "ai_busy",
                        "detail": "Too many AI requests at once. Try again in a moment."}


# ---------------------------------------------------------------------------
# S2b: input caps of the dictionary requests
# ---------------------------------------------------------------------------

def test_dictionary_inputs_are_capped(accts):
    client = _client(accts.m1, dict_routes.router)
    too_long = {"query": "x" * (dict_routes.MAX_QUERY_CHARS + 1), "lang": "zh"}
    assert client.post("/api/dict/lookup", json=too_long).status_code == 422
    assert client.post("/api/dict/lookup-stream", json=too_long).status_code == 422
    big = {"role": "user", "content": "x" * (dict_routes.MAX_CHAT_MESSAGE_CHARS + 1)}
    assert client.post("/api/dict/chat", json={"messages": [big]}).status_code == 422
    many = [{"role": "user", "content": "hi"}] * (dict_routes.MAX_CHAT_MESSAGES + 1)
    assert client.post("/api/dict/chat-stream", json={"messages": many}).status_code == 422


def test_default_concurrency_leaves_room_for_the_apps_own_parallel_calls(monkeypatch):
    """Story chunks run 3 at once and tense batches 4 (ai._TENSE_MAX_WORKERS):
    the default must not make a member's own story fail with ai_busy."""
    monkeypatch.delenv("AI_MAX_CONCURRENT", raising=False)
    assert limits.ai_max_concurrent() >= ai._TENSE_MAX_WORKERS
    assert limits.AI_SLOT_WAIT_SECONDS >= 120
