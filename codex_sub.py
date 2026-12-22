"""GPT über das ChatGPT/Codex-Abo statt der bezahlten OpenAI-API (#1582).

Ruft die `codex exec`-CLI auf. 🔴 `-m <model>` wird IMMER explizit übergeben:
Codex' eigenes Standardmodell ist extrem teuer und darf nie greifen. Lehnt Codex
das Modell ab, ist das ein Fehler — kein Wiederholen ohne `-m`.

#1852: `fast=True` fordert die Codex-Schnellstufe an (exec: `-c service_tier="fast"`,
app-server: `serviceTier: "priority"`); sie verbraucht mehr Abo-Kontingent.
"""
import atexit
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time

logger = logging.getLogger(__name__)

# Alles, was Codex Werkzeuge oder Zugriff nach außen gäbe, wird abgeschaltet.
CODEX_DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "code_mode_host", "apps", "plugins", "remote_plugin",
    "multi_agent", "browser_use", "browser_use_external", "in_app_browser", "computer_use",
    "view_image", "image_generation", "hooks", "skill_search", "tool_suggest", "goals",
    "sleep_tool", "memories",
)

# #1856: Isolierter app-server-Thread — ersetzt Codex' Standard-Agentenprompt (~40 KB)
# und die eingebauten Werkzeugdefinitionen durch zwei kurze Texte.
ISOLATED_BASE_INSTRUCTIONS = (
    "You are a text-only dictionary backend. You have no tools and no workspace. "
    "Answer the user's message directly, exactly in the format it asks for.")
ISOLATED_DEVELOPER_INSTRUCTIONS = "Output only the requested answer, nothing else."

_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PROD_BIN = "/opt/node26/bin/codex"


class CodexError(Exception):
    pass


def codex_bin() -> str | None:
    env = os.environ.get("CODEX_BIN")
    if env and os.path.exists(env):
        return env
    found = shutil.which("codex")
    if found:
        return found
    if os.path.exists(_PROD_BIN):
        return _PROD_BIN
    return None


def _env(bin_path: str) -> dict:
    """codex ist ein Node-Skript; `node` liegt neben ihm."""
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(bin_path) + os.pathsep + env.get("PATH", "")
    return env


def build_args(bin_path: str, cwd: str, out_file: str, model: str, effort: str,
               service_tier: str | None = None) -> list:
    if not model or not _SAFE_RE.match(model):
        raise ValueError(f"invalid codex model: {model!r}")
    if not effort or not _SAFE_RE.match(effort):
        raise ValueError(f"invalid codex effort: {effort!r}")
    if service_tier and not _SAFE_RE.match(service_tier):
        raise ValueError(f"invalid codex service tier: {service_tier!r}")
    args = [bin_path, "exec"]
    for f in CODEX_DISABLED_FEATURES:
        args += ["--disable", f]
    args += [
        "--sandbox", "read-only",
        "--ignore-user-config",
        "--ignore-rules",
        "--ephemeral",
        "--skip-git-repo-check",
        "--color", "never",
        "--json",
        "-C", cwd,
        "-o", out_file,
        "-m", model,
        "-c", f'model_reasoning_effort="{effort}"',
    ]
    if service_tier:
        args += ["-c", f'service_tier="{service_tier}"']
    args.append("-")
    return args


