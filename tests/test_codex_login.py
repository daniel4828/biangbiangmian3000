"""`codex login --device-auth` from the settings page (#1911), with a fake codex."""
import sys
import time

import pytest

import codex_login
import codex_sub

URL = "https://auth.openai.com/codex/device"
CODE = "ABCD-12345"

_SCRIPT = """#!{python}
import os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "runs"), "a") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\\n")
print("WARNING: proceeding, even though nothing", file=sys.stderr, flush=True)
{before}
print("1. Open this link in your browser and sign in to your account")
print("   \\x1b[94m{url}\\x1b[0m")
print("2. Enter this one-time code \\x1b[90m(expires in 15 minutes)\\x1b[0m")
print("   \\x1b[94m{code}\\x1b[0m", flush=True)
go = os.path.join(here, "go")
for _ in range(1500):
    if os.path.exists(go):
        time.sleep(0.02)
        sys.exit(int(open(go).read() or 1))
    time.sleep(0.02)
sys.exit(1)
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.setattr(codex_login, "_state", codex_login._new_state())
    spares = []
    monkeypatch.setattr(codex_sub, "shutdown_spares", lambda: spares.append(1))

    def make(before=""):
        path = tmp_path / "codex"
        path.write_text(_SCRIPT.format(python=sys.executable, before=before,
                                       url=URL, code=CODE))
        path.chmod(0o755)
        monkeypatch.setattr(codex_sub, "codex_bin", lambda: str(path))

    def finish(returncode):
        (tmp_path / "go.tmp").write_text(str(returncode))
        (tmp_path / "go.tmp").rename(tmp_path / "go")

    make.finish = finish
    make.spares = spares
    make.runs = lambda: (tmp_path / "runs").read_text().splitlines()
    yield make
    codex_login.cancel()


def wait_for(state):
    deadline = time.time() + 20
    while time.time() < deadline:
        current = codex_login.status()
        if current["state"] == state:
            return current
        time.sleep(0.02)
    pytest.fail(f"state never became {state}: {codex_login.status()}")


def test_link_and_code_are_parsed(fake):
    fake()
    before = time.time()
    assert codex_login.start()["state"] == "starting"
    current = wait_for("waiting")
    assert current["url"] == URL and current["code"] == CODE
    assert before + 890 < current["expires_at"] < time.time() + 901
    assert fake.runs() == ["login --device-auth"]


def test_success_drops_spare_processes(fake):
    fake()
    codex_login.start()
    wait_for("waiting")
    fake.finish(0)
    current = wait_for("success")
    assert fake.spares == [1]
    assert current["code"] == "" and current["url"] == ""


def test_failure(fake):
    fake()
    codex_login.start()
    wait_for("waiting")
    fake.finish(1)
    assert wait_for("failed")["detail"] == "The sign-in did not finish."
    assert fake.spares == []


def test_device_sign_in_not_enabled(fake):
    fake(before='print("Device code login is not enabled", file=sys.stderr, flush=True)')
    codex_login.start()
    wait_for("waiting")
    fake.finish(1)
    assert "Settings › Security" in wait_for("failed")["detail"]


def test_cancel(fake):
    fake()
    codex_login.start()
    wait_for("waiting")
    proc = codex_login._proc
    assert codex_login.cancel()["state"] == "cancelled"
    proc.wait(timeout=5)
    time.sleep(0.1)  # the watcher of the killed run must not overwrite the state
    assert codex_login.status()["state"] == "cancelled"


def test_second_start_reuses_the_running_process(fake):
    fake()
    codex_login.start()
    wait_for("waiting")
    assert codex_login.start()["code"] == CODE
    assert len(fake.runs()) == 1


def test_expired_run_is_killed(fake):
    fake()
    codex_login.start()
    wait_for("waiting")
    proc = codex_login._proc
    codex_login._state["expires_at"] = time.time() - 61
    assert codex_login.status()["state"] == "failed"
    proc.wait(timeout=5)


def test_foreign_link_is_ignored(fake):
    fake(before='print("https://openai.com.evil.example/x https://evil.example/", flush=True)')
    codex_login.start()
    assert wait_for("waiting")["url"] == URL


def test_no_binary(fake, monkeypatch):
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: None)
    with pytest.raises(codex_sub.CodexError):
        codex_login.start()
    assert codex_login.check()["state"] == "missing"


def test_check_mapping(monkeypatch):
    monkeypatch.setattr(codex_sub, "codex_bin", lambda: "/fake/codex")
    monkeypatch.setattr(codex_sub, "login_status", lambda: {"logged_in": False})
    assert codex_login.check() == {"state": "missing", "detail": "Not signed in."}

    monkeypatch.setattr(codex_sub, "login_status", lambda: {"logged_in": True})
    monkeypatch.setattr(codex_sub, "read_rate_limits", lambda **kwargs: {"rateLimits": {}})
    assert codex_login.check()["state"] == "ok"

    for message, state in (("codex JSON-RPC error: 401 Unauthorized secret-detail", "rejected"),
                           ("codex timed out after 20s secret-detail", "unclear")):
        def fail(**kwargs):
            raise codex_sub.CodexError(message)

        monkeypatch.setattr(codex_sub, "read_rate_limits", fail)
        result = codex_login.check()
        assert result["state"] == state
        assert "secret-detail" not in result["detail"]
