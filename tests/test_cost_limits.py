"""Cost limits per account (#1748, T43): daily AI budget and daily new-TTS
characters. Synthetic data only; provider and speech engine are stubbed one
level BELOW the checks, so the checks themselves run for real.
"""
import asyncio
import json
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

import account_context
import ai
import database
import database.core
import limits
import tts
from account_context import Account
from routes import dictionary as dict_routes
from routes import story as story_routes

# The real implementation, captured before conftest's autouse stub replaces it.
_REAL_ENSURE_CACHED = tts._ensure_cached

MESSAGE = "Today's AI limit for your account is used up. It resets tomorrow."
MSGS = [{"role": "user", "content": "hi"}]


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _account(tmp_path, name, owner=False):
    return Account(id=name, db_path=str(tmp_path / name / "learning.db"),
                   files_root=str(tmp_path / name / "files"), is_owner=owner)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.delenv("AI_DAILY_BUDGET_USD", raising=False)
    monkeypatch.delenv("TTS_DAILY_NEW_CHARS", raising=False)
    monkeypatch.delenv("MEMBER_AI_MODELS", raising=False)
    monkeypatch.delenv("AI_MAX_CONCURRENT", raising=False)
    limits._slots.clear()
    database.core._day_cutoff_by_account.clear()
    yield
    database.core._day_cutoff_by_account.clear()


@pytest.fixture
def accts(tmp_path, monkeypatch):
    """owner + two ordinary members, each with an initialised own database;
    multi-user mode ON."""
    monkeypatch.setenv("MULTI_USER", "1")
    owner = _account(tmp_path, "owner", owner=True)
    m1 = _account(tmp_path, "m1")
    m2 = _account(tmp_path, "m2")
    for acct in (owner, m1, m2):
        with account_context.use(acct):
            database.core.init_db()
    return SimpleNamespace(owner=owner, m1=m1, m2=m2)


@pytest.fixture
def provider(monkeypatch):
    """Fake OpenAI-compatible client below ai._call_api's budget check; returns
    the list of calls that actually reached the 'provider'."""
    calls = []

    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", reasoning_content=None),
                                     finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(ai, "_openai_client", lambda model: client)
    return calls


def _spend(usd):
    """Log a call that costs `usd` (claude-sonnet-4-6 output: 15 USD / 1M tokens)."""
    database.log_api_call(model="claude-sonnet-4-6", input_tokens=0,
                          output_tokens=int(usd / 15 * 1_000_000), purpose="test")


class _AsAccount:
    """ASGI middleware: run every request inside the given account."""

    def __init__(self, app, account):
        self.app, self.account = app, account

    async def __call__(self, scope, receive, send):
        with account_context.use(self.account):
            await self.app(scope, receive, send)


