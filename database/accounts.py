"""Control database (data/accounts.db): accounts, invitations, sessions,
recovery links, audit trail, login-attempt counters and OAuth data (#1864).

All SQL for the control database lives here. Business rules (hashing, token
generation, password policy, workflows) live in auth.py.

Conventions:
- All times are UTC epoch seconds (INTEGER).
- Only hashes of tokens are stored; functions never return a token hash.
- Row-returning functions return plain dicts. Account dicts never contain
  password_hash (use get_account_for_login / get_password_hash for that).
- This module is NOT star-imported by database/__init__.py. Use
  `from database import accounts`.
"""
import hmac
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

ACCOUNTS_DB_PATH = os.environ.get("ACCOUNTS_DB", "data/accounts.db")

# 2 (T66): control_settings, codex_usage, quota_requests.
# 3 (#1864): oauth_clients, oauth_codes, oauth_grants, oauth_tokens.
# The schema script is idempotent (CREATE ... IF NOT EXISTS), so an existing
# older file is simply run through it again and bumped.
SCHEMA_VERSION = 3

_MESSAGES = {
    "invalid_credentials": "Wrong username or password.",
    "account_disabled": "This account is disabled.",
    "too_many_attempts": "Too many failed attempts. Try again later.",
    "invitation_invalid": "This invitation is not valid.",
    "invitation_expired": "This invitation has expired.",
    "invitation_used": "This invitation has already been used.",
    "recovery_invalid": "This recovery link is not valid or has expired.",
    "username_taken": "This username is already taken.",
    "weak_password": "This password is not acceptable.",
    "invalid_username": "This username is not acceptable.",
    "last_admin": "The last active administrator cannot be disabled or demoted.",
    "owner_protected": "The owner account is protected.",
    "invalid_grant": "This authorization is not valid any more.",
}

PURGE_AFTER = 30 * 86400
# OAuth (#1864): registration is open, so never-used clients are limited.
MAX_UNUSED_OAUTH_CLIENTS = 500
# A used refresh token may be sent again this long (the response was lost).
REFRESH_GRACE = 60


class AuthError(Exception):
    """Domain error with a stable machine-readable `code`."""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.message = message or _MESSAGES.get(code, code)
        super().__init__(self.message)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    username_key TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    is_owner INTEGER NOT NULL DEFAULT 0,
    db_path TEXT NOT NULL UNIQUE,
    files_root TEXT NOT NULL,
    disabled_at INTEGER,
    created_at INTEGER NOT NULL,
    password_changed_at INTEGER NOT NULL,
    last_login_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_one_owner
    ON accounts(is_owner) WHERE is_owner = 1;

CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    accepted_at INTEGER,
    accepted_by TEXT,
    revoked_at INTEGER
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked_at INTEGER,
    user_agent TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sessions_account ON sessions(account_id);

