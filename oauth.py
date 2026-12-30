"""OAuth 2.1 authorization server rules for the MCP server (#1864).

Public clients only (no client secret), authorization code + PKCE S256,
rotating refresh tokens. HTTP is in routes/oauth.py, all SQL in
database/accounts.py. Only token hashes are stored; plain tokens and codes are
returned exactly once. This module must not import web_auth (which imports it).
Besides OAuth there are fixed bearer tokens created in the settings (#1957).
"""
import base64
import hashlib
import re
from urllib.parse import urlsplit

import auth
from auth import AuthError
from database import accounts

SCOPE = "cards"
CODE_TTL = 300
ACCESS_TTL = 3600
REFRESH_TTL = 180 * 86400  # sliding: every rotation gives a new one
MCP_PATH = "/mcp"
TOUCH_INTERVAL = 3600

MAX_REDIRECT_URIS = 10
MAX_URI_LENGTH = 2000
CLIENT_NAME_MAX = 80
DEFAULT_CLIENT_NAME = "MCP client"

# Fixed tokens (#1957), for clients that cannot do OAuth. Their grants use
# FIXED_CLIENT as client_id and redirect_host; it cannot collide with OAuth
# grants (client ids are random, redirect hosts come from the allow-list).
FIXED_CLIENT = "token"
FIXED_PREFIX = "bbm_"
FIXED_TTL = 3650 * 86400

