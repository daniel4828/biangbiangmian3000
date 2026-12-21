"""Matrix bridge to the owner's Postbote chat (T66, D14).

Members ask for more of the owner's Codex share ("Ask Daniel for more"); the
request is posted into a private Matrix room, the owner answers "ok" / "nein"
(or replies to the request message) and the answer is turned into a decision
via codex_quota.decide_request. Everything here is a no-op when not configured;
the owner can always decide in the app instead.

Environment variables (documented here, mirrored in docs/architecture/config.md):
  BBM_MATRIX_TOKEN   access token of the bot user @bbm (written to .env by the one-off deploy/bbm-chat-einrichten.sh, run 2026-12-21 and deleted)
  BBM_MATRIX_ROOM    room id of the private chat "BBM"
  BBM_MATRIX_URL     Synapse base URL (default http://127.0.0.1:8008)
  BBM_MATRIX_DANIEL  Matrix id whose messages count as decisions (default @daniel:danielschreiber.eu)

Control database only (accounts.db): the poll loop needs no learning account,
so it is a plain daemon thread (allow-listed in tests/test_no_raw_threads.py).
Learning content never appears in logs or Matrix messages.
"""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

POLL_SECONDS = 60
MARKER_KEY = "matrix_since_ts"

APPROVE_WORDS = {"ok", "okay", "ja", "yes"}
DENY_WORDS = {"nein", "no", "nö", "noe"}
_TRIM = ".,;:!?"

_loop_lock = threading.Lock()
_loop_thread = None


class MatrixError(Exception):
    """Matrix request failed (HTTP error or network problem)."""


# ---------------------------------------------------------------- config

def _token() -> str:
    return os.environ.get("BBM_MATRIX_TOKEN", "").strip()


def _room() -> str:
    return os.environ.get("BBM_MATRIX_ROOM", "").strip()


def _base_url() -> str:
    return os.environ.get("BBM_MATRIX_URL", "http://127.0.0.1:8008").strip().rstrip("/")


def _daniel() -> str:
    return os.environ.get("BBM_MATRIX_DANIEL", "@daniel:danielschreiber.eu").strip()


def configured() -> bool:
    return bool(_token() and _room())


