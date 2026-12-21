"""Account rules and workflows on top of the control database.

Password hashing (Argon2id via argon2-cffi), token generation, validation,
login throttling, sessions, invitations and recovery. All SQL is in
database/accounts.py. Nothing here logs or returns secrets, except that plain
tokens are returned exactly once, at creation.
"""
import hashlib
import os
import re
import secrets
import unicodedata
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from database import accounts
from database.accounts import AuthError  # re-exported; stable error codes

USERS_ROOT = os.environ.get("USERS_ROOT", "data/users")

DAY = 86400
INVITATION_TTL = 7 * DAY
RECOVERY_TTL = 24 * 3600
SESSION_SLIDING = 90 * DAY
SESSION_ABSOLUTE = 365 * DAY
LAST_SEEN_INTERVAL = 3600

THROTTLE_WINDOW = 15 * 60
MAX_FAILURES_PER_USERNAME = 10
MAX_FAILURES_PER_CLIENT = 30

PASSWORD_MIN = 10
PASSWORD_MAX = 256
USERNAME_MIN = 2
USERNAME_MAX = 32
DISPLAY_NAME_MAX = 64

_USERNAME_RE = re.compile(r"^[\w.\-]+$")

# Very common passwords of at least PASSWORD_MIN characters (compared casefolded).
_COMMON_PASSWORDS = frozenset({
    "password12", "password123", "password1234", "passw0rd123", "1234567890",
    "12345678910", "123456789012", "0123456789", "1111111111", "0000000000",
    "qwertyuiop", "qwerty1234", "qwerty12345", "1q2w3e4r5t", "abcdefghij",
    "abcd123456", "iloveyou123", "letmein1234", "welcome123", "welcome1234",
    "changeme123", "administrator", "trustno1234", "baseball123", "football123",
    "monkey12345", "dragon12345", "superman123", "sunshine123", "princess123",
})

_hasher = PasswordHasher()
_dummy_cache: tuple | None = None


# ---------------------------------------------------------------------------
# Primitives
# ---------------------------------------------------------------------------

def _encodable(s) -> bool:
    """True for a str that can be UTF-8 encoded (no lone surrogates)."""
    if not isinstance(s, str):
        return False
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _clean_text(s, limit: int) -> str:
    """Strip, truncate and replace characters that cannot be stored (lone surrogates)."""
    s = (s or "") if isinstance(s, str) else ""
    return s.encode("utf-8", "replace").decode("utf-8").strip()[:limit]


def _hash_token(token: str) -> str:
    # surrogatepass: a token with lone surrogates just hashes to something that
    # matches nothing, so callers get their normal "invalid" result.
    return hashlib.sha256(str(token).encode("utf-8", "surrogatepass")).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def _new_id() -> str:
    return uuid.uuid4().hex


def _now(now: int | None) -> int:
    return accounts._now(now)


def _verify(stored_hash: str, password: str) -> bool:
    if not _encodable(password) or len(password) > PASSWORD_MAX:
        return False
    try:
        return _hasher.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _dummy_verify(password: str) -> None:
    """Spend similar time as a real verification for unknown usernames."""
    global _dummy_cache
    if _dummy_cache is None or _dummy_cache[0] is not _hasher:
        _dummy_cache = (_hasher, _hasher.hash(secrets.token_urlsafe(16)))
    _verify(_dummy_cache[1], password)


def normalize_username(username: str) -> str:
    return unicodedata.normalize("NFKC", username or "")


def username_key(username: str) -> str:
    return normalize_username(username).casefold()


def validate_username(username: str) -> str:
    """Return the normalized username or raise invalid_username."""
    if not _encodable(username):
        raise AuthError("invalid_username")
    name = normalize_username(username)
    if not (USERNAME_MIN <= len(name) <= USERNAME_MAX):
        raise AuthError(
            "invalid_username",
            f"Username must be {USERNAME_MIN} to {USERNAME_MAX} characters.",
        )
    if not _USERNAME_RE.fullmatch(name):
        raise AuthError(
            "invalid_username",
            "Username may only contain letters, digits, '.', '_' and '-'.",
        )
    return name


def validate_password(password: str, username: str = "") -> None:
    if not _encodable(password) or not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        raise AuthError(
            "weak_password",
            f"Password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters.",
        )
    if username and username_key(password) == username_key(username):
        raise AuthError("weak_password", "Password must not equal the username.")
    if password.casefold() in _COMMON_PASSWORDS:
        raise AuthError("weak_password", "This password is too common.")


def _display_name(display_name: str, username: str) -> str:
    return _clean_text(display_name, DISPLAY_NAME_MAX) or username


def _account_paths(account_id: str) -> tuple[str, str]:
    base = os.path.join(USERS_ROOT, account_id)
    return os.path.join(base, "srs.db"), os.path.join(base, "files")


# ---------------------------------------------------------------------------
# Owner and invitations
# ---------------------------------------------------------------------------