CREATE TABLE IF NOT EXISTS recovery_tokens (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_by TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    actor_id TEXT,
    action TEXT NOT NULL,
    target_id TEXT,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS login_attempts (
    key TEXT NOT NULL,
    at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_attempts_key ON login_attempts(key, at);

CREATE TABLE IF NOT EXISTS control_settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS codex_usage (
    account_id TEXT NOT NULL,
    day TEXT NOT NULL,
    tokens REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, day)
);

CREATE TABLE IF NOT EXISTS quota_requests (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    day TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL,
    decided_at INTEGER,
    decided_by TEXT,
    grant_pct REAL NOT NULL DEFAULT 0,
    share_at_request REAL NOT NULL DEFAULT 0,
    matrix_event_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_quota_requests_day ON quota_requests(day, status);

CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id TEXT PRIMARY KEY,
    client_name TEXT NOT NULL,
    redirect_uris TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    authorized_at INTEGER
);

CREATE TABLE IF NOT EXISTS oauth_codes (
    code_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    redirect_uri TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER,
    grant_id TEXT
);

CREATE TABLE IF NOT EXISTS oauth_grants (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    client_name TEXT NOT NULL,
    redirect_host TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER,
    revoked_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_oauth_grants_account ON oauth_grants(account_id);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    token_hash TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES oauth_grants(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_grant ON oauth_tokens(grant_id);
"""

_PUBLIC_COLS = (
    "id, username, display_name, is_admin, is_owner, db_path, files_root, "
    "disabled_at, created_at, password_changed_at, last_login_at"
)

_ready: set[str] = set()
_ready_lock = threading.Lock()


def _now(now: int | None) -> int:
    return int(time.time()) if now is None else int(now)


# ---------------------------------------------------------------------------
# Connection handling
# ---------------------------------------------------------------------------

def init_accounts_db() -> None:
    """Create the file, directory and tables idempotently; chmod 0600."""
    path = ACCOUNTS_DB_PATH
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"accounts database schema version {version} is newer than "
                f"supported version {SCHEMA_VERSION}"
            )
        if version < SCHEMA_VERSION:
            conn.executescript(_SCHEMA)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    finally:
        conn.close()
    os.chmod(path, 0o600)


def connect() -> sqlite3.Connection:
    """Open a connection (creating the database on first use). Caller closes."""
    path = ACCOUNTS_DB_PATH
    key = os.path.abspath(path)
    if key not in _ready or not os.path.exists(path):
        with _ready_lock:
            if key not in _ready or not os.path.exists(path):
                init_accounts_db()
                _ready.add(key)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def reader():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction():
    """BEGIN IMMEDIATE ... COMMIT; rolls back on any exception."""
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
    finally:
        conn.close()


def _account(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d.pop("password_hash", None)
    d["is_admin"] = bool(d["is_admin"])
    d["is_owner"] = bool(d["is_owner"])
    return d


def _audit(conn, now, actor_id, action, target_id=None, detail="") -> None:
    conn.execute(
        "INSERT INTO audit_log (at, actor_id, action, target_id, detail) "
        "VALUES (?, ?, ?, ?, ?)",
        (now, actor_id, action, target_id, detail),
    )


def add_audit(*, actor_id, action, target_id=None, detail="", now=None) -> None:
    """Append an audit entry. `detail` must never contain secrets."""
    with transaction() as conn:
        _audit(conn, _now(now), actor_id, action, target_id, detail)


def list_audit(*, limit: int = 100) -> list[dict]:
    with reader() as conn:
        rows = conn.execute(
            "SELECT id, at, actor_id, action, target_id, detail "
            "FROM audit_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------

def _insert_account(conn, *, account_id, username, username_key, display_name,
                    password_hash, is_admin, is_owner, db_path, files_root, now):
    try:
        conn.execute(
            "INSERT INTO accounts (id, username, username_key, display_name, "
            "password_hash, is_admin, is_owner, db_path, files_root, "
            "created_at, password_changed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (account_id, username, username_key, display_name, password_hash,
             int(is_admin), int(is_owner), db_path, files_root, now, now),
        )
    except sqlite3.IntegrityError as e:
        if "username_key" in str(e):
            raise AuthError("username_taken") from e
        raise


def insert_owner(*, account_id, username, username_key, display_name,
                 password_hash, db_path, files_root, now=None) -> dict:
    """Create the single owner account (also admin). RuntimeError if one exists."""
    now = _now(now)
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM accounts WHERE is_owner=1").fetchone():
            raise RuntimeError("an owner account already exists")
        _insert_account(
            conn, account_id=account_id, username=username,
            username_key=username_key, display_name=display_name,
            password_hash=password_hash, is_admin=True, is_owner=True,
            db_path=db_path, files_root=files_root, now=now,
        )
        _audit(conn, now, account_id, "owner_created", account_id)
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(row)


def insert_member(*, account_id, username, username_key, display_name,
                  password_hash, db_path, files_root, created_by, now=None) -> dict:
    """Create a regular account on behalf of an admin (`created_by`)."""
    now = _now(now)
    with transaction() as conn:
        _insert_account(
            conn, account_id=account_id, username=username,
            username_key=username_key, display_name=display_name,
            password_hash=password_hash, is_admin=False, is_owner=False,
            db_path=db_path, files_root=files_root, now=now,
        )
        _audit(conn, now, created_by, "account_created", account_id)
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(row)


def get_account(account_id: str) -> dict | None:
    with reader() as conn:
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(row)


def get_account_by_key(username_key: str) -> dict | None:
    with reader() as conn:
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE username_key=?",
            (username_key,),
        ).fetchone()
    return _account(row)


def get_account_for_login(username_key: str) -> tuple[dict, str] | None:
    """Return (public account, password_hash) or None. Only for password checks."""
    with reader() as conn:
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS}, password_hash FROM accounts "
            "WHERE username_key=?",
            (username_key,),
        ).fetchone()
    if row is None:
        return None
    return _account(row), row["password_hash"]


def get_password_hash(account_id: str) -> str | None:
    with reader() as conn:
        row = conn.execute(
            "SELECT password_hash FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return row["password_hash"] if row else None


def list_accounts() -> list[dict]:
    with reader() as conn:
        rows = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts ORDER BY created_at, id"
        ).fetchall()
    return [_account(r) for r in rows]


def count_active_admins() -> int:
    with reader() as conn:
        return _active_admins(conn)


def _active_admins(conn) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM accounts WHERE is_admin=1 AND disabled_at IS NULL"
    ).fetchone()[0]


def change_password(*, account_id, new_hash, keep_token_hash=None, now=None) -> None:
    now = _now(now)
    with transaction() as conn:
        conn.execute(
            "UPDATE accounts SET password_hash=?, password_changed_at=? WHERE id=?",
            (new_hash, now, account_id),
        )
        _revoke_all(conn, account_id, keep_token_hash, now)
        _revoke_all_oauth(conn, account_id, now)
        _invalidate_recovery(conn, account_id, now)
        _audit(conn, now, account_id, "password_changed", account_id)


def _invalidate_recovery(conn, account_id, now) -> None:
    """Mark every unused recovery link of the account as used."""
    conn.execute(
        "UPDATE recovery_tokens SET used_at=? WHERE account_id=? AND used_at IS NULL",
        (now, account_id),
    )


def complete_login(*, account_id, verified_hash, rehash, session_id, token_hash,
                   user_agent, expires_at, failure_key, now) -> dict:
    """Finish a login atomically after the password was verified outside.

    Inside one transaction: re-check that the account still exists, still has
    the verified password hash and is not disabled; then store the rehash,
    insert the session, set last_login, clear the username failure counter and
    purge old sessions / recovery tokens. Raises invalid_credentials or
    account_disabled if the account changed in between.
    """
    with transaction() as conn:
        row = conn.execute(
            "SELECT password_hash, disabled_at FROM accounts WHERE id=?",
            (account_id,),
        ).fetchone()
        if row is None or row["password_hash"] != verified_hash:
            raise AuthError("invalid_credentials")
        if row["disabled_at"] is not None:
            raise AuthError("account_disabled")
        if rehash:
            conn.execute(
                "UPDATE accounts SET password_hash=? WHERE id=?", (rehash, account_id)
            )
        conn.execute(
            "INSERT INTO sessions (id, token_hash, account_id, created_at, "
            "last_seen_at, expires_at, user_agent) VALUES (?,?,?,?,?,?,?)",
            (session_id, token_hash, account_id, now, now, expires_at,
             (user_agent or "")[:200]),
        )
        conn.execute(
            "UPDATE accounts SET last_login_at=? WHERE id=?", (now, account_id)
        )
        conn.execute("DELETE FROM login_attempts WHERE key=?", (failure_key,))
        cutoff = now - PURGE_AFTER
        conn.execute(
            "DELETE FROM sessions WHERE expires_at<? "
            "OR (revoked_at IS NOT NULL AND revoked_at<?)",
            (cutoff, cutoff),
        )
        conn.execute("DELETE FROM recovery_tokens WHERE expires_at<?", (cutoff,))
        out = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(out)


def set_disabled(*, account_id, disabled: bool, actor_id, now=None) -> dict:
    now = _now(now)
    with transaction() as conn:
        row = conn.execute(
            "SELECT is_admin, is_owner, disabled_at FROM accounts WHERE id=?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise LookupError("account not found")
        if disabled and row["is_owner"]:
            raise AuthError("owner_protected")
        if (disabled and row["is_admin"] and row["disabled_at"] is None
                and _active_admins(conn) <= 1):
            raise AuthError("last_admin")
        if disabled:
            if row["disabled_at"] is None:
                conn.execute(
                    "UPDATE accounts SET disabled_at=? WHERE id=?", (now, account_id)
                )
            _revoke_all(conn, account_id, None, now)
            _revoke_all_oauth(conn, account_id, now)
        else:
            conn.execute(
                "UPDATE accounts SET disabled_at=NULL WHERE id=?", (account_id,)
            )
        _audit(conn, now, actor_id,
               "account_disabled" if disabled else "account_enabled", account_id)
        out = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(out)


def set_admin(*, account_id, is_admin: bool, actor_id, now=None) -> dict:
    now = _now(now)
    with transaction() as conn:
        row = conn.execute(
            "SELECT is_admin, is_owner, disabled_at FROM accounts WHERE id=?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise LookupError("account not found")
        if not is_admin and row["is_owner"]:
            raise AuthError("owner_protected")
        if (not is_admin and row["is_admin"] and row["disabled_at"] is None
                and _active_admins(conn) <= 1):
            raise AuthError("last_admin")
        conn.execute(
            "UPDATE accounts SET is_admin=? WHERE id=?", (int(is_admin), account_id)
        )
        _audit(conn, now, actor_id,
               "admin_granted" if is_admin else "admin_revoked", account_id)
        out = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(out)


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------

def _invitation_public(row) -> dict:
    d = dict(row)
    d.pop("token_hash", None)
    return d


_INV_COLS = ("id, note, created_by, created_at, expires_at, accepted_at, "
             "accepted_by, revoked_at")


def insert_invitation(*, invitation_id, token_hash, note, created_by,
                      expires_at, now=None) -> dict:
    now = _now(now)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO invitations (id, token_hash, note, created_by, "
            "created_at, expires_at) VALUES (?,?,?,?,?,?)",
            (invitation_id, token_hash, note, created_by, now, expires_at),
        )
        _audit(conn, now, created_by, "invitation_created", invitation_id)
        row = conn.execute(
            f"SELECT {_INV_COLS} FROM invitations WHERE id=?", (invitation_id,)
        ).fetchone()
    return _invitation_public(row)


def _check_invitation_row(row, now: int) -> None:
    if row is None or row["revoked_at"] is not None:
        raise AuthError("invitation_invalid")
    if row["accepted_at"] is not None:
        raise AuthError("invitation_used")
    if row["expires_at"] <= now:
        raise AuthError("invitation_expired")


def inspect_invitation(token_hash: str, now: int) -> dict:
    """Return the public invitation or raise invitation_* AuthError."""
    with reader() as conn:
        row = conn.execute(
            f"SELECT {_INV_COLS} FROM invitations WHERE token_hash=?",
            (token_hash,),
        ).fetchone()
    _check_invitation_row(row, now)
    return _invitation_public(row)


def list_invitations() -> list[dict]:
    with reader() as conn:
        rows = conn.execute(
            f"SELECT {_INV_COLS} FROM invitations ORDER BY created_at DESC, id"
        ).fetchall()
    return [_invitation_public(r) for r in rows]


def revoke_invitation(*, invitation_id, actor_id, now=None) -> bool:
    now = _now(now)
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE invitations SET revoked_at=? WHERE id=? "
            "AND revoked_at IS NULL AND accepted_at IS NULL",
            (now, invitation_id),
        )
        if cur.rowcount:
            _audit(conn, now, actor_id, "invitation_revoked", invitation_id)
    return bool(cur.rowcount)


def accept_invitation(*, token_hash, account_id, username, username_key,
                      display_name, password_hash, db_path, files_root,
                      now=None) -> dict:
    """Atomically validate the invitation, create the account, mark it used.

    Any failure (including username_taken) rolls back, so the invitation
    stays usable. BEGIN IMMEDIATE serializes concurrent acceptances.
    """
    now = _now(now)
    with transaction() as conn:
        inv = conn.execute(
            "SELECT id, accepted_at, revoked_at, expires_at FROM invitations "
            "WHERE token_hash=?",
            (token_hash,),
        ).fetchone()
        _check_invitation_row(inv, now)
        _insert_account(
            conn, account_id=account_id, username=username,
            username_key=username_key, display_name=display_name,
            password_hash=password_hash, is_admin=False, is_owner=False,
            db_path=db_path, files_root=files_root, now=now,
        )
        conn.execute(
            "UPDATE invitations SET accepted_at=?, accepted_by=? WHERE id=?",
            (now, account_id, inv["id"]),
        )
        _audit(conn, now, account_id, "invitation_accepted", inv["id"])
        row = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(row)


# ---------------------------------------------------------------------------
# Login throttling
# ---------------------------------------------------------------------------

def count_failures(key: str, since: int) -> int:
    with reader() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE key=? AND at>?",
            (key, since),
        ).fetchone()[0]


def record_failures(keys: list[str], now: int, *, keep_seconds: int = 86400) -> None:
    with transaction() as conn:
        conn.executemany(
            "INSERT INTO login_attempts (key, at) VALUES (?, ?)",
            [(k, now) for k in keys],
        )
        conn.execute("DELETE FROM login_attempts WHERE at<=?", (now - keep_seconds,))


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def get_session_with_account(token_hash: str) -> tuple[dict, dict] | None:
    """Return (session, public account) or None. The session has no token hash."""
    with reader() as conn:
        row = conn.execute(
            "SELECT s.id AS s_id, s.created_at AS s_created, "
            "s.last_seen_at AS s_seen, s.expires_at AS s_expires, "
            "s.revoked_at AS s_revoked, "
            + ", ".join(f"a.{c.strip()}" for c in _PUBLIC_COLS.split(","))
            + " FROM sessions s JOIN accounts a ON a.id = s.account_id "
            "WHERE s.token_hash=?",
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    session = {
        "id": row["s_id"], "created_at": row["s_created"],
        "last_seen_at": row["s_seen"], "expires_at": row["s_expires"],
        "revoked_at": row["s_revoked"],
    }
    return session, _account({c.strip(): row[c.strip()]
                              for c in _PUBLIC_COLS.split(",")})


def touch_session(session_id: str, last_seen_at: int, expires_at: int) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE sessions SET last_seen_at=?, expires_at=? WHERE id=?",
            (last_seen_at, expires_at, session_id),
        )


def revoke_session_by_hash(token_hash: str, now: int) -> bool:
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE token_hash=? "
            "AND revoked_at IS NULL",
            (now, token_hash),
        )
    return bool(cur.rowcount)


def revoke_session(*, account_id, session_id, now) -> bool:
    """Revoke one session, only if it belongs to `account_id`."""
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE id=? AND account_id=? "
            "AND revoked_at IS NULL",
            (now, session_id, account_id),
        )
    return bool(cur.rowcount)


def _revoke_all(conn, account_id, except_hash, now) -> int:
    cur = conn.execute(
        "UPDATE sessions SET revoked_at=? WHERE account_id=? "
        "AND revoked_at IS NULL AND (? IS NULL OR token_hash<>?)",
        (now, account_id, except_hash, except_hash),
    )
    return cur.rowcount


def revoke_all_sessions(*, account_id, except_token_hash=None, now) -> int:
    with transaction() as conn:
        return _revoke_all(conn, account_id, except_token_hash, now)


def list_sessions(*, account_id, current_token_hash=None, now) -> list[dict]:
    with reader() as conn:
        rows = conn.execute(
            "SELECT id, created_at, last_seen_at, expires_at, user_agent, "
            "(token_hash = ?) AS is_current FROM sessions "
            "WHERE account_id=? AND revoked_at IS NULL AND expires_at>? "
            "ORDER BY last_seen_at DESC, id",
            (current_token_hash, account_id, now),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["current"] = bool(d.pop("is_current"))
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------

def insert_recovery(*, recovery_id, token_hash, account_id, created_by,
                    expires_at, now=None) -> None:
    now = _now(now)
    with transaction() as conn:
        target = conn.execute(
            "SELECT is_owner FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
        if target is None:
            raise LookupError("account not found")
        if target["is_owner"]:
            actor = conn.execute(
                "SELECT is_owner FROM accounts WHERE id=?", (created_by,)
            ).fetchone()
            if actor is None or not actor["is_owner"]:
                raise AuthError("owner_protected")
        _invalidate_recovery(conn, account_id, now)
        conn.execute(
            "INSERT INTO recovery_tokens (id, token_hash, account_id, "
            "created_by, created_at, expires_at) VALUES (?,?,?,?,?,?)",
            (recovery_id, token_hash, account_id, created_by, now, expires_at),
        )
        _audit(conn, now, created_by, "recovery_created", account_id)


def peek_recovery_account(token_hash: str, now: int) -> dict:
    """Return the public account for a usable recovery token, else recovery_invalid."""
    with reader() as conn:
        row = conn.execute(
            "SELECT r.expires_at, r.used_at, "
            + ", ".join(f"a.{c.strip()}" for c in _PUBLIC_COLS.split(","))
            + " FROM recovery_tokens r JOIN accounts a ON a.id = r.account_id "
            "WHERE r.token_hash=?",
            (token_hash,),
        ).fetchone()
    if row is None or row["used_at"] is not None or row["expires_at"] <= now:
        raise AuthError("recovery_invalid")
    return _account({c.strip(): row[c.strip()] for c in _PUBLIC_COLS.split(",")})


def consume_recovery(*, token_hash, new_hash, now=None) -> dict:
    """Single-use: set the password, mark the token used, revoke all sessions."""
    now = _now(now)
    with transaction() as conn:
        row = conn.execute(
            "SELECT id, account_id, expires_at, used_at FROM recovery_tokens "
            "WHERE token_hash=?",
            (token_hash,),
        ).fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] <= now:
            raise AuthError("recovery_invalid")
        account_id = row["account_id"]
        conn.execute(
            "UPDATE recovery_tokens SET used_at=? WHERE id=?", (now, row["id"])
        )
        conn.execute(
            "UPDATE accounts SET password_hash=?, password_changed_at=? WHERE id=?",
            (new_hash, now, account_id),
        )
        _revoke_all(conn, account_id, None, now)
        _revoke_all_oauth(conn, account_id, now)
        _invalidate_recovery(conn, account_id, now)
        _audit(conn, now, account_id, "password_reset", account_id)
        out = conn.execute(
            f"SELECT {_PUBLIC_COLS} FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
    return _account(out)


def set_account_paths(account_id: str, *, db_path: str, files_root: str) -> None:
    """Repoint an account at other files. Used only by scripts/restore_set.py on
    the restored copy of accounts.db; raises KeyError for an unknown account."""
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE accounts SET db_path=?, files_root=? WHERE id=?",
            (db_path, files_root, account_id),
        )
        if cur.rowcount != 1:
            raise KeyError(account_id)


# ---------------------------------------------------------------------------
# Control settings (key/value, T66)
# ---------------------------------------------------------------------------

def get_control_setting(key: str, default=None):
    with reader() as conn:
        row = conn.execute(
            "SELECT value FROM control_settings WHERE key=?", (key,)
        ).fetchone()
    if row is None or row["value"] is None:
        return default
    return row["value"]


def set_control_setting(key: str, value: str) -> None:
    with transaction() as conn:
        _set_setting(conn, key, value)


def _set_setting(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO control_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def _add_number(conn, key: str, delta: float) -> float:
    row = conn.execute(
        "SELECT value FROM control_settings WHERE key=?", (key,)
    ).fetchone()
    try:
        current = float(row["value"]) if row is not None and row["value"] is not None else 0.0
    except ValueError:
        current = 0.0  # a corrupt counter restarts at zero
    new = current + float(delta)
    _set_setting(conn, key, repr(new))
    return new


def add_control_number(key: str, delta: float) -> float:
    """Atomically add `delta` to a numeric setting (missing = 0); returns the new value."""
    with transaction() as conn:
        return _add_number(conn, key, delta)


# ---------------------------------------------------------------------------
# Codex usage per account and day (T66)
# ---------------------------------------------------------------------------

def add_codex_tokens(*, account_id: str, day: str, tokens: float,
                     counter_key: str) -> None:
    """One transaction: add weighted tokens to the account's row of `day` and
    to the global calibration counter `counter_key`."""
    with transaction() as conn:
        conn.execute(
            "INSERT INTO codex_usage (account_id, day, tokens) VALUES (?, ?, ?) "
            "ON CONFLICT(account_id, day) DO UPDATE SET tokens = tokens + excluded.tokens",
            (account_id, day, float(tokens)),
        )
        _add_number(conn, counter_key, tokens)


def get_codex_tokens(account_id: str, day: str) -> float:
    with reader() as conn:
        row = conn.execute(
            "SELECT tokens FROM codex_usage WHERE account_id=? AND day=?",
            (account_id, day),
        ).fetchone()
    return float(row["tokens"]) if row else 0.0


# ---------------------------------------------------------------------------
# Quota requests (T66)
# ---------------------------------------------------------------------------

_QR_SELECT = (
    "SELECT q.id, q.account_id, a.username, a.display_name, q.day, q.status, "
    "q.share_at_request, q.grant_pct, q.matrix_event_id, q.created_at, "
    "q.decided_at, q.decided_by "
    "FROM quota_requests q LEFT JOIN accounts a ON a.id = q.account_id "
)


def _qr_row(conn, request_id: str) -> dict | None:
    row = conn.execute(_QR_SELECT + "WHERE q.id=?", (request_id,)).fetchone()
    return dict(row) if row else None


def _expire_before(conn, today: str) -> None:
    conn.execute(
        "UPDATE quota_requests SET status='expired' "
        "WHERE status='pending' AND day<?",
        (today,),
    )


def expire_quota_requests(today: str) -> None:
    """Pending requests of earlier days become 'expired' (lazy cleanup)."""
    with transaction() as conn:
        _expire_before(conn, today)


def create_quota_request(*, request_id: str, account_id: str, day: str,
                         share_at_request: float, now=None) -> tuple[dict, bool]:
    """Create today's request, or return the account's existing pending one of
    `day`. Returns (request, created)."""
    now = _now(now)
    with transaction() as conn:
        _expire_before(conn, day)
        existing = conn.execute(
            _QR_SELECT + "WHERE q.account_id=? AND q.day=? AND q.status='pending' "
            "ORDER BY q.created_at DESC LIMIT 1",
            (account_id, day),
        ).fetchone()
        if existing is not None:
            return dict(existing), False
        conn.execute(
            "INSERT INTO quota_requests (id, account_id, day, status, created_at, "
            "share_at_request) VALUES (?, ?, ?, 'pending', ?, ?)",
            (request_id, account_id, day, now, float(share_at_request)),
        )
        _audit(conn, now, account_id, "quota_requested", account_id, request_id)
        return _qr_row(conn, request_id), True


def get_quota_request(request_id: str) -> dict | None:
    with reader() as conn:
        return _qr_row(conn, request_id)


def list_pending_quota_requests(day: str) -> list[dict]:
    with reader() as conn:
        rows = conn.execute(
            _QR_SELECT + "WHERE q.day=? AND q.status='pending' "
            "ORDER BY q.created_at, q.id",
            (day,),
        ).fetchall()
    return [dict(r) for r in rows]


def count_quota_requests(account_id: str, day: str) -> int:
    """All requests the account created on `day` (any status, expired ones included)."""
    with reader() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM quota_requests WHERE account_id=? AND day=?",
            (account_id, day),
        ).fetchone()
    return int(row[0])


def latest_quota_request(account_id: str, day: str) -> dict | None:
    """The account's newest non-expired request of `day`."""
    with reader() as conn:
        row = conn.execute(
            _QR_SELECT + "WHERE q.account_id=? AND q.day=? AND q.status<>'expired' "
            "ORDER BY q.created_at DESC, q.rowid DESC LIMIT 1",
            (account_id, day),
        ).fetchone()
    return dict(row) if row else None


def sum_quota_grants(account_id: str, day: str) -> float:
    with reader() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(grant_pct), 0) FROM quota_requests "
            "WHERE account_id=? AND day=? AND status='approved'",
            (account_id, day),
        ).fetchone()
    return float(row[0])


def decide_quota_request(*, request_id: str, status: str, decided_by: str,
                         grant_pct: float, today: str, now=None) -> dict | None:
    """Decide a pending request ('approved' | 'denied'). Idempotent: a request
    that is already decided is returned unchanged. None for an unknown request
    and for one that expired (a pending request of an earlier day expires here)."""
    if status not in ("approved", "denied"):
        raise ValueError(f"invalid decision: {status!r}")
    now = _now(now)
    with transaction() as conn:
        row = _qr_row(conn, request_id)
        if row is None:
            return None
        if row["status"] == "pending" and row["day"] < today:
            conn.execute(
                "UPDATE quota_requests SET status='expired' WHERE id=?", (request_id,)
            )
            return None
        if row["status"] == "expired":
            return None
        if row["status"] != "pending":
            return row
        grant = float(grant_pct) if status == "approved" else 0.0
        conn.execute(
            "UPDATE quota_requests SET status=?, decided_at=?, decided_by=?, grant_pct=? "
            "WHERE id=?",
            (status, now, decided_by, grant, request_id),
        )
        _audit(conn, now, decided_by,
               "quota_approved" if status == "approved" else "quota_denied",
               row["account_id"], f"request {request_id}, +{grant:g}%")
        return _qr_row(conn, request_id)


def set_quota_request_event(request_id: str, event_id: str) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE quota_requests SET matrix_event_id=? WHERE id=?",
            (event_id, request_id),
        )