def parse_usage(stdout: str | None) -> dict:
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "turn.completed" and isinstance(ev.get("usage"), dict):
            u = ev["usage"]
            return {k: int(u.get(k) or 0)
                    for k in ("input_tokens", "cached_input_tokens", "output_tokens")}
    return {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for p in content:
            if isinstance(p, str):
                out.append(p)
            elif isinstance(p, dict) and isinstance(p.get("text"), str):
                out.append(p["text"])
        return "\n".join(out)
    return str(content or "")


def _build_prompt(messages: list) -> str:
    parts = []
    for m in messages:
        role = m.get("role", "user")
        text = _content_text(m.get("content", ""))
        if role == "system":
            parts.append(f"<SYSTEM>\n{text}\n</SYSTEM>")
        elif role == "assistant":
            parts.append(f"[assistant]\n{text}")
        else:
            parts.append(text)
    return "Du hast keine Werkzeuge. Antworte direkt.\n\n" + "\n\n".join(parts)


def complete(model: str, messages: list, thinking: bool = False,
             timeout: float = 300, fast: bool = False,
             effort: str | None = None) -> tuple[str, dict]:
    bin_path = codex_bin()
    if not bin_path:
        raise CodexError("codex CLI not found")
    effort = effort or ("medium" if thinking else "low")
    prompt = _build_prompt(messages)
    with tempfile.TemporaryDirectory(prefix="bbm-codex-") as cwd:
        out_file = os.path.join(cwd, "answer.txt")
        args = build_args(bin_path, cwd, out_file, model, effort,
                          service_tier="fast" if fast else None)
        try:
            proc = subprocess.run(args, input=prompt, cwd=cwd, capture_output=True,
                                  text=True, timeout=timeout, env=_env(bin_path))
        except subprocess.TimeoutExpired:
            raise CodexError(f"codex timed out after {timeout:.0f}s")
        except OSError as e:
            raise CodexError(f"codex could not start: {e}")
        if proc.returncode != 0:
            raise CodexError(f"codex exit {proc.returncode}: {(proc.stderr or '')[-400:]}")
        try:
            with open(out_file, encoding="utf-8") as fh:
                text = fh.read().strip()
        except OSError:
            text = ""
        if not text:
            raise CodexError(f"codex returned no text: {(proc.stderr or '')[-400:]}")
        return text, parse_usage(proc.stdout)


def build_app_server_args(bin_path: str) -> list:
    """`codex app-server` (stdio JSON-RPC). Das Modell wird in `thread/start`
    übergeben (🔴 immer explizit). app-server kennt kein --ignore-user-config,
    darum werden MCP-Server des Nutzers per -c geleert."""
    args = [bin_path, "app-server"]
    for f in CODEX_DISABLED_FEATURES:
        args += ["--disable", f]
    args += ["-c", "mcp_servers={}"]
    return args


_EOF = object()


def _send(proc, obj: dict) -> None:
    try:
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()
    except (OSError, ValueError) as e:
        raise CodexError(f"codex stdin write failed: {e}")


# --- app-server-Sitzungen (#1882) ------------------------------------------
# thread/start löst bei Codex erst den WebSocket-Aufbau, die Anmeldung und das
# Vorwärmen aus. Darum lässt sich eine Sitzung vorab starten und bereithalten.

_monotonic = time.monotonic  # in Tests patchbar
_sleep = time.sleep


class _Session:
    """Ein `codex app-server`-Prozess mit Leser-Queue und eigenem Arbeitsverzeichnis."""

    def __init__(self, proc, q, tmp):
        self.proc, self.q, self.tmp = proc, q, tmp

    def alive(self) -> bool:
        return self.proc.poll() is None


def _spawn(bin_path: str) -> _Session:
    args = build_app_server_args(bin_path)
    tmp = tempfile.TemporaryDirectory(prefix="bbm-codex-")
    try:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                cwd=tmp.name, env=_env(bin_path))
    except OSError as e:
        tmp.cleanup()
        raise CodexError(f"codex could not start: {e}")
    q: queue.Queue = queue.Queue()

    def _reader(stdout=proc.stdout):
        try:
            for line in stdout:
                q.put(line)
        except (OSError, ValueError):
            pass
        q.put(_EOF)

    threading.Thread(target=_reader, daemon=True).start()
    return _Session(proc, q, tmp)


def _next_msg(sess: _Session, deadline: float, timeout_label: float) -> dict:
    """Nächste JSON-RPC-Nachricht. JSON-RPC-Fehlerantworten gehen an den Aufrufer."""
    while True:
        remaining = deadline - _monotonic()
        if remaining <= 0:
            raise CodexError(f"codex timed out after {timeout_label:.0f}s")
        try:
            line = sess.q.get(timeout=remaining)
        except queue.Empty:
            raise CodexError(f"codex timed out after {timeout_label:.0f}s")
        if line is _EOF:
            raise CodexError("codex exited before the turn completed")
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        if "id" in msg and "method" in msg:
            raise CodexError(f"codex server request refused: {msg.get('method')}")
        return msg


def _error_detail(msg: dict):
    err = msg["error"]
    return err.get("message") if isinstance(err, dict) else err