def create_owner(*, username: str, password: str, db_path: str, files_root: str,
                 display_name: str = "", now: int | None = None) -> dict:
    """Create the single owner (admin) pointing at an existing database."""
    name = validate_username(username)
    validate_password(password, name)
    return accounts.insert_owner(
        account_id=_new_id(), username=name, username_key=username_key(name),
        display_name=_display_name(display_name, name),
        password_hash=_hasher.hash(password),
        db_path=db_path, files_root=files_root, now=now,
    )


def create_invitation(*, created_by: str | None, note: str = "",
                      ttl_seconds: int = INVITATION_TTL,
                      now: int | None = None) -> tuple[dict, str]:
    """Return (public invitation, plain token). The token is shown only once."""
    now = _now(now)
    token = _new_token()
    invitation = accounts.insert_invitation(
        invitation_id=_new_id(), token_hash=_hash_token(token),
        note=_clean_text(note, 200), created_by=created_by,
        expires_at=now + int(ttl_seconds), now=now,
    )
    return invitation, token


def inspect_invitation(*, token: str, now: int | None = None) -> dict:
    return accounts.inspect_invitation(_hash_token(token or ""), _now(now))


def revoke_invitation(*, invitation_id: str, actor_id: str,
                      now: int | None = None) -> bool:
    return accounts.revoke_invitation(
        invitation_id=invitation_id, actor_id=actor_id, now=now)


def accept_invitation(*, token: str, username: str, password: str,
                      display_name: str = "", now: int | None = None) -> dict:
    """Create an account from an invitation. The learning DB is NOT created here."""
    now = _now(now)
    token_hash = _hash_token(token or "")
    # Cheap early check for a clear error before spending time on hashing.
    accounts.inspect_invitation(token_hash, now)
    name = validate_username(username)
    validate_password(password, name)
    account_id = _new_id()
    db_path, files_root = _account_paths(account_id)
    return accounts.accept_invitation(
        token_hash=token_hash, account_id=account_id, username=name,
        username_key=username_key(name),
        display_name=_display_name(display_name, name),
        password_hash=_hasher.hash(password),
        db_path=db_path, files_root=files_root, now=now,
    )


def create_account(*, username: str, password: str, created_by: str,
                   display_name: str = "", now: int | None = None) -> dict:
    """Create a member account directly (admin). The learning DB is NOT created
    here: web_auth's middleware creates it on the first request."""
    name = validate_username(username)
    validate_password(password, name)
    account_id = _new_id()
    db_path, files_root = _account_paths(account_id)
    return accounts.insert_member(
        account_id=account_id, username=name, username_key=username_key(name),
        display_name=_display_name(display_name, name),
        password_hash=_hasher.hash(password),
        db_path=db_path, files_root=files_root, created_by=created_by, now=now,
    )


# ---------------------------------------------------------------------------
# Login and sessions
# ---------------------------------------------------------------------------

def _client_throttle_key(client_key: str) -> str | None:
    if not client_key:
        return None
    return "client:" + _hash_token(client_key)[:32]


def login(*, username: str, password: str, client_key: str = "",
          user_agent: str = "", now: int | None = None) -> tuple[dict, str]:
    """Return (public account, plain session token) or raise AuthError."""
    now = _now(now)
    if not _encodable(username) or len(username) > PASSWORD_MAX:
        # Can match no account. Treated as the (never existing) empty username,
        # so it is throttled like every other failure: each attempt costs an
        # Argon2 computation.
        username = ""
    ukey = "user:" + username_key(username)
    ckey = _client_throttle_key(client_key)
    since = now - THROTTLE_WINDOW
    if (accounts.count_failures(ukey, since) >= MAX_FAILURES_PER_USERNAME
            or (ckey and accounts.count_failures(ckey, since) >= MAX_FAILURES_PER_CLIENT)):
        raise AuthError("too_many_attempts")

    found = accounts.get_account_for_login(username_key(username))
    password = password if isinstance(password, str) else ""
    ok = False
    if found is None:
        _dummy_verify(password)
    else:
        ok = _verify(found[1], password)
    if not ok:
        accounts.record_failures([ukey] + ([ckey] if ckey else []), now)
        raise AuthError("invalid_credentials")

    account, stored_hash = found
    if account["disabled_at"] is not None:
        raise AuthError("account_disabled")  # only revealed after correct password

    rehash = _hasher.hash(password) if _hasher.check_needs_rehash(stored_hash) else None
    token = _new_token()
    # One transaction re-checks the account (password unchanged, not disabled)
    # and creates the session, so nothing can slip in after verification.
    account = accounts.complete_login(
        account_id=account["id"], verified_hash=stored_hash, rehash=rehash,
        session_id=_new_id(), token_hash=_hash_token(token),
        user_agent=_clean_text(user_agent, 200), expires_at=now + SESSION_SLIDING,
        failure_key=ukey, now=now,
    )
    return account, token


