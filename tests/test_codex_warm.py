"""Tests für die vorgestartete Codex-Reserve fürs Wörterbuch (#1882). Kein echter Prozess, kein Netz."""
import json
import queue

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import ai
import codex_sub
import database
import main
import routes.dictionary

client = TestClient(main.app)

MODEL = "gpt-6-luna"
MSGS = [{"role": "user", "content": "Hallo Welt"}]


class _FakeStdin:
    def __init__(self):
        self.lines = []
        self.closed = False

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def messages(self):
        return [json.loads(l) for l in self.lines if l.strip()]


class _FakeProc:
    def __init__(self, lines):
        self.stdin = _FakeStdin()
        self.stdout = iter(l + "\n" for l in lines)
        self.killed = False
        self.returncode = None

    def poll(self):
        return 0 if self.killed else self.returncode

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class _FakeTmp:
    name = "/fake/tmp"

    def cleanup(self):
        pass


def _j(**kw):
    return json.dumps(kw)


def _turn_lines():
    return [
        _j(id=3, result={}),
        _j(method="item/agentMessage/delta", params={"delta": "Hal"}),
        _j(method="item/agentMessage/delta", params={"delta": "lo"}),
        _j(method="thread/tokenUsage/updated", params={"tokenUsage": {"last": {
            "inputTokens": 7, "cachedInputTokens": 2, "outputTokens": 4}}}),
        _j(method="turn/completed", params={"turn": {"status": "completed", "error": None}}),
    ]


def _open_lines():
    return [_j(id=1, result={}), _j(id=20, result={"thread": {"id": "T1"}})]


def _session(lines):
    q = queue.Queue()
    for line in lines:
        q.put(line)
    q.put(codex_sub._EOF)
    return codex_sub._Session(_FakeProc(lines), q, _FakeTmp())


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    def reset():
        codex_sub._spares.clear()
        codex_sub._warming.clear()
        codex_sub._keep_until.clear()
        codex_sub._keeper_running = False

    reset()
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: "/fake/codex")
    yield
    reset()


def _no_spawn(*a, **k):
    raise AssertionError("must not spawn")


def test_stream_uses_spare(monkeypatch):
    sess = _session(_turn_lines())
    codex_sub._spares[MODEL] = (sess, "T9", codex_sub._monotonic())
    warmed = []
    monkeypatch.setattr(codex_sub, "_spawn", _no_spawn)
    monkeypatch.setattr(codex_sub, "prewarm", warmed.append)
    out = list(codex_sub.stream(MODEL, MSGS, fast=True, effort="none", isolated=True))
    assert out == ["Hal", "lo"]
    sent = sess.proc.stdin.messages()
    assert [m.get("method") for m in sent] == ["turn/start"]
    assert sent[0]["params"]["threadId"] == "T9"
    assert sent[0]["params"]["serviceTier"] == "priority"
    assert codex_sub._spares == {}
    assert warmed == [MODEL]
    assert sess.proc.killed


def test_dead_spare_falls_back_to_spawning(monkeypatch):
    dead = _session([])
    dead.proc.returncode = 1
    codex_sub._spares[MODEL] = (dead, "T9", codex_sub._monotonic())
    fresh = _session(_open_lines() + _turn_lines())
    monkeypatch.setattr(codex_sub, "_spawn", lambda bin_path: fresh)
    monkeypatch.setattr(codex_sub, "prewarm", lambda model: None)
    assert list(codex_sub.stream(MODEL, MSGS, isolated=True)) == ["Hal", "lo"]
    assert fresh.proc.stdin.messages()[-1]["params"]["threadId"] == "T1"
    assert dead.proc.stdin.closed