def _open_thread(sess: _Session, model: str, isolated: bool, deadline: float,
                 timeout: float) -> str:
    """initialize + thread/start; liefert die Thread-ID."""
    proc = sess.proc
    init_params: dict = {"clientInfo": {"name": "biangbiangmian3000", "version": "1"}}
    if isolated:
        init_params["capabilities"] = {"experimentalApi": True}
    _send(proc, {"id": 1, "method": "initialize", "params": init_params})

    def _start_thread_normal():
        _send(proc, {"id": 2, "method": "thread/start", "params": {
            "model": model, "ephemeral": True, "sandbox": "read-only",
            "approvalPolicy": "never", "cwd": sess.tmp.name}})

    while True:
        msg = _next_msg(sess, deadline, timeout)
        if msg.get("method") is not None:
            continue  # notification
        rid = msg.get("id")
        if "error" in msg:
            detail = _error_detail(msg)
            if rid == 20:
                logger.warning("codex isolated thread/start refused (%s) — retrying without isolation", detail)
                _start_thread_normal()
                continue
            raise CodexError(f"codex JSON-RPC error: {detail}")
        if rid == 1:
            _send(proc, {"method": "initialized"})
            if isolated:
                _send(proc, {"id": 20, "method": "thread/start", "params": {
                    "model": model, "ephemeral": True, "approvalPolicy": "never",
                    "sandbox": "read-only",
                    "baseInstructions": ISOLATED_BASE_INSTRUCTIONS,
                    "developerInstructions": ISOLATED_DEVELOPER_INSTRUCTIONS,
                    "isolatedDynamicTools": True, "environments": []}})
            else:
                _start_thread_normal()
        elif rid in (2, 20):
            tid = ((msg.get("result") or {}).get("thread") or {}).get("id")
            if not tid:
                raise CodexError("codex thread/start returned no thread id")
            return tid


def _close(sess: _Session) -> None:
    proc = sess.proc
    try:
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass
    try:
        sess.tmp.cleanup()
    except OSError:
        pass


# --- Vorgestartete Reserve fürs Wörterbuch (#1882) --------------------------

SPARE_REFRESH_SECS = 240      # untätige Reserve danach ersetzen (WebSocket wird gekappt)
KEEP_WARM_SECS = 3600         # nur so lange nach letzter Nutzung/Aufwärmen bereithalten
WARM_TIMEOUT_SECS = 60
KEEPER_INTERVAL_SECS = 30

_lock = threading.Lock()
_spares: dict[str, tuple[_Session, str, float]] = {}  # model -> (Sitzung, Thread-ID, erstellt)
_warming: set[str] = set()
_keep_until: dict[str, float] = {}
_keeper_running = False


def prewarm(model: str) -> None:
    """Hält für `model` eine Reserve bereit (im Hintergrund). Wirft nie."""
    global _keeper_running
    try:
        if not model or not _SAFE_RE.match(model):
            return
        with _lock:
            _keep_until[model] = _monotonic() + KEEP_WARM_SECS
            if not _keeper_running:
                threading.Thread(target=_keeper, name="codex-warm-keeper", daemon=True).start()
                _keeper_running = True
        _ensure_spare(model)
    except Exception:  # noqa: BLE001 — Vorwärmen darf keine Anfrage stören
        logger.exception("codex prewarm could not be started")


def _ensure_spare(model: str) -> None:
    with _lock:
        if model in _warming:
            return
        spare = _spares.get(model)
        if spare and spare[0].alive() and _monotonic() - spare[2] < SPARE_REFRESH_SECS:
            return
        _warming.add(model)
    try:
        threading.Thread(target=_warm, args=(model,), daemon=True).start()
    except RuntimeError:
        with _lock:
            _warming.discard(model)
        raise


def _warm(model: str) -> None:
    sess = None
    try:
        bin_path = codex_bin()
        if not bin_path:
            return
        sess = _spawn(bin_path)
        tid = _open_thread(sess, model, True, _monotonic() + WARM_TIMEOUT_SECS, WARM_TIMEOUT_SECS)
        with _lock:
            now = _monotonic()
            if _keep_until.get(model, 0) > now:
                old = _spares.get(model)
                _spares[model] = (sess, tid, now)
                stale = old[0] if old else None
            else:
                stale = sess
        if stale is not None:
            _close(stale)
    except Exception as e:  # noqa: BLE001 — best effort, die Anfrage startet sonst selbst
        logger.warning("codex prewarm failed: %s", e)
        if sess is not None:
            _close(sess)
    finally:
        with _lock:
            _warming.discard(model)


def _take_spare(model: str) -> "tuple[_Session, str] | None":
    with _lock:
        spare = _spares.pop(model, None)
    if spare is None:
        return None
    sess, tid, _created = spare
    if not sess.alive():
        _close(sess)
        return None
    return sess, tid


