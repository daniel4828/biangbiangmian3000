"""Sign the server's Codex CLI in from the settings page (#1911).

Runs `codex login --device-auth`, which prints a link and a one-time code and
then waits (up to 15 minutes) until the owner has confirmed them in a browser.
One process at a time, state shared by the whole server. The CLI's raw output is
never returned or logged.
"""
import atexit
import logging
import os
import re
import signal
import subprocess
import tempfile
import threading
import time

import account_context
import codex_sub

logger = logging.getLogger(__name__)

CODE_LIFETIME_SECS = 900
_KILL_GRACE_SECS = 60

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_URL_RE = re.compile(r"https://([a-z0-9-]+\.)*(openai|chatgpt)\.com/\S*")
_CODE_RE = re.compile(r"[A-Z0-9]{4}-[A-Z0-9]{4,6}")

_FAILED = "The sign-in did not finish."
_NOT_ENABLED = ("Device code sign-in is not enabled for this ChatGPT account. "
                "Turn it on in ChatGPT under Settings › Security.")
_ACTIVE = ("starting", "waiting")
# Words in a CodexError that mean the stored sign-in itself is the problem.
_AUTH_HINTS = ("401", "unauthorized", "token", "sign in", "log in", "login", "auth")


def _new_state(state: str = "idle", expires_at: float = 0, detail: str = "") -> dict:
    return {"state": state, "url": "", "code": "", "expires_at": expires_at, "detail": detail}


_lock = threading.Lock()
_state = _new_state()
_proc: subprocess.Popen | None = None
_run_id = 0


def _kill(proc) -> None:
    """Kill the whole process group: `codex` is a node wrapper with a child."""
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        proc.kill()


def _expire_locked() -> None:
    global _state
    if _state["state"] in _ACTIVE and time.time() > _state["expires_at"] + _KILL_GRACE_SECS:
        _kill(_proc)
        _state = _new_state("failed", detail=_FAILED)


def start() -> dict:
    """Start a sign-in, or return the running one. Raises codex_sub.CodexError."""
    global _state, _proc, _run_id
    with _lock:
        _expire_locked()
        if _state["state"] in _ACTIVE:
            return dict(_state)
        bin_path = codex_sub.codex_bin()
        if not bin_path:
            raise codex_sub.CodexError("Codex is not installed on this server.")
        tmp = tempfile.TemporaryDirectory(prefix="bbm-codex-login-")
        proc = None
        try:
            proc = subprocess.Popen(
                [bin_path, "login", "--device-auth"], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                errors="replace", bufsize=1, env=codex_sub._env(bin_path), cwd=tmp.name,
                start_new_session=True)
            _run_id += 1
            _proc = proc
            _state = _new_state("starting", expires_at=time.time() + CODE_LIFETIME_SECS)
            account_context.spawn(_watch, args=(_run_id, proc, tmp), name="codex-login")
        except (OSError, RuntimeError) as e:
            _kill(proc)
            tmp.cleanup()
            _state = _new_state("failed", detail=_FAILED)
            logger.error("codex login could not be started: %s", type(e).__name__)
            raise codex_sub.CodexError("Codex could not be started.")
        return dict(_state)


def _watch(run_id: int, proc, tmp) -> None:
    url = code = ""
    not_enabled = False
    try:
        for line in proc.stdout:
            text = _ANSI_RE.sub("", line).strip()
            if "not enabled" in text.lower():
                not_enabled = True
            url = url or next((t for t in text.split() if _URL_RE.fullmatch(t)), "")
            if _CODE_RE.fullmatch(text):
                code = text
            if url and code:
                with _lock:
                    if run_id == _run_id and _state["state"] == "starting":
                        _state.update(state="waiting", url=url, code=code)
    except (OSError, ValueError) as e:
        logger.warning("codex login output could not be read: %s", type(e).__name__)
        _kill(proc)
    finally:
        returncode = proc.wait()
        proc.stdout.close()
        tmp.cleanup()
        _finish(run_id, returncode, not_enabled)


def _finish(run_id: int, returncode: int, not_enabled: bool) -> None:
    global _state
    logger.info("codex login ended with exit code %s", returncode)
    if returncode == 0:
        # Pre-started processes still hold the old sign-in.
        codex_sub.shutdown_spares()
    with _lock:
        if run_id != _run_id or _state["state"] not in _ACTIVE:
            return  # cancelled, expired or replaced by a newer run
        if returncode == 0:
            _state = _new_state("success")
        else:
            _state = _new_state("failed", detail=_NOT_ENABLED if not_enabled else _FAILED)


def status() -> dict:
    with _lock:
        _expire_locked()
        return dict(_state)


def cancel() -> dict:
    global _state
    with _lock:
        if _state["state"] in _ACTIVE:
            _kill(_proc)
            _state = _new_state("cancelled")
        return dict(_state)


def check() -> dict:
    """Does the stored sign-in work? Reads the rate limits (costs nothing)."""
    if not codex_sub.codex_bin():
        return {"state": "missing", "detail": "Codex is not installed on this server."}
    if not codex_sub.login_status().get("logged_in"):
        return {"state": "missing", "detail": "Not signed in."}
    try:
        codex_sub.read_rate_limits(timeout=20)
    except codex_sub.CodexError as e:
        logger.warning("codex sign-in check failed: %s", e)
        message = str(e).lower()
        if any(hint in message for hint in _AUTH_HINTS):
            return {"state": "rejected",
                    "detail": "The sign-in is no longer valid. Sign in again."}
        return {"state": "unclear", "detail": "Codex did not answer."}
    return {"state": "ok", "detail": "Works."}


def _cleanup() -> None:
    _kill(_proc)


atexit.register(_cleanup)