# ---------------------------------------------------------------------------
# OAuth (#1864). Rules live in oauth.py.
# ---------------------------------------------------------------------------

def _oauth_client(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["redirect_uris"] = json.loads(d["redirect_uris"])
    return d


def insert_oauth_client(*, client_id, client_name, redirect_uris: list,
                        now=None) -> dict:
    """Register a client. Never-authorized clients are purged when they are old
    or more than MAX_UNUSED_OAUTH_CLIENTS."""
    now = _now(now)
    with transaction() as conn:
        conn.execute(
            "DELETE FROM oauth_clients WHERE authorized_at IS NULL AND created_at<?",
            (now - PURGE_AFTER,),
        )
        # Drop the oldest unused ones instead of refusing: otherwise anybody could
        # block new connections by registering many clients.
        conn.execute(
            "DELETE FROM oauth_clients WHERE client_id IN ("
            "SELECT client_id FROM oauth_clients WHERE authorized_at IS NULL "
            "ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?)",
            (MAX_UNUSED_OAUTH_CLIENTS - 1,),
        )
        conn.execute(
            "INSERT INTO oauth_clients (client_id, client_name, redirect_uris, "
            "created_at) VALUES (?,?,?,?)",
            (client_id, client_name, json.dumps(redirect_uris), now),
        )
        row = conn.execute(
            "SELECT * FROM oauth_clients WHERE client_id=?", (client_id,)
        ).fetchone()
    return _oauth_client(row)


def get_oauth_client(client_id: str) -> dict | None:
    with reader() as conn:
        row = conn.execute(
            "SELECT * FROM oauth_clients WHERE client_id=?", (client_id,)
        ).fetchone()
    return _oauth_client(row)


def insert_oauth_code(*, code_hash, client_id, account_id, redirect_uri,
                      code_challenge, expires_at, now=None) -> None:
    now = _now(now)
    with transaction() as conn:
        conn.execute("DELETE FROM oauth_codes WHERE expires_at<?", (now - 86400,))
        conn.execute(
            "INSERT INTO oauth_codes (code_hash, client_id, account_id, "
            "redirect_uri, code_challenge, created_at, expires_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (code_hash, client_id, account_id, redirect_uri, code_challenge,
             now, expires_at),
        )
        conn.execute(
            "UPDATE oauth_clients SET authorized_at=? WHERE client_id=?",
            (now, client_id),
        )