def _client(account, *routers):
    app = FastAPI()
    for r in routers:
        app.include_router(r)
    limits.install(app)
    return TestClient(_AsAccount(app, account), raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# AI budget
# ---------------------------------------------------------------------------

def test_owner_is_unlimited(accts, provider):
    with account_context.use(accts.owner):
        _spend(50)
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


# Review finding 5: members cannot pick expensive models.

def test_member_expensive_model_replaced_by_allowed(accts, provider):
    with account_context.use(accts.m1):
        assert ai._call_api("gpt-6-astra", MSGS, 50, "test") == "ok"
    assert provider[0]["model"] == "gpt-6-luna"


def test_owner_keeps_chosen_model(accts, provider):
    with account_context.use(accts.owner):
        ai._call_api("gpt-6-astra", MSGS, 50, "test")
    assert provider[0]["model"] == "gpt-6-astra"


def test_member_models_from_env(accts, provider, monkeypatch):
    monkeypatch.setenv("MEMBER_AI_MODELS", "gpt-6-sol, gpt-6-luna")
    with account_context.use(accts.m1):
        ai._call_api("gpt-6-luna", MSGS, 50, "test")
        ai._call_api("gpt-6-astra", MSGS, 50, "test")
    assert [c["model"] for c in provider] == ["gpt-6-luna", "gpt-6-sol"]


def test_member_stream_model_replaced(accts, provider):
    with account_context.use(accts.m1):
        assert limits.effective_model("deepseek-v4-pro") == "gpt-6-luna"
        assert limits.effective_model("gpt-6-luna") == "gpt-6-luna"


def test_single_user_mode_keeps_model(tmp_path, monkeypatch):
    acct = _account(tmp_path, "solo")
    with account_context.use(acct):
        assert limits.effective_model("gpt-6-astra") == "gpt-6-astra"


def test_member_under_budget_passes(accts, provider):
    with account_context.use(accts.m1):
        _spend(0.15)
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


def test_member_over_budget_blocked_before_provider(accts, provider):
    with account_context.use(accts.m1):
        _spend(0.60)
        with pytest.raises(ai.BudgetExceeded) as ei:
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
        assert str(ei.value) == MESSAGE
    assert provider == []  # never reached the provider


def test_budget_comes_from_env(accts, provider, monkeypatch):
    monkeypatch.setenv("AI_DAILY_BUDGET_USD", "0.10")
    with account_context.use(accts.m1):
        _spend(0.15)
        with pytest.raises(ai.BudgetExceeded):
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
    monkeypatch.setenv("AI_DAILY_BUDGET_USD", "garbage")
    assert limits.ai_budget_usd() == limits.DEFAULT_AI_DAILY_BUDGET_USD


def test_day_rollover_resets(accts, provider, monkeypatch):
    with account_context.use(accts.m1):
        _spend(0.60)
        with pytest.raises(ai.BudgetExceeded):
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
        monkeypatch.setattr(limits, "_now", lambda: datetime.now() + timedelta(days=1))
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


def test_budgets_are_independent_per_account(accts, provider):
    with account_context.use(accts.m1):
        _spend(0.60)
        with pytest.raises(ai.BudgetExceeded):
            ai._call_api("gpt-6-luna", MSGS, 50, "test")
    with account_context.use(accts.m2):
        assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


def test_unpriced_model_still_counts(accts, provider):
    with account_context.use(accts.m1):
        for _ in range(60):
            database.log_api_call(model="some-new-model-9", input_tokens=1,
                                  output_tokens=1, purpose="test")
        with pytest.raises(ai.BudgetExceeded):
            ai._call_api("gpt-6-luna", MSGS, 50, "test")


def test_single_user_mode_is_unlimited(tmp_path, monkeypatch, provider):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "single.db"))
    database.init_db()
    _spend(50)
    assert limits.is_limited() is False
    assert ai._call_api("gpt-6-luna", MSGS, 50, "test") == "ok"
    assert len(provider) == 1


def test_stream_over_budget_raises_before_provider(accts, provider):
    with account_context.use(accts.m1):
        _spend(0.60)
        with pytest.raises(ai.BudgetExceeded):
            next(ai._stream_api("gpt-6-luna", MSGS, 50, "test"))
    assert provider == []


# ---------------------------------------------------------------------------
# HTTP mapping, stream endpoints, usage endpoint
# ---------------------------------------------------------------------------

def test_http_429_json(accts, provider, monkeypatch):
    monkeypatch.setattr(dict_routes, "ai_disabled", lambda: False)
    client = _client(accts.m1, dict_routes.router)
    with account_context.use(accts.m1):
        _spend(0.60)
    r = client.post("/api/dict/lookup", json={"query": "你好", "lang": "zh"})
    assert r.status_code == 429
    assert r.json() == {"code": "ai_budget_exceeded", "detail": MESSAGE}
    assert provider == []