def verify_credentials(*, username: str, password: str, client_key: str = "",
                       now: int | None = None) -> dict:
    """Check username and password with login()'s throttle but WITHOUT creating
    a session (HTTP Basic fallback for scripts). Returns the public account or
    raises AuthError."""
    now = _now(now)
    if not _encodable(username) or len(username) > PASSWORD_MAX:
        username = ""
    ukey = "user:" + username_key(username)
    ckey = _client_throttle_key(client_key)
    since = now - THROTTLE_WINDOW
    if (accounts.count_failures(ukey, since) >= MAX_FAILURES_PER_USERNAME
            or (ckey and accounts.count_failures(ckey, since) >= MAX_FAILURES_PER_CLIENT)):
        raise AuthError("too_many_attempts")
    found = accounts.get_account_for_login(username_key(username))
    password = password if isinstance(password, str) else ""
    ok = False
    if found is None:
        _dummy_verify(password)
    else:
        ok = _verify(found[1], password)
    if not ok:
        accounts.record_failures([ukey] + ([ckey] if ckey else []), now)
        raise AuthError("invalid_credentials")
    account = found[0]
    if account["disabled_at"] is not None:
        raise AuthError("account_disabled")
    return account


def resolve_session(*, token: str | None, now: int | None = None) -> dict | None:
    """Return the public account for a valid session token, else None."""
    if not token:
        return None
    now = _now(now)
    found = accounts.get_session_with_account(_hash_token(token))
    if found is None:
        return None
    session, account = found
    if session["revoked_at"] is not None or session["expires_at"] <= now:
        return None
    if account["disabled_at"] is not None:
        return None
    if session["created_at"] + SESSION_ABSOLUTE <= now:
        return None
    if now - session["last_seen_at"] >= LAST_SEEN_INTERVAL:
        accounts.touch_session(
            session["id"], now,
            min(now + SESSION_SLIDING, session["created_at"] + SESSION_ABSOLUTE),
        )
    return account


def logout(*, token: str | None, now: int | None = None) -> bool:
    if not token:
        return False
    return accounts.revoke_session_by_hash(_hash_token(token), _now(now))


def list_sessions(*, account_id: str, current_token: str | None = None,
                  now: int | None = None) -> list[dict]:
    return accounts.list_sessions(
        account_id=account_id,
        current_token_hash=_hash_token(current_token) if current_token else None,
        now=_now(now),
    )


def revoke_session(*, account_id: str, session_id: str,
                   now: int | None = None) -> bool:
    return accounts.revoke_session(
        account_id=account_id, session_id=session_id, now=_now(now))


def revoke_all_sessions(*, account_id: str, except_token: str | None = None,
                        now: int | None = None) -> int:
    return accounts.revoke_all_sessions(
        account_id=account_id,
        except_token_hash=_hash_token(except_token) if except_token else None,
        now=_now(now),
    )


# ---------------------------------------------------------------------------
# Password change and recovery
# ---------------------------------------------------------------------------

def change_password(*, account_id: str, current: str, new: str,
                    keep_token: str | None = None,
                    now: int | None = None) -> None:
    """Change the password; all sessions except `keep_token` are revoked."""
    account = accounts.get_account(account_id)
    stored = accounts.get_password_hash(account_id)
    if account is None or stored is None or not _verify(stored, current or ""):
        raise AuthError("invalid_credentials")
    validate_password(new, account["username"])
    accounts.change_password(
        account_id=account_id, new_hash=_hasher.hash(new),
        keep_token_hash=_hash_token(keep_token) if keep_token else None,
        now=now,
    )


def create_recovery(*, account_id: str, created_by: str,
                    ttl_seconds: int = RECOVERY_TTL,
                    now: int | None = None) -> str:
    """Create a single-use recovery token (returned once)."""
    now = _now(now)
    token = _new_token()
    accounts.insert_recovery(
        recovery_id=_new_id(), token_hash=_hash_token(token),
        account_id=account_id, created_by=created_by,
        expires_at=now + int(ttl_seconds), now=now,
    )
    return token


def inspect_recovery(*, token: str, now: int | None = None) -> dict:
    return accounts.peek_recovery_account(_hash_token(token or ""), _now(now))


def reset_password(*, token: str, new_password: str,
                   now: int | None = None) -> dict:
    """Set a new password via a recovery token; revokes every session."""
    now = _now(now)
    token_hash = _hash_token(token or "")
    account = accounts.peek_recovery_account(token_hash, now)
    validate_password(new_password, account["username"])
    return accounts.consume_recovery(
        token_hash=token_hash, new_hash=_hasher.hash(new_password), now=now)


# ---------------------------------------------------------------------------
# Admin actions
# ---------------------------------------------------------------------------

def set_disabled(*, account_id: str, disabled: bool, actor_id: str,
                 now: int | None = None) -> dict:
    return accounts.set_disabled(
        account_id=account_id, disabled=disabled, actor_id=actor_id, now=now)


def set_admin(*, account_id: str, is_admin: bool, actor_id: str,
              now: int | None = None) -> dict:
    return accounts.set_admin(
        account_id=account_id, is_admin=is_admin, actor_id=actor_id, now=now)