def test_broken_spare_retries_once_with_fresh_process(monkeypatch):
    broken = _session([
        _j(id=3, result={}),
        _j(method="error", params={"error": {"message": "websocket closed"}}),
    ])
    codex_sub._spares[MODEL] = (broken, "T9", codex_sub._monotonic())
    fresh = _session(_open_lines() + _turn_lines())
    spawned = []

    def _fake_spawn(bin_path):
        spawned.append(bin_path)
        return fresh

    monkeypatch.setattr(codex_sub, "_spawn", _fake_spawn)
    monkeypatch.setattr(codex_sub, "prewarm", lambda model: None)
    assert list(codex_sub.stream(MODEL, MSGS, isolated=True)) == ["Hal", "lo"]
    assert broken.proc.killed
    assert fresh.proc.killed
    assert len(spawned) == 1


def test_spare_failing_after_delta_is_not_retried(monkeypatch):
    broken = _session([
        _j(id=3, result={}),
        _j(method="item/agentMessage/delta", params={"delta": "Hal"}),
        _j(method="turn/completed", params={"turn": {"status": "failed", "error": {"message": "boom"}}}),
    ])
    codex_sub._spares[MODEL] = (broken, "T9", codex_sub._monotonic())
    monkeypatch.setattr(codex_sub, "_spawn", _no_spawn)
    monkeypatch.setattr(codex_sub, "prewarm", lambda model: None)
    gen = codex_sub.stream(MODEL, MSGS, isolated=True)
    assert next(gen) == "Hal"
    with pytest.raises(codex_sub.CodexError, match="boom"):
        next(gen)
    assert broken.proc.killed


def test_warm_stores_spare_inside_keep_window(monkeypatch):
    sess = _session(_open_lines())
    monkeypatch.setattr(codex_sub, "_spawn", lambda bin_path: sess)
    codex_sub._keep_until[MODEL] = codex_sub._monotonic() + 100
    codex_sub._warming.add(MODEL)
    codex_sub._warm(MODEL)
    assert codex_sub._spares[MODEL][:2] == (sess, "T1")
    assert not sess.proc.killed
    assert MODEL not in codex_sub._warming


def test_warm_closes_spare_outside_keep_window(monkeypatch):
    sess = _session(_open_lines())
    monkeypatch.setattr(codex_sub, "_spawn", lambda bin_path: sess)
    codex_sub._keep_until[MODEL] = codex_sub._monotonic() - 1
    codex_sub._warm(MODEL)
    assert codex_sub._spares == {}
    assert sess.proc.killed


def test_keeper_closes_expired_spare_and_exits(monkeypatch):
    sess = _session([])
    codex_sub._spares[MODEL] = (sess, "T9", 0.0)
    codex_sub._keep_until[MODEL] = 10.0
    codex_sub._keeper_running = True
    sleeps = []
    monkeypatch.setattr(codex_sub, "_sleep", sleeps.append)
    monkeypatch.setattr(codex_sub, "_monotonic", lambda: 20.0)
    codex_sub._keeper()  # kehrt zurück, weil nichts mehr warm zu halten ist
    assert len(sleeps) == 1
    assert codex_sub._spares == {} and codex_sub._keep_until == {}
    assert codex_sub._keeper_running is False
    assert sess.proc.killed


def test_prewarm_invalid_model_does_nothing():
    codex_sub.prewarm("gpt;x")
    assert codex_sub._keep_until == {}
    assert codex_sub._warming == set()


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()


def test_prewarm_dictionary_only_in_subscription_mode(app_db, monkeypatch):
    warmed = []
    monkeypatch.setattr(codex_sub, "prewarm", warmed.append)
    assert ai.prewarm_dictionary() is False
    assert warmed == []
    database.set_app_setting("gpt_backend", "subscription")
    try:
        assert ai.prewarm_dictionary() is True
        assert warmed == [MODEL]
    finally:
        database.set_app_setting("gpt_backend", "api")


@pytest.mark.parametrize("warming", [True, False])
def test_warm_route(app_db, monkeypatch, warming):
    monkeypatch.setattr(routes.dictionary, "ai_disabled", lambda: False)
    monkeypatch.setattr(ai, "prewarm_dictionary", lambda: warming)
    r = client.post("/api/dict/warm")
    assert r.status_code == 200, r.text
    assert r.json() == {"warming": warming}