def _env_pct(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


# ---------------------------------------------------------------- HTTP

def _matrix(method: str, path: str, body: dict | None = None) -> dict:
    """One Matrix client-API call; returns the decoded JSON. Tests monkeypatch this."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        _base_url() + path, method=method, data=data,
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise MatrixError(f"Matrix {method} {path.split('?')[0]}: HTTP {e.code}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise MatrixError(f"Matrix {method} {path.split('?')[0]}: {type(e).__name__}") from e


def _room_path(suffix: str) -> str:
    return f"/_matrix/client/v3/rooms/{urllib.parse.quote(_room(), safe='')}{suffix}"


def _send_text(txn_id: str, text: str) -> str | None:
    """Send a text message with a deterministic transaction id; event id or None."""
    res = _matrix("PUT", _room_path(f"/send/m.room.message/{urllib.parse.quote(txn_id, safe='')}"),
                  {"msgtype": "m.text", "body": text})
    return (res or {}).get("event_id")


# ---------------------------------------------------------------- texts

def _fmt_pct(value) -> str:
    """12.0 -> '12', 10.44 -> '10,4' (German comma, at most one decimal)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    if abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    return f"{v:.1f}".replace(".", ",")


def _name(entry: dict) -> str:
    return (entry.get("display_name") or entry.get("username") or "?").strip()


def request_text(req: dict, account: dict) -> str:
    share = req.get("share_at_request") or 0
    allowed = req.get("allowed_pct")
    if allowed is None:
        allowed = _env_pct("MEMBER_CODEX_DAILY_PCT", 10)
    grant = req.get("grant_pct")
    if not grant:
        grant = _env_pct("MEMBER_CODEX_GRANT_PCT", 10)
    # the share is always shown with one decimal ("10,4 %"); allowed/grant are whole numbers
    share_txt = f"{float(share):.1f}".replace(".", ",")
    return (f"🔑 {_name(account)} möchte mehr KI für heute "
            f"(verbraucht: {share_txt} % des 5-h-Fensters, erlaubt {_fmt_pct(allowed)} %). "
            f"Antworte mit „ok“ (+{_fmt_pct(grant)} %) oder „nein“.")


def confirmation_text(name: str, status: str, grant_pct) -> str:
    if status == "approved":
        return f"✅ {name}: +{_fmt_pct(grant_pct)} % für heute."
    return f"❌ {name}: abgelehnt."


def clarification_text(names: list[str]) -> str:
    return f"Mehrere Anfragen offen: {', '.join(names)}. Antworte mit „ok <name>“."


def quota_txn(request_id) -> str:
    return f"bbm-quota-{request_id}"


def decision_txn(request_id, status: str) -> str:
    return f"bbm-decision-{request_id}-{status}"


def ask_txn(event_id: str) -> str:
    return f"bbm-ask-{event_id}"


# ---------------------------------------------------------------- sending

def send_quota_request(req: dict, account: dict) -> str | None:
    """Post the request into the chat. Returns the Matrix event id, None when not
    configured or on any failure (never raises)."""
    if not configured():
        return None
    try:
        return _send_text(quota_txn(req["id"]), request_text(req, account))
    except Exception as e:  # noqa: BLE001 - must never break the request route
        logger.warning("matrix_bridge: sending quota request failed: %s", e)
        return None


# ---------------------------------------------------------------- parsing

def _strip_quotes(body: str) -> str:
    """Remove Matrix reply fallbacks: lines starting with '>' (the quoted original)."""
    lines = [ln for ln in (body or "").splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def parse_message(content: dict) -> tuple[str, str, str | None] | None:
    """Parse the content of a room message.

    Returns (verdict, name, reply_to_event_id) with verdict 'approved' | 'denied'
    and name possibly '', or None when the message is no decision.
    """
    if not isinstance(content, dict):
        return None
    text = _strip_quotes(content.get("body") or "")
    if not text:
        return None
    parts = text.split()
    first = parts[0].strip(_TRIM).lower()
    if first.startswith("👍"):
        verdict = "approved"
    elif first.startswith("👎"):
        verdict = "denied"
    elif first in APPROVE_WORDS:
        verdict = "approved"
    elif first in DENY_WORDS:
        verdict = "denied"
    else:
        return None
    name = " ".join(parts[1:]).strip().strip(_TRIM).strip()
    if name.startswith("@"):
        name = name[1:]
    reply_to = None
    rel = content.get("m.relates_to")
    if isinstance(rel, dict):
        irt = rel.get("m.in_reply_to")
        if isinstance(irt, dict):
            reply_to = irt.get("event_id")
    return verdict, name.lower(), reply_to


def resolve_request(pending: list[dict], name: str, reply_to: str | None):
    """Pick the request a decision refers to.

    Returns ('ok', request) | ('none', None) | ('ambiguous', None).
    """
    if reply_to:
        for r in pending:
            if r.get("matrix_event_id") and r["matrix_event_id"] == reply_to:
                return "ok", r
        # A reply to something that is no open request (decided, expired, other
        # message): never fall back to name / single-pending, that could decide
        # the wrong person.
        return "none", None
    if name:
        hits = [r for r in pending
                if name in ((r.get("username") or "").lower(), (r.get("display_name") or "").lower())]
        if len(hits) == 1:
            return "ok", hits[0]
        return ("ambiguous", None) if pending else ("none", None)
    if len(pending) == 1:
        return "ok", pending[0]
    if not pending:
        return "none", None
    return "ambiguous", None


# ---------------------------------------------------------------- control DB / quota access

def _get_marker() -> int | None:
    from database import accounts as accounts_db
    raw = accounts_db.get_control_setting(MARKER_KEY)
    try:
        return int(raw) if raw not in (None, "") else None
    except ValueError:
        return None


def _set_marker(ts: int) -> None:
    from database import accounts as accounts_db
    accounts_db.set_control_setting(MARKER_KEY, str(int(ts)))


def _pending_requests() -> list[dict]:
    import codex_quota
    return [r for r in codex_quota.pending_requests_today() if r.get("status", "pending") == "pending"]


def _default_decide(request_id: str, status: str):
    import codex_quota
    return codex_quota.decide_request(request_id, status, "matrix")


# ---------------------------------------------------------------- polling

def _handle_message(event: dict, decide) -> int:
    """Handle one message of the owner; returns 1 if a decision was made."""
    parsed = parse_message(event.get("content") or {})
    if parsed is None:
        return 0
    verdict, name, reply_to = parsed
    pending = _pending_requests()
    kind, req = resolve_request(pending, name, reply_to)
    if kind == "none":
        if reply_to:
            _send_text(ask_txn(event.get("event_id", "")), "Diese Anfrage ist nicht mehr offen.")
        return 0
    if kind == "ambiguous":
        _send_text(ask_txn(event.get("event_id", "")), clarification_text([_name(r) for r in pending]))
        return 0
    result = decide(req["id"], verdict)
    grant = (result or {}).get("grant_pct") if isinstance(result, dict) else None
    if not grant:
        grant = req.get("grant_pct") or _env_pct("MEMBER_CODEX_GRANT_PCT", 10)
    _send_text(decision_txn(req["id"], verdict), confirmation_text(_name(req), verdict, grant))
    return 1


def poll_once(decide=None) -> int:
    """Read the recent chat and act on new messages of the owner. Returns the number of decisions."""
    if not configured():
        return 0
    decide = decide or _default_decide
    data = _matrix("GET", _room_path("/messages?dir=b&limit=50"))
    events = [e for e in (data or {}).get("chunk", []) if isinstance(e, dict)
              and e.get("type") == "m.room.message" and isinstance(e.get("origin_server_ts"), int)]
    marker = _get_marker()
    if marker is None:
        # first run: never act on old history
        _set_marker(max((e["origin_server_ts"] for e in events), default=int(time.time() * 1000)))
        return 0
    new = sorted((e for e in events if e["origin_server_ts"] > marker),
                 key=lambda e: e["origin_server_ts"])
    handled = 0
    daniel = _daniel()
    for event in new:
        if event.get("sender") == daniel:
            try:
                handled += _handle_message(event, decide)
            except Exception as e:  # noqa: BLE001 - a bad message must not block the ones after it
                logger.warning("matrix_bridge: handling a message failed: %s: %s", type(e).__name__, e)
        _set_marker(event["origin_server_ts"])
    return handled


# ---------------------------------------------------------------- loop

def _loop() -> None:
    while True:
        try:
            poll_once()
        except Exception as e:  # noqa: BLE001 - the loop must survive anything
            logger.warning("matrix_bridge: poll failed: %s: %s", type(e).__name__, e)
        time.sleep(POLL_SECONDS)


def start_loop() -> bool:
    """Start the poll thread once (idempotent). False if not configured or already running."""
    global _loop_thread
    if not configured():
        return False
    with _loop_lock:
        if _loop_thread is not None and _loop_thread.is_alive():
            return False
        # control DB only, no learning account: a plain daemon thread is correct here
        _loop_thread = threading.Thread(target=_loop, name="matrix-bridge", daemon=True)
        _loop_thread.start()
    return True