# Registration is open to anybody, so the redirect targets are a strict
# allow-list: otherwise a phishing link to our own consent page could send an
# authorization code to a foreign site.
_ALLOWED_URIS = frozenset({
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://heinzel.danielschreiber.eu/api/apps/callback",
})
_CHATGPT_RE = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]+")
_LOOPBACK_NETLOC_RE = re.compile(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?")
_PKCE_RE = re.compile(r"[A-Za-z0-9._~-]{43,128}")


class OAuthError(Exception):
    """An RFC 6749 / RFC 7591 error."""

    def __init__(self, error: str, description: str, status: int = 400):
        self.error = error
        self.description = description
        self.status = status
        super().__init__(description)


# ---------------------------------------------------------------------------
# Redirect URIs and request checks
# ---------------------------------------------------------------------------

def _loopback_parts(uri: str):
    """urlsplit result of an acceptable loopback URI, else None."""
    try:
        parts = urlsplit(uri)
        port = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return None
    if (parts.scheme != "http" or not _LOOPBACK_NETLOC_RE.fullmatch(parts.netloc)
            or port == 0):
        return None
    return parts


def redirect_uri_allowed(uri) -> bool:
    if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_LENGTH:
        return False
    # Only visible ASCII: no spaces or control characters, no backslash (browsers
    # read it as "/"), no fragment.
    if any(not ("!" <= c <= "~") for c in uri) or "\\" in uri or "#" in uri:
        return False
    if uri in _ALLOWED_URIS or _CHATGPT_RE.fullmatch(uri):
        return True
    return _loopback_parts(uri) is not None


def redirect_uri_matches(registered: list, uri: str) -> bool:
    """Exact match; loopback URIs ignore the port (RFC 8252)."""
    if not redirect_uri_allowed(uri):
        return False
    if uri in registered:
        return True
    ours = _loopback_parts(uri)
    if ours is None:
        return False
    for candidate in registered:
        other = _loopback_parts(candidate)
        if other is not None and (other.hostname, other.path, other.query) == (
                ours.hostname, ours.path, ours.query):
            return True
    return False


def challenge_valid(code_challenge: str) -> bool:
    return bool(_PKCE_RE.fullmatch(code_challenge or ""))


def resource_ok(resource: str | None, base: str) -> bool:
    if not resource:
        return True
    return resource in (base, base + "/", base + MCP_PATH, base + MCP_PATH + "/")


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------

def _clean_name(name) -> str:
    """A displayable client name; the default for anything unusable."""
    name = "".join(c for c in name if c.isprintable()) if isinstance(name, str) else ""
    return name.strip()[:CLIENT_NAME_MAX] or DEFAULT_CLIENT_NAME


def register(body, now: int | None = None) -> dict:
    """Dynamic client registration (RFC 7591)."""
    if not isinstance(body, dict):
        raise OAuthError("invalid_client_metadata", "A JSON object is required.")
    uris = body.get("redirect_uris")
    if (not isinstance(uris, list) or not 1 <= len(uris) <= MAX_REDIRECT_URIS
            or not all(redirect_uri_allowed(u) for u in uris)):
        raise OAuthError(
            "invalid_redirect_uri",
            "redirect_uris must be 1 to 10 callback addresses of Claude, ChatGPT "
            "or a program on this device.")
    client = accounts.insert_oauth_client(
        client_id=auth._new_id(), client_name=_clean_name(body.get("client_name")),
        redirect_uris=uris, now=now)
    return {
        "client_id": client["client_id"],
        "client_id_issued_at": client["created_at"],
        "client_name": client["client_name"],
        "redirect_uris": client["redirect_uris"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": SCOPE,
    }


def get_client(client_id: str) -> dict | None:
    return accounts.get_oauth_client(client_id) if client_id else None


def _require_client(client_id: str) -> None:
    if get_client(client_id) is None:
        raise OAuthError("invalid_client", "Unknown client.", 401)


# ---------------------------------------------------------------------------
# Codes and tokens
# ---------------------------------------------------------------------------

def issue_code(*, client_id: str, account_id: str, redirect_uri: str,
               code_challenge: str, now: int | None = None) -> str:
    now = auth._now(now)
    code = auth._new_token()
    accounts.insert_oauth_code(
        code_hash=auth._hash_token(code), client_id=client_id,
        account_id=account_id, redirect_uri=redirect_uri,
        code_challenge=code_challenge, expires_at=now + CODE_TTL, now=now)
    return code


def _new_pair(now: int) -> tuple[dict, dict]:
    """(token response, arguments for the store) of a new access+refresh pair."""
    access, refresh_token = auth._new_token(), auth._new_token()
    response = {
        "access_token": access, "token_type": "Bearer", "expires_in": ACCESS_TTL,
        "refresh_token": refresh_token, "scope": SCOPE,
    }
    stored = {
        "access_hash": auth._hash_token(access),
        "access_expires_at": now + ACCESS_TTL,
        "refresh_hash": auth._hash_token(refresh_token),
        "refresh_expires_at": now + REFRESH_TTL,
    }
    return response, stored


def _invalid_grant(description: str = "This authorization is not valid any more."):
    return OAuthError("invalid_grant", description)


def exchange_code(*, client_id: str, code: str, redirect_uri: str,
                  code_verifier: str, now: int | None = None) -> dict:
    _require_client(client_id)
    if not _PKCE_RE.fullmatch(code_verifier or ""):
        raise _invalid_grant("The code_verifier is not valid.")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(code_verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    now = auth._now(now)
    response, stored = _new_pair(now)
    try:
        accounts.redeem_oauth_code(
            code_hash=auth._hash_token(code), client_id=client_id,
            redirect_uri=redirect_uri, code_challenge=challenge,
            redirect_host=urlsplit(redirect_uri).netloc,
            grant_id=auth._new_id(), now=now, **stored)
    except AuthError as exc:
        raise _invalid_grant(exc.message) from exc
    return response


def refresh(*, client_id: str, refresh_token: str, now: int | None = None) -> dict:
    _require_client(client_id)
    now = auth._now(now)
    response, stored = _new_pair(now)
    try:
        accounts.rotate_refresh_token(
            token_hash=auth._hash_token(refresh_token), client_id=client_id,
            now=now, **stored)
    except AuthError as exc:
        raise _invalid_grant(exc.message) from exc
    return response


def create_fixed_token(*, account_id: str, name: str,
                       now: int | None = None) -> str:
    """A long-lived access token without refresh token (#1957). The plain token
    is returned only here; only its hash is stored."""
    now = auth._now(now)
    token = FIXED_PREFIX + auth._new_token()
    accounts.insert_fixed_grant(
        grant_id=auth._new_id(), account_id=account_id, client_id=FIXED_CLIENT,
        client_name=_clean_name(name), redirect_host=FIXED_CLIENT,
        access_hash=auth._hash_token(token), access_expires_at=now + FIXED_TTL,
        now=now)
    return token


def resolve_access_token(token: str | None, now: int | None = None) -> dict | None:
    """Public account of a valid access token, else None."""
    if not token:
        return None
    now = auth._now(now)
    found = accounts.get_access_token_account(auth._hash_token(token))
    if found is None:
        return None
    info, account = found
    if info["revoked_at"] is not None or info["expires_at"] <= now:
        return None
    if account["disabled_at"] is not None:
        return None
    if info["last_used_at"] is None or now - info["last_used_at"] >= TOUCH_INTERVAL:
        accounts.touch_oauth_grant(grant_id=info["grant_id"], now=now)
    return account


# ---------------------------------------------------------------------------
# Connections of one account
# ---------------------------------------------------------------------------

def list_grants(*, account_id: str, now: int | None = None) -> list[dict]:
    return accounts.list_oauth_grants(account_id=account_id, now=now)


def revoke_grant(*, account_id: str, grant_id: str, now: int | None = None) -> bool:
    return accounts.revoke_oauth_grant(
        account_id=account_id, grant_id=grant_id, now=now)
