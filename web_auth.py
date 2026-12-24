"""Request authentication for multi-user mode (#1748, T31).

A pure ASGI middleware (not BaseHTTPMiddleware, so the ContextVar set here is
visible to endpoints) that

  - resolves the opaque session cookie `bbm_session` (or, as a script fallback,
    HTTP Basic credentials) to an account; /mcp accepts only an OAuth bearer
    token (#1864, oauth.py); the language-error ingest path also accepts its
    own write-only bearer token (#1935),
  - refuses unauthenticated requests (401 JSON for /api/*, 303 /login for pages),
  - applies a same-origin check to state-changing requests that rely on the
    cookie (CSRF),
  - creates the learning database of a brand-new account on its first request,
  - runs the downstream app inside account_context.use(account), so
    database.get_db() resolves that account's file. Sync endpoints run in
    Starlette's threadpool, which copies the context.

It is inert unless account_context.multi_user_enabled(); the single-user
middleware in main.py is unchanged. Also home of the admin/owner guards that
later tasks use as FastAPI dependencies.
"""
import base64
import binascii
import logging
import os
import threading
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, RedirectResponse

import account_context
import auth
import language_errors
import oauth
from auth import AuthError

logger = logging.getLogger("web_auth")

SESSION_COOKIE = "bbm_session"

PUBLIC_PATHS = frozenset({
    "/login",
    "/logout",
    "/api/health",
    "/static/manifest.webmanifest",
    "/static/icons/app-icon-192.png",
    "/static/icons/app-icon-512.png",
    "/static/icons/apple-touch-icon.png",
    # Assets of the login / invitation / recovery pages.
    "/static/logo.svg",
    "/static/nozoom.js",
    # OAuth for the MCP server (#1864). /mcp itself is NOT public.
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-authorization-server",
    "/oauth/register",
    "/oauth/authorize",
    "/oauth/token",
})
# No cookie is read here (the caller proves itself with a code / token), so a
# foreign Origin header of an MCP client is harmless (#1864).
NO_ORIGIN_CHECK = frozenset({"/oauth/register", "/oauth/token"})
PUBLIC_PREFIXES = ("/invite/", "/recover/")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# AuthError.code -> HTTP status. Stable codes, human message in the body.
ERROR_STATUS = {
    "invalid_credentials": 403,
    "account_disabled": 403,
    "too_many_attempts": 429,
    "invitation_invalid": 404,
    "invitation_expired": 404,
    "invitation_used": 409,
    "recovery_invalid": 404,
    "username_taken": 409,
    "weak_password": 400,
    "invalid_username": 400,
    "last_admin": 409,
    "owner_protected": 403,
}


def error_response(exc: AuthError) -> JSONResponse:
    return JSONResponse(
        status_code=ERROR_STATUS.get(exc.code, 400),
        content={"code": exc.code, "detail": exc.message},
    )


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def _headers(scope) -> dict:
    return {k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])}


def _trust_proxy() -> bool:
    return os.environ.get("TRUST_PROXY", "").strip().lower() in ("1", "true", "yes")


def client_key(scope) -> str:
    """Client identity for the login throttle. X-Forwarded-For is only used when
    TRUST_PROXY=1 (a proxy we control appends the real address last)."""
    if _trust_proxy():
        xff = _headers(scope).get("x-forwarded-for", "")
        last = xff.split(",")[-1].strip() if xff else ""
        if last:
            return last
    client = scope.get("client")
    return client[0] if client else ""


def origin_state(headers: dict) -> bool | None:
    """True: Origin/Referer host equals our host. False: it differs.
    None: neither header is present."""
    source = headers.get("origin") or headers.get("referer")
    if source == "null" or not source:
        # A page with a strict referrer policy makes browsers send
        # "Origin: null" on a form POST (found on the invitation page, #1748).
        # Then the browser's own Sec-Fetch-Site header decides.
        site = headers.get("sec-fetch-site", "").casefold()
        if site == "same-origin":
            return True
        if site in ("same-site", "cross-site"):
            return False
        return False if source == "null" else None
    ours = {headers.get("host", "").casefold()}
    fwd = headers.get("x-forwarded-host", "").split(",")[0].strip().casefold()
    if fwd:
        ours.add(fwd)
    ours.discard("")
    try:
        host = urlsplit(source).netloc.casefold()
    except ValueError:
        return False
    return bool(host) and host in ours


def is_secure(scope) -> bool:
    proto = _headers(scope).get("x-forwarded-proto", "").split(",")[0].strip()
    return (proto or scope.get("scheme", "http")) == "https"