def _keeper() -> None:
    """Erneuert Reserven und räumt sie nach KEEP_WARM_SECS ohne Nutzung ab."""
    global _keeper_running
    while True:
        _sleep(KEEPER_INTERVAL_SECS)
        expired, refresh = [], []
        with _lock:
            now = _monotonic()
            for model, until in list(_keep_until.items()):
                if until <= now:
                    del _keep_until[model]
                    spare = _spares.pop(model, None)
                    if spare:
                        expired.append(spare[0])
                else:
                    refresh.append(model)
            done = not _keep_until
            if done:
                _keeper_running = False
        for sess in expired:
            _close(sess)
        if done:
            return
        for model in refresh:
            try:
                _ensure_spare(model)
            except Exception:  # noqa: BLE001 — der Wächter muss weiterlaufen
                logger.exception("codex spare refresh failed")


def shutdown_spares() -> None:
    with _lock:
        sessions = [s[0] for s in _spares.values()]
        _spares.clear()
        _keep_until.clear()
    for sess in sessions:
        _close(sess)


atexit.register(shutdown_spares)


def stream(model: str, messages: list, thinking: bool = False, timeout: float = 300,
           usage_out: dict | None = None, on_rate_limits=None,
           fast: bool = False, effort: str | None = None, isolated: bool = False):
    """Echtes Streaming über `codex app-server`: yieldet Text-Deltas.

    `fast` (#1852): Codex-Schnellstufe (`serviceTier: "priority"` im turn/start,
    verbraucht mehr Abo-Kontingent); `effort` überschreibt die Reasoning-Stufe.
    `isolated` (#1856): isolierter Thread ohne Agentenprompt/Werkzeuge (experimentelle
    API); lehnt codex ihn ab, folgt im selben Prozess ein normales thread/start.

    Wirft CodexError bei jedem Fehler (auch leere Antwort). Beim Abbruch durch
    den Konsumenten wird der Prozess aufgeräumt.

    `on_rate_limits(params)` (T66) wird für jede Benachrichtigung
    `account/rateLimits/updated` aufgerufen; ein Fehler darin bricht den Stream
    nicht ab (wird protokolliert)."""
    if not model or not _SAFE_RE.match(model):
        raise ValueError(f"invalid codex model: {model!r}")
    effort = effort or ("medium" if thinking else "low")
    if not _SAFE_RE.match(effort):
        raise ValueError(f"invalid codex effort: {effort!r}")
    prompt = _build_prompt(messages)
    deadline = _monotonic() + timeout
    # #1882: nur isolierte (Wörterbuch-)Aufrufe nutzen die Reserve.
    spare = _take_spare(model) if isolated else None
    sess, tid = spare if spare else (None, None)

    def _fresh() -> "tuple[_Session, str]":
        nonlocal sess
        bin_path = codex_bin()
        if not bin_path:
            raise CodexError("codex CLI not found")
        sess = _spawn(bin_path)  # sofort merken, damit finally auch bei Fehlern schließt
        return sess, _open_thread(sess, model, isolated, deadline, timeout)

    def _run_turn(sess: _Session, tid: str):
        # serviceTier immer senden: null = Standardstufe, auch wenn die config.toml
        # des Server-Nutzers service_tier="fast" setzt (#1882).
        _send(sess.proc, {"id": 3, "method": "turn/start", "params": {
            "threadId": tid, "input": [{"type": "text", "text": prompt}],
            "effort": effort, "serviceTier": "priority" if fast else None}})

        deltas = 0
        last_usage: dict = {}
        while True:
            msg = _next_msg(sess, deadline, timeout)
            method = msg.get("method")
            if method is None:
                if "error" in msg:
                    raise CodexError(f"codex JSON-RPC error: {_error_detail(msg)}")
                continue
            params = msg.get("params") or {}
            if method == "item/agentMessage/delta":
                d = params.get("delta")
                if isinstance(d, str) and d:
                    deltas += 1
                    yield d
            elif method == "thread/tokenUsage/updated":
                last = (params.get("tokenUsage") or {}).get("last")
                if isinstance(last, dict):
                    last_usage = last
            elif method == "account/rateLimits/updated":
                if on_rate_limits is not None:
                    try:
                        on_rate_limits(params)
                    except Exception:  # noqa: BLE001 - never break the answer stream
                        logger.exception("on_rate_limits callback failed")
            elif method == "error":
                err = params.get("error") or {}
                if not params.get("willRetry"):
                    raise CodexError(f"codex error: {err.get('message') if isinstance(err, dict) else err}")
            elif method == "turn/completed":
                turn = params.get("turn") or {}
                if turn.get("status") != "completed":
                    e = turn.get("error")
                    detail = e.get("message") if isinstance(e, dict) else e
                    raise CodexError(f"codex turn {turn.get('status')}: {detail}")
                break
        if deltas == 0:
            raise CodexError("codex returned no text")
        if usage_out is not None:
            usage_out.update({
                "input_tokens": int(last_usage.get("inputTokens") or 0),
                "cached_input_tokens": int(last_usage.get("cachedInputTokens") or 0),
                "output_tokens": int(last_usage.get("outputTokens") or 0),
            })

    try:
        if sess is None:
            sess, tid = _fresh()
        yielded = False
        try:
            for d in _run_turn(sess, tid):
                yielded = True
                yield d
        except CodexError as e:
            # Kaputte Reserve (toter WebSocket, abgelaufene Anmeldung): genau ein neuer
            # Versuch. Nach dem ersten Delta nie — sonst würden zwei Antworten verklebt.
            if not spare or yielded:
                raise
            logger.warning("codex spare failed before first delta (%s) — retrying with a fresh process", e)
            _close(sess)
            sess = None
            sess, tid = _fresh()
            yield from _run_turn(sess, tid)
    finally:
        if sess is not None:
            _close(sess)
        if isolated:
            prewarm(model)  # Fenster offen halten + Reserve nachfüllen; wirft nie