def _insert_oauth_tokens(conn, *, grant_id, access_hash, access_expires_at,
                         refresh_hash, refresh_expires_at, now) -> None:
    conn.executemany(
        "INSERT INTO oauth_tokens (token_hash, grant_id, kind, created_at, "
        "expires_at) VALUES (?,?,?,?,?)",
        [(access_hash, grant_id, "access", now, access_expires_at),
         (refresh_hash, grant_id, "refresh", now, refresh_expires_at)],
    )


def _revoke_grant(conn, grant_id, now) -> bool:
    row = conn.execute(
        "SELECT account_id, redirect_host FROM oauth_grants "
        "WHERE id=? AND revoked_at IS NULL",
        (grant_id,),
    ).fetchone()
    if row is None:
        return False
    conn.execute("UPDATE oauth_grants SET revoked_at=? WHERE id=?", (now, grant_id))
    _audit(conn, now, row["account_id"], "oauth_revoked", row["account_id"],
           row["redirect_host"])
    return True


def redeem_oauth_code(*, code_hash, client_id, redirect_uri, code_challenge,
                      redirect_host, grant_id, access_hash, access_expires_at,
                      refresh_hash, refresh_expires_at, now=None) -> None:
    """Exchange a code for a new grant with its first token pair, atomically.
    `code_challenge` is the one computed from the caller's verifier. Raises
    invalid_grant; a failed check does not consume the code."""
    now = _now(now)
    reused = False
    with transaction() as conn:
        row = conn.execute(
            "SELECT c.client_id, c.account_id, c.redirect_uri, c.code_challenge, "
            "c.expires_at, c.used_at, c.grant_id, a.disabled_at, "
            "cl.client_name FROM oauth_codes c "
            "JOIN accounts a ON a.id = c.account_id "
            "JOIN oauth_clients cl ON cl.client_id = c.client_id "
            "WHERE c.code_hash=?",
            (code_hash,),
        ).fetchone()
        if row is None or row["client_id"] != client_id:
            raise AuthError("invalid_grant")
        if row["used_at"] is not None:
            # A code used twice may have been stolen. The revocation has to be
            # committed, so the error is raised after the transaction.
            _revoke_grant(conn, row["grant_id"], now)
            reused = True
        else:
            if (row["redirect_uri"] != redirect_uri or row["expires_at"] <= now
                    or row["disabled_at"] is not None
                    or not hmac.compare_digest(row["code_challenge"], code_challenge)):
                raise AuthError("invalid_grant")
            conn.execute(
                "UPDATE oauth_codes SET used_at=?, grant_id=? WHERE code_hash=?",
                (now, grant_id, code_hash),
            )
            conn.execute(
                "INSERT INTO oauth_grants (id, account_id, client_id, client_name, "
                "redirect_host, created_at) VALUES (?,?,?,?,?,?)",
                (grant_id, row["account_id"], client_id, row["client_name"],
                 redirect_host, now),
            )
            _insert_oauth_tokens(
                conn, grant_id=grant_id, access_hash=access_hash,
                access_expires_at=access_expires_at, refresh_hash=refresh_hash,
                refresh_expires_at=refresh_expires_at, now=now)
            _audit(conn, now, row["account_id"], "oauth_granted",
                   row["account_id"], redirect_host)
    if reused:
        raise AuthError("invalid_grant")