def _basic_credentials(headers: dict) -> tuple[str, str] | None:
    header = headers.get("authorization", "")
    if not header.startswith("Basic "):
        return None
    try:
        decoded = base64.b64decode(header[6:]).decode("utf-8")
    except (ValueError, UnicodeDecodeError, binascii.Error):
        return None
    username, _, password = decoded.partition(":")
    return username, password


def _bearer_token(headers: dict) -> str | None:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def _bearer_challenge(scope, token_sent: bool) -> JSONResponse:
    """401 of /mcp: tells the MCP client where the OAuth metadata is."""
    base = public_base_url(Request(scope))
    value = (f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource'
             f'{oauth.MCP_PATH}", scope="{oauth.SCOPE}"')
    if token_sent:
        value += ', error="invalid_token"'
    response = _json(401, "unauthorized", "Unauthorized")
    response.headers["WWW-Authenticate"] = value
    return response


def to_context_account(account: dict) -> account_context.Account:
    return account_context.Account(
        id=account["id"], db_path=account["db_path"],
        files_root=account["files_root"],
        is_admin=bool(account["is_admin"]), is_owner=bool(account["is_owner"]),
    )


_provision_lock = threading.Lock()


def ensure_account_database(account: account_context.Account) -> bool:
    """Create the learning database of a new account (beginner scheduling,
    R8). Returns True if it was created now. A failed creation removes the
    half-built file so the next request retries; the error propagates."""
    import database  # late: keeps this module importable without the schema
    with _provision_lock:
        if os.path.exists(account.db_path):
            return False
        try:
            with account_context.use(account):
                database.init_db()
                database.ensure_beginner_defaults()
        except BaseException:
            try:
                os.remove(account.db_path)
            except FileNotFoundError:
                pass
            raise
    logger.info("created learning database for account %s", account.id)
    return True


def migrate_account_databases() -> dict:
    """Startup migration (T41): run init_db() (schema migrations) and
    purge_old_trash() once inside every enabled account's context, so a deploy
    reaches all learning databases, not only the first one that is requested.

    Only existing files are migrated. A missing database is never created here
    (new accounts get theirs on the first request; a missing owner database is
    logged at ERROR and left alone). A failing account is logged at ERROR with
    its traceback and does not stop the others; the result lists it under
    "failed" so callers/tests can see it."""
    import database  # late: keeps this module importable without the schema
    from database import accounts as accounts_db
    result = {"migrated": [], "skipped": [], "failed": []}
    for acct in accounts_db.list_accounts():
        ctx = to_context_account(acct)
        if acct.get("disabled_at"):
            result["skipped"].append(ctx.id)
            logger.info("account %s is disabled: database not migrated", ctx.id)
            continue
        if not os.path.exists(ctx.db_path):
            result["skipped"].append(ctx.id)
            if ctx.is_owner:
                logger.error("owner database missing, not created: %s", ctx.db_path)
            else:
                logger.info("account %s has no database yet (created on first request)", ctx.id)
            continue
        try:
            with account_context.use(ctx):
                database.init_db()
                purged = database.purge_old_trash()
        except Exception:  # noqa: BLE001 - logged at ERROR, other accounts continue
            logger.exception("migration of account %s database FAILED", ctx.id)
            result["failed"].append(ctx.id)
            continue
        result["migrated"].append(ctx.id)
        logger.info("account %s database migrated (trash purged: %s)", ctx.id, purged)
    return result


def _json(status: int, code: str, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "detail": detail})


class WebAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not account_context.multi_user_enabled():
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})  # fail closed
            return

        headers = _headers(scope)
        path = scope["path"]
        unsafe = scope["method"] not in SAFE_METHODS

        # The API is never loaded by another site (#1748, review finding): a
        # cross-site link to a GET that generates (e.g. /api/story/...) would
        # otherwise spend the member's AI budget. Browsers mark it themselves.
        if path.startswith("/api/") and headers.get("sec-fetch-site", "").casefold() in (
                "cross-site", "same-site"):
            await _json(403, "csrf", "Cross-origin request refused.")(scope, receive, send)
            return

        if is_public(path):
            if (unsafe and path not in NO_ORIGIN_CHECK
                    and origin_state(headers) is False):
                await _json(403, "csrf", "Cross-origin request refused.")(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        # MCP: bearer token only, never cookie or Basic (so no CSRF question).
        if path == oauth.MCP_PATH:
            bearer = _bearer_token(headers)
            account = None
            if bearer:
                account = await run_in_threadpool(oauth.resolve_access_token, bearer)
            if account is None:
                await _bearer_challenge(scope, bearer is not None)(scope, receive, send)
                return
            await self._serve(scope, receive, send, account, None)
            return

        # Language-error ingest (#1935): a write-only token that acts as the
        # owner on this one path. Without a bearer token: the normal flow.
        if path == language_errors.INGEST_PATH:
            bearer = _bearer_token(headers)
            if bearer:
                account = None
                if await run_in_threadpool(language_errors.token_valid, bearer):
                    account = await run_in_threadpool(language_errors.owner_account)
                if account is None:
                    await _json(401, "unauthorized", "Unauthorized")(scope, receive, send)
                    return
                await self._serve(scope, receive, send, account, None)
                return

        request = Request(scope)
        account = None
        token = request.cookies.get(SESSION_COOKIE) or None
        via_cookie = False
        if token:
            account = await run_in_threadpool(auth.resolve_session, token=token)
            via_cookie = account is not None
        if account is None:
            creds = _basic_credentials(headers)
            if creds:
                try:
                    account = await run_in_threadpool(
                        auth.verify_credentials, username=creds[0], password=creds[1],
                        client_key=client_key(scope))
                except AuthError as exc:
                    if exc.code == "too_many_attempts":
                        await error_response(exc)(scope, receive, send)
                        return
                    account = None
        if account is None:
            if path.startswith("/api/"):
                response = _json(401, "unauthorized", "Unauthorized")
            else:
                response = RedirectResponse("/login", status_code=303)
            await response(scope, receive, send)
            return

        # Browser requests (they carry Origin or Sec-Fetch-Site) are checked
        # also when authenticated by Basic (#1748, review finding): a browser
        # that cached Basic credentials from the old single-user login would
        # send them cross-site. Scripts and cron send neither header.
        from_browser = "origin" in headers or "sec-fetch-site" in headers
        if (via_cookie or from_browser) and unsafe and origin_state(headers) is not True:
            await _json(403, "csrf", "Cross-origin request refused.")(scope, receive, send)
            return

        await self._serve(scope, receive, send, account,
                          token if via_cookie else None)

    async def _serve(self, scope, receive, send, account: dict,
                     session_token: str | None) -> None:
        """Run the app as the authenticated `account`."""
        ctx = to_context_account(account)
        if not os.path.exists(ctx.db_path):
            if ctx.is_owner:
                # Never create an empty database in place of the owner's.
                logger.error("owner database missing: %s", ctx.db_path)
                await _json(503, "database_missing",
                            "The learning database is missing.")(scope, receive, send)
                return
            with account_context.use(ctx):
                await run_in_threadpool(ensure_account_database, ctx)

        scope["bbm_account"] = account
        scope["bbm_session_token"] = session_token
        import database  # late: keeps this module importable without the schema
        # request_action: the AI calls of one request count as one action (#1859)
        with account_context.use(ctx), database.request_action():
            await self.app(scope, receive, send)


# ---------------------------------------------------------------------------
# Guards (FastAPI dependencies)
# ---------------------------------------------------------------------------

def current_account(request: Request) -> dict | None:
    """Public account dict of the authenticated request (None in single-user mode)."""
    return request.scope.get("bbm_account")


def require_admin(request: Request) -> dict | None:
    """Allow administrators. Single-user mode: the one user is the admin."""
    if not account_context.multi_user_enabled():
        return None
    account = current_account(request)
    if account is None:
        raise HTTPException(401, "Unauthorized")
    if not account["is_admin"]:
        raise HTTPException(403, "Administrator access required.")
    return account


def require_owner(request: Request) -> dict | None:
    """Allow only the owner. Single-user mode: the one user is the owner."""
    if not account_context.multi_user_enabled():
        return None
    account = current_account(request)
    if account is None:
        raise HTTPException(401, "Unauthorized")
    if not account["is_owner"]:
        raise HTTPException(403, "Owner access required.")
    return account


def public_base_url(request: Request | None = None) -> str:
    """Base URL for links handed out to users: PUBLIC_BASE_URL, else the request's."""
    env = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if env:
        return env
    if request is None:
        return ""
    scope = request.scope
    headers = _headers(scope)
    host = headers.get("x-forwarded-host", "").split(",")[0].strip() or headers.get("host", "")
    scheme = "https" if is_secure(scope) else "http"
    return f"{scheme}://{host}" if host else ""