def read_rate_limits(timeout: float = 20) -> dict:
    """Aktueller Stand des Abo-Fensters über `account/rateLimits/read` (T66):
    `{"rateLimits": {"primary": {"usedPercent", "windowDurationMins", "resetsAt"}, ...}}`.

    Gleiche Start-Folge wie stream() (app-server, initialize, initialized).
    Wirft CodexError bei jedem Fehler; der Aufrufer ignoriert das (nur Log)."""
    bin_path = codex_bin()
    if not bin_path:
        raise CodexError("codex CLI not found")
    args = build_app_server_args(bin_path)
    deadline = time.monotonic() + timeout
    tmp = tempfile.TemporaryDirectory(prefix="bbm-codex-")
    proc = None
    try:
        try:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                    cwd=tmp.name, env=_env(bin_path))
        except OSError as e:
            raise CodexError(f"codex could not start: {e}")
        q: queue.Queue = queue.Queue()

        def _reader(stdout=proc.stdout):
            try:
                for line in stdout:
                    q.put(line)
            except (OSError, ValueError):
                pass
            q.put(_EOF)

        threading.Thread(target=_reader, daemon=True).start()
        _send(proc, {"id": 1, "method": "initialize",
                     "params": {"clientInfo": {"name": "biangbiangmian3000", "version": "1"}}})
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CodexError(f"codex timed out after {timeout:.0f}s")
            try:
                line = q.get(timeout=remaining)
            except queue.Empty:
                raise CodexError(f"codex timed out after {timeout:.0f}s")
            if line is _EOF:
                raise CodexError("codex exited before the rate limits were read")
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "id" in msg and "method" in msg:
                raise CodexError(f"codex server request refused: {msg.get('method')}")
            if "error" in msg and "method" not in msg:
                err = msg["error"]
                detail = err.get("message") if isinstance(err, dict) else err
                raise CodexError(f"codex JSON-RPC error: {detail}")
            if msg.get("method") is not None:
                continue  # notification
            rid = msg.get("id")
            if rid == 1:
                _send(proc, {"method": "initialized"})
                _send(proc, {"id": 2, "method": "account/rateLimits/read", "params": None})
            elif rid == 2:
                result = msg.get("result")
                if not isinstance(result, dict) or not isinstance(result.get("rateLimits"), dict):
                    raise CodexError("codex rate-limit answer without rateLimits")
                return result
    finally:
        if proc is not None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        try:
            tmp.cleanup()
        except OSError:
            pass


def login_status() -> dict:
    bin_path = codex_bin()
    if not bin_path:
        return {"installed": False, "logged_in": False, "detail": "codex CLI not found"}
    try:
        proc = subprocess.run([bin_path, "login", "status"], capture_output=True, text=True,
                              timeout=15, env=_env(bin_path))
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"installed": True, "logged_in": False, "detail": str(e)}
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    first = out.splitlines()[0].strip() if out else ""
    return {"installed": True, "logged_in": proc.returncode == 0, "detail": first}