def test_stream_endpoint_emits_error_event(accts, provider, monkeypatch):
    monkeypatch.setattr(dict_routes, "ai_disabled", lambda: False)
    client = _client(accts.m1, dict_routes.router)
    with account_context.use(accts.m1):
        _spend(0.60)
    r = client.post("/api/dict/lookup-stream", json={"query": "你好", "lang": "zh"})
    assert r.status_code == 200
    events = [json.loads(line[len("data: "):]) for line in r.text.splitlines()
              if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["error"]
    assert events[0]["detail"] == MESSAGE
    assert provider == []


def test_limits_endpoint(accts):
    with account_context.use(accts.m1):
        _spend(0.20)
        database.add_tts_chars_used(limits.today_key(), 123)
    r = _client(accts.m1).get("/api/account/limits")
    assert r.status_code == 200
    body = r.json()
    assert body["ai"]["budget_usd"] == 0.5
    assert body["ai"]["unlimited"] is False
    assert abs(body["ai"]["spent_usd"] - 0.20) < 0.001
    assert body["tts"] == {"limit_chars": 20000, "used_chars": 123, "unlimited": False}

    owner = _client(accts.owner).get("/api/account/limits").json()
    assert owner["ai"]["unlimited"] is True and owner["ai"]["budget_usd"] is None
    assert owner["tts"]["unlimited"] is True and owner["tts"]["limit_chars"] is None


# ---------------------------------------------------------------------------
# Background story job
# ---------------------------------------------------------------------------

def test_background_story_job_ends_with_readable_error(accts, provider, monkeypatch):
    def fake_sentences(cards, **kw):  # the real story generator would call _call_api
        ai._call_api("gpt-6-luna", MSGS, 50, "story")
        return [], ""

    monkeypatch.setattr(story_routes, "_generate_story_sentences", fake_sentences)
    key = "budget-test/reading/zh"
    with account_context.use(accts.m1):
        _spend(0.60)
        story_routes._generating.add(key)
        story_routes._start_background_generation(
            1, "reading", "2026-01-01", [{"word_lang": "en"}],
            topic=None, max_hsk=2, model="gpt-6-luna", grammar_focus=None,
            grammar_pct=75, mode="story", chapter_ids=None, progress_key=key, lang="zh")
        deadline = time.time() + 10
        state = None
        while time.time() < deadline:
            state = ai._story_progress.get(key)
            if state and state.get("phase") in ("done", "error"):
                break
            time.sleep(0.05)
    assert state is not None and state["phase"] == "error"
    assert state["msg"] == MESSAGE
    assert provider == []


# ---------------------------------------------------------------------------
# Speech (new synthesis only)
# ---------------------------------------------------------------------------

class _FakeCommunicate:
    calls = 0

    def __init__(self, text, voice):
        self.text = text

    async def save(self, fname):
        type(self).calls += 1
        with open(fname, "wb") as f:
            f.write(b"ID3fake")


@pytest.fixture
def real_tts(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "_ensure_cached", _REAL_ENSURE_CACHED)
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", str(tmp_path / "ttscache"))
    monkeypatch.setattr(tts, "_hot", set())
    monkeypatch.setattr(tts.edge_tts, "Communicate", _FakeCommunicate)
    _FakeCommunicate.calls = 0


def test_tts_limit_blocks_new_text_but_serves_cached(accts, real_tts, monkeypatch):
    monkeypatch.setenv("TTS_DAILY_NEW_CHARS", "5")
    client = _client(accts.m1, story_routes.router)

    r = client.get("/api/tts-file", params={"text": "你好吗", "lang": "zh"})  # 3 new chars
    assert r.status_code == 200
    assert _FakeCommunicate.calls == 1

    r = client.get("/api/tts-file", params={"text": "再见吧啊", "lang": "zh"})  # 3 + 4 > 5
    assert r.status_code == 429
    assert r.json()["code"] == "tts_limit_exceeded"
    assert _FakeCommunicate.calls == 1

    r = client.get("/api/tts-file", params={"text": "你好吗", "lang": "zh"})  # cached
    assert r.status_code == 200
    assert _FakeCommunicate.calls == 1
    with account_context.use(accts.m1):
        assert database.get_tts_chars_used(limits.today_key()) == 3


def test_tts_limit_is_per_account_and_resets_daily(accts, real_tts, monkeypatch):
    monkeypatch.setenv("TTS_DAILY_NEW_CHARS", "5")
    with account_context.use(accts.m1):
        asyncio.run(tts._ensure_cached("你好吗"))
        with pytest.raises(limits.TTSLimitExceeded):
            asyncio.run(tts._ensure_cached("再见吧啊"))
        monkeypatch.setattr(limits, "_now", lambda: datetime.now() + timedelta(days=1))
        asyncio.run(tts._ensure_cached("再见吧啊"))  # next day: allowed
    monkeypatch.setattr(limits, "_now", datetime.now)  # today again
    with account_context.use(accts.m2):
        assert database.get_tts_chars_used(limits.today_key()) == 0  # own counter


def test_tts_owner_unlimited_and_not_counted(accts, real_tts, monkeypatch):
    monkeypatch.setenv("TTS_DAILY_NEW_CHARS", "1")
    with account_context.use(accts.owner):
        asyncio.run(tts._ensure_cached("很长很长的一句话"))
        assert database.get_tts_chars_used(limits.today_key()) == 0


def test_tts_failed_synthesis_is_not_counted(accts, real_tts, monkeypatch):
    async def boom(self, fname):
        raise RuntimeError("provider down")
    monkeypatch.setattr(_FakeCommunicate, "save", boom)
    with account_context.use(accts.m1):
        with pytest.raises(RuntimeError):
            asyncio.run(tts._ensure_cached("你好吗"))
        assert database.get_tts_chars_used(limits.today_key()) == 0


def test_tts_single_user_mode_unlimited(tmp_path, real_tts, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "single.db"))
    database.init_db()
    monkeypatch.setenv("TTS_DAILY_NEW_CHARS", "1")
    asyncio.run(tts._ensure_cached("很长很长的一句话"))
    assert _FakeCommunicate.calls == 1