def insert_fixed_grant(*, grant_id, account_id, client_id, client_name,
                       redirect_host, access_hash, access_expires_at,
                       now=None) -> None:
    """A grant with a single access token and no refresh token (#1957)."""
    now = _now(now)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO oauth_grants (id, account_id, client_id, client_name, "
            "redirect_host, created_at) VALUES (?,?,?,?,?,?)",
            (grant_id, account_id, client_id, client_name, redirect_host, now),
        )
        conn.execute(
            "INSERT INTO oauth_tokens (token_hash, grant_id, kind, created_at, "
            "expires_at) VALUES (?,?,'access',?,?)",
            (access_hash, grant_id, now, access_expires_at),
        )
        _audit(conn, now, account_id, "oauth_granted", account_id, redirect_host)


def rotate_refresh_token(*, token_hash, client_id, access_hash, access_expires_at,
                         refresh_hash, refresh_expires_at, now=None) -> None:
    """Replace a refresh token by a new pair. A second use within REFRESH_GRACE
    is a retry; a later one revokes the grant. Raises invalid_grant."""
    now = _now(now)
    reused = False
    with transaction() as conn:
        row = conn.execute(
            "SELECT t.grant_id, t.kind, t.expires_at, t.used_at, g.client_id, "
            "g.revoked_at, a.disabled_at FROM oauth_tokens t "
            "JOIN oauth_grants g ON g.id = t.grant_id "
            "JOIN accounts a ON a.id = g.account_id WHERE t.token_hash=?",
            (token_hash,),
        ).fetchone()
        if (row is None or row["kind"] != "refresh" or row["client_id"] != client_id
                or row["revoked_at"] is not None or row["disabled_at"] is not None
                or row["expires_at"] <= now):
            raise AuthError("invalid_grant")
        if row["used_at"] is not None and now - row["used_at"] > REFRESH_GRACE:
            _revoke_grant(conn, row["grant_id"], now)  # commit, then raise
            reused = True
        else:
            # keeps the first used_at, so retries do not extend the window
            conn.execute(
                "UPDATE oauth_tokens SET used_at=COALESCE(used_at, ?) "
                "WHERE token_hash=?",
                (now, token_hash),
            )
            _insert_oauth_tokens(
                conn, grant_id=row["grant_id"], access_hash=access_hash,
                access_expires_at=access_expires_at, refresh_hash=refresh_hash,
                refresh_expires_at=refresh_expires_at, now=now)
            conn.execute(
                "DELETE FROM oauth_tokens WHERE grant_id=? AND expires_at<=?",
                (row["grant_id"], now),
            )
    if reused:
        raise AuthError("invalid_grant")


