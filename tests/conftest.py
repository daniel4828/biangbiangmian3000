"""Shared pytest setup (issue #615).

The safety net here exists because a wrong monkeypatch is invisible: for a long
time two test modules patched `database.DB_PATH` instead of
`database.core.DB_PATH`. `database/__init__.py` does `from .core import *`, so
the package-level name is only a copy — get_db() kept connecting to the real
data/srs.db, and the tests quietly wrote to it. The symptom was a confusing
`UNIQUE constraint failed: decks.name` from leftover rows, not an obvious
"you are writing to production" error.

Pointing DB_PATH at a throwaway file before any test imports a database module
means a missing patch can, at worst, produce a stray file in a temp directory.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Must be set before database.core is imported: it reads DB_PATH at import time.
_FALLBACK_DB = os.path.join(tempfile.mkdtemp(prefix="biangbiangmian3000-tests-"), "fallback.db")
os.environ["DB_PATH"] = _FALLBACK_DB
# Same net for the control database (#1859): multi-user limit checks read it.
os.environ["ACCOUNTS_DB"] = os.path.join(os.path.dirname(_FALLBACK_DB), "accounts.db")

# DISABLE_AI is deliberately NOT set here: routes.utils reads it at import time,
# and tests like test_api's story suite mock the AI layer and assert it was
# called. Modules that want it (test_offline_sync, test_prompt_templates) set it
# themselves before importing.


import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "tense_focus: test exercises tense_focus itself (the autouse fixture that "
        "switches Zeit des Tages off for the other tests is skipped)",
    )
    config.addinivalue_line(
        "markers",
        "weighted_persons: Zeit-des-Tages test of the frequency-weighted person "
        "rotation (#1479); the other tense_focus tests pin the even rotation",
    )


@pytest.fixture(autouse=True)
def _tense_focus_off_by_default(request, monkeypatch):
    """Zeit des Tages (#1434) is ON by default in production; the older slot /
    follow-up tests assert the normal rotation, so it is switched off here.
    Tests of the focus itself opt in with @pytest.mark.tense_focus."""
    if request.node.get_closest_marker("tense_focus"):
        return
    import tense_focus
    monkeypatch.setattr(tense_focus, "current", lambda today=None: None)


@pytest.fixture(autouse=True)
def _no_real_codex_cli(monkeypatch):
    """Never let a test reach a Codex CLI installed on the developer's machine.

    Since T66 a member's AI calls go through the owner's Codex subscription
    whenever codex_sub.codex_bin() finds a binary. Without this stub the member
    tests would quietly behave differently (and call the real subscription) on
    a machine with `codex` on PATH. Tests that exercise the subscription path
    patch codex_bin themselves, after this fixture has run.
    """
    import codex_sub

    monkeypatch.setattr(codex_sub, "codex_bin", lambda: None)


@pytest.fixture(autouse=True)
def _no_real_tts(monkeypatch, tmp_path_factory):
    """Never let a test open an edge-tts connection.

    Once the DB isolation above was fixed, the story endpoint tests started
    actually reaching the TTS preload step — one test file went from instant to
    85 seconds of real network calls, and it would fail outright on a machine
    with no internet. Audio generation is not what any of these tests are
    checking, so stub it at the single choke point every path goes through.
    """
    import tts

    cache = tmp_path_factory.mktemp("tts")

    async def _fake_ensure_cached(text, voice=tts.VOICE):
        path = cache / f"{abs(hash((text, voice)))}.mp3"
        path.write_bytes(b"")
        return str(path)

    monkeypatch.setattr(tts, "_ensure_cached", _fake_ensure_cached)


# ---------------------------------------------------------------------------
# Hermetic tests (#1748, T02 follow-up): no test may reach the network.
# A connect() to anything but loopback raises at once instead of hanging on a
# timeout or depending on whether the machine has internet. Tests that really
# need a socket use 127.0.0.1 / localhost / a unix socket.
# ---------------------------------------------------------------------------
import socket as _socket

_real_connect = _socket.socket.connect
_real_connect_ex = _socket.socket.connect_ex
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}


class NetworkBlocked(RuntimeError):
    pass


def _check_addr(sock, address):
    if sock.family == getattr(_socket, "AF_UNIX", object()):
        return
    host = address[0] if isinstance(address, tuple) and address else address
    if host not in _LOOPBACK:
        raise NetworkBlocked(f"test tried to open a network connection to {address!r}")


def _guarded_connect(self, address):
    _check_addr(self, address)
    return _real_connect(self, address)


def _guarded_connect_ex(self, address):
    _check_addr(self, address)
    return _real_connect_ex(self, address)


# Requests through an HTTP(S) proxy would connect to the proxy (often on
# loopback) and slip past the check, so tests run without one.
for _var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_var, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"

_socket.socket.connect = _guarded_connect
_socket.socket.connect_ex = _guarded_connect_ex


@pytest.fixture(autouse=True)
def _story_stream_uses_call_api(monkeypatch):
    """The story call streams in production (#1759, ai._story_call_live), but
    tests stub AI on ai._call_api (CLAUDE.md). Route the stream through it,
    looked up at call time so a test's own _call_api patch applies. Tests of
    the streaming itself patch ai._stream_story_deltas after this fixture."""
    import ai

    def _via_call_api(model, messages, max_tokens, purpose):
        yield ai._call_api(model, messages, max_tokens, purpose=purpose)

    monkeypatch.setattr(ai, "_stream_story_deltas", _via_call_api)
