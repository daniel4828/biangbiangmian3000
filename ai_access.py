"""AI access managed by the owner from the settings page (#1911): API keys.

The keys are still only read from environment variables. Saving one rewrites the
server's `.env` (systemd EnvironmentFile and main._load_env) and updates
os.environ of the running process, so it works at once.

A key never leaves this module except towards its own provider: not in results,
not in error texts, not in logs.
"""
import http.client
import logging
import os
import pathlib
import re
import stat
import tempfile
import threading
import urllib.error
import urllib.request

import anthropic
import openai

import ai

logger = logging.getLogger(__name__)

ENV_FILE = pathlib.Path(__file__).resolve().parent / ".env"

PROVIDERS = {
    "openai": {"label": "OpenAI", "env": "OPENAI_API_KEY",
               "models_url": "https://api.openai.com/v1/models",
               "console_url": "https://platform.openai.com/api-keys"},
    "deepseek": {"label": "DeepSeek", "env": "DEEPSEEK_API_KEY",
                 "models_url": "https://api.deepseek.com/models",
                 "console_url": "https://platform.deepseek.com/api_keys"},
    "zhipu": {"label": "Zhipu", "env": "ZHIPU_API_KEY",
              "models_url": "https://open.bigmodel.cn/api/paas/v4/models",
              "console_url": "https://bigmodel.cn/usercenter/proj-mgmt/apikeys"},
    "qwen": {"label": "Qwen", "env": "QWEN_API_KEY",
             "models_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/models",
             "console_url": "https://modelstudio.console.alibabacloud.com/"},
    "anthropic": {"label": "Anthropic", "env": "ANTHROPIC_API_KEY",
                  "models_url": "https://api.anthropic.com/v1/models",
                  "console_url": "https://console.anthropic.com/settings/keys"},
}

_KEY_RE = re.compile(r"[A-Za-z0-9._-]{16,400}")
_CHECK_TIMEOUT = 10
_env_lock = threading.Lock()

_AUTH_MESSAGE = ("The server's AI access no longer works: the provider rejected its key. "
                 "The owner can fix this in Settings › AI access.")


class KeyRejected(Exception):
    """The provider answered 401 to the new key; nothing was changed."""


def key_overview() -> list[dict]:
    rows = []
    for pid, p in PROVIDERS.items():
        key = os.environ.get(p["env"], "").strip()
        rows.append({"id": pid, "label": p["label"], "console_url": p["console_url"],
                     "configured": bool(key),
                     "last4": key[-4:] if len(key) >= 16 else ""})
    return rows


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another address: never follow one."""

    def redirect_request(self, *args, **kwargs):
        return None


def _http_status(url: str, headers: dict, timeout: float) -> int:
    """HTTP status of a GET. Raises OSError when the server cannot be reached."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as e:
        e.close()
        return e.code
    except http.client.HTTPException as e:
        raise OSError(type(e).__name__)


def _result(state: str, detail: str) -> dict:
    return {"state": state, "detail": detail}


def check_key(provider: str, key: str | None = None) -> dict:
    """Ask the provider for its model list (free) with the given or current key."""
    p = PROVIDERS[provider]
    if key is None:
        key = os.environ.get(p["env"], "").strip()
    if not key:
        return _result("missing", "No key.")
    if provider == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        headers = {"Authorization": f"Bearer {key}"}
    try:
        status = _http_status(p["models_url"], headers, _CHECK_TIMEOUT)
    except OSError:
        return _result("unclear", "The provider could not be reached.")
    except ValueError:
        # http.client quotes the header value in its message: never pass it on.
        return _result("unclear", "The key contains characters that cannot be sent.")
    if status == 200:
        return _result("ok", "Accepted.")
    if status == 401:
        return _result("rejected", "The provider does not accept this key.")
    return _result("unclear", f"The provider answered {int(status)}.")


def save_key(provider: str, key: str) -> dict:
    """Test the key, then store it in .env and use it at once."""
    p = PROVIDERS[provider]
    key = key.strip()
    if not _KEY_RE.fullmatch(key):
        raise ValueError("That does not look like an API key.")
    check = check_key(provider, key)
    if check["state"] == "rejected":
        raise KeyRejected(f"{p['label']} does not accept this key. Nothing was changed.")
    _write_env(p["env"], key)
    os.environ[p["env"]] = key
    ai._briefing_model_cache = None
    ai._balance_cache.update(at=0.0, data=None)
    logger.info("API key for %s replaced (check: %s)", provider, check["state"])
    return check


def _write_env(name: str, value: str) -> None:
    """Set NAME=value in ENV_FILE, atomically; all other lines stay byte-identical."""
    with _env_lock:
        path = os.path.realpath(ENV_FILE)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except FileNotFoundError:
            data, mode = b"", 0o600

        pattern = re.compile(rb"^\s*(export\s+)?" + re.escape(name.encode()) + rb"\s*=")
        assignment = f"{name}={value}".encode()
        out, replaced = [], False
        for line in data.splitlines(keepends=True):
            match = pattern.match(line)
            if not match:
                out.append(line)
            elif not replaced:
                ending = line[len(line.rstrip(b"\r\n")):]
                prefix = b"export " if match.group(1) else b""
                out.append(prefix + assignment + ending)
                replaced = True
        content = b"".join(out)
        if not replaced:
            if content and not content.endswith((b"\n", b"\r")):
                content += b"\n"
            content += assignment + b"\n"

        fd, tmp = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "wb") as fh:
                os.fchmod(fh.fileno(), mode)
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def friendly_error(e: Exception) -> str | None:
    """A readable sentence for a rejected provider key, else None."""
    if isinstance(e, (openai.AuthenticationError, anthropic.AuthenticationError)):
        return _AUTH_MESSAGE
    return None