def get_access_token_account(token_hash: str) -> tuple[dict, dict] | None:
    """Return (token info, public account) or None. No token hash in either."""
    with reader() as conn:
        row = conn.execute(
            "SELECT t.grant_id AS t_grant, t.expires_at AS t_expires, "
            "g.revoked_at AS g_revoked, g.last_used_at AS g_used, "
            + ", ".join(f"a.{c.strip()}" for c in _PUBLIC_COLS.split(","))
            + " FROM oauth_tokens t JOIN oauth_grants g ON g.id = t.grant_id "
            "JOIN accounts a ON a.id = g.account_id "
            "WHERE t.token_hash=? AND t.kind='access'",
            (token_hash,),
        ).fetchone()
    if row is None:
        return None
    token = {
        "grant_id": row["t_grant"], "expires_at": row["t_expires"],
        "revoked_at": row["g_revoked"], "last_used_at": row["g_used"],
    }
    return token, _account({c.strip(): row[c.strip()]
                            for c in _PUBLIC_COLS.split(",")})


def touch_oauth_grant(*, grant_id: str, now=None) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE oauth_grants SET last_used_at=? WHERE id=?",
            (_now(now), grant_id),
        )


def list_oauth_grants(*, account_id: str, now=None) -> list[dict]:
    """Connections that can still be used: an unused, unexpired refresh token,
    or, for a grant that never had a refresh token (fixed token, #1957), an
    unexpired access token."""
    now = _now(now)
    with reader() as conn:
        rows = conn.execute(
            "SELECT g.id, g.client_name, g.redirect_host, g.created_at, "
            "g.last_used_at FROM oauth_grants g "
            "WHERE g.account_id=? AND g.revoked_at IS NULL AND (EXISTS ("
            "SELECT 1 FROM oauth_tokens t WHERE t.grant_id=g.id "
            "AND t.kind='refresh' AND t.used_at IS NULL AND t.expires_at>?) "
            "OR (EXISTS (SELECT 1 FROM oauth_tokens t WHERE t.grant_id=g.id "
            "AND t.kind='access' AND t.expires_at>?) "
            "AND NOT EXISTS (SELECT 1 FROM oauth_tokens t WHERE t.grant_id=g.id "
            "AND t.kind='refresh'))) "
            "ORDER BY g.created_at DESC, g.id",
            (account_id, now, now),
        ).fetchall()
    return [dict(r) for r in rows]


def revoke_oauth_grant(*, account_id: str, grant_id: str, now=None) -> bool:
    """Revoke one grant, only if it belongs to `account_id`."""
    with transaction() as conn:
        if conn.execute(
            "SELECT 1 FROM oauth_grants WHERE id=? AND account_id=?",
            (grant_id, account_id),
        ).fetchone() is None:
            return False
        return _revoke_grant(conn, grant_id, _now(now))


def _revoke_all_oauth(conn, account_id, now) -> None:
    """Revoke every grant of the account and drop its not yet redeemed codes."""
    conn.execute(
        "DELETE FROM oauth_codes WHERE account_id=? AND used_at IS NULL", (account_id,)
    )
    for row in conn.execute(
        "SELECT id FROM oauth_grants WHERE account_id=? AND revoked_at IS NULL",
        (account_id,),
    ).fetchall():
        _revoke_grant(conn, row["id"], now)
