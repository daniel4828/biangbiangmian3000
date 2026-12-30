"""OAuth 2.1 endpoints for the MCP server (#1864).

Discovery metadata, dynamic client registration, the consent page, the token
endpoint and the account's list of connections. Every route answers 404 unless
MULTI_USER is on. Rules live in oauth.py, control-database SQL in
database/accounts.py, the bearer check of /mcp in web_auth.py.
"""
import html
import json
import logging
import pathlib
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import auth
import oauth
import static_assets
import web_auth
from auth import AuthError
from oauth import OAuthError
from routes.account import _me, _multi_user_only, _set_session_cookie

logger = logging.getLogger("routes.oauth")

router = APIRouter(dependencies=[Depends(_multi_user_only)])

_STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"
_NO_STORE = {"Cache-Control": "no-store"}
# No form-action in the CSP: Chrome applies it to the redirect after the submit.
_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
}
MAX_REGISTER_BYTES = 16 * 1024


def _json(content: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status, content=content, headers=_NO_STORE)


def _error(error: str, description: str, status: int = 400) -> JSONResponse:
    return _json({"error": error, "error_description": description}, status)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request):
    base = web_auth.public_base_url(request)
    return _json({
        "resource": base + oauth.MCP_PATH,
        "authorization_servers": [base],
        "scopes_supported": [oauth.SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": "BiangBiangMian",
    })


@router.get("/.well-known/oauth-authorization-server")
def authorization_server(request: Request):
    base = web_auth.public_base_url(request)
    return _json({
        "issuer": base,
        "authorization_endpoint": base + "/oauth/authorize",
        "token_endpoint": base + "/oauth/token",
        "registration_endpoint": base + "/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": [oauth.SCOPE],
        "authorization_response_iss_parameter_supported": True,
    })


# ---------------------------------------------------------------------------
# Dynamic client registration
# ---------------------------------------------------------------------------

@router.post("/oauth/register")
async def register_client(request: Request):
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_REGISTER_BYTES:
            return _error("invalid_client_metadata", "The request is too large.", 413)
    try:
        body = json.loads(bytes(raw))
    except (ValueError, RecursionError):
        return _error("invalid_client_metadata", "The body is not valid JSON.")
    try:
        client = await run_in_threadpool(oauth.register, body)
    except OAuthError as exc:
        return _error(exc.error, exc.description, exc.status)
    return _json(client, 201)


# ---------------------------------------------------------------------------
# Consent page
# ---------------------------------------------------------------------------

def _page(title: str, intro: str = "", error: str = "", form: str = "",
          status: int = 200) -> HTMLResponse:
    """`intro` and `form` are HTML whose inserted values are already escaped."""
    page = static_assets.rewrite_static_refs(
        (_STATIC / "oauth-authorize.html").read_text(encoding="utf-8"))
    banner = f'<p class="error">{html.escape(error)}</p>' if error else ""
    # The form (with user values) is inserted last, so nothing in it can be
    # mistaken for a placeholder.
    page = (page.replace("{{TITLE}}", html.escape(title))
                .replace("{{INTRO}}", intro)
                .replace("{{ERROR}}", banner).replace("{{FORM}}", form))
    return HTMLResponse(page, status_code=status, headers=_PAGE_HEADERS)


def _host_label(redirect_uri: str) -> str:
    host = urlsplit(redirect_uri).hostname
    if host in ("claude.ai", "claude.com"):
        return "Claude"
    if host == "chatgpt.com":
        return "ChatGPT"
    if host == "heinzel.danielschreiber.eu":
        return "Heinzel"
    return "an app on this device"


def _consent_page(params: dict, account: dict | None, error: str = "",
                  status: int = 200) -> HTMLResponse:
    parts = urlsplit(params["redirect_uri"])
    intro = (
        f'<p class="host">{html.escape(parts.netloc)}</p>'
        "<p>It will be able to read, add, change, rate and delete your cards. "
        "It cannot see your password or account settings.</p>")
    if parts.scheme == "http":  # only loopback addresses use http
        intro += ("<p><strong>Only continue if you just started this from a "
                  "program on this device.</strong></p>")
    hidden = "".join(
        f'<input type="hidden" name="{name}" value="{html.escape(value, quote=True)}">'
        for name, value in params.items())
    if account is not None:
        name = account["display_name"] or account["username"]
        who = f'<p class="who">Signed in as <strong>{html.escape(name)}</strong></p>'
    else:
        # The autocomplete tokens are what the iOS keychain needs (#666).
        who = """<label>Username
        <input type="text" name="username" autocomplete="username" autocapitalize="none"
               autocorrect="off" spellcheck="false" required>
      </label>
      <label>Password
        <input type="password" name="password" autocomplete="current-password" required>
      </label>"""
    form = f"""<form method="post" action="/oauth/authorize">
      {who}
      <button type="submit" name="decision" value="allow">Allow</button>
      <button type="submit" name="decision" value="deny" class="secondary" formnovalidate>Cancel</button>
      {hidden}
    </form>"""
    return _page("Connect " + _host_label(params["redirect_uri"]), intro=intro,
                 error=error, form=form, status=status)


def _redirect(uri: str, values: dict, state: str, base: str) -> RedirectResponse:
    query = dict(values)
    if state:
        query["state"] = state
    query["iss"] = base
    if urlsplit(uri).query:
        separator = "&"
    else:
        separator = "" if uri.endswith("?") else "?"
    return RedirectResponse(uri + separator + urlencode(query), status_code=303,
                            headers=_NO_STORE)


def _check_request(params: dict, base: str):
    """The response that ends an invalid authorization request, else None."""
    client = oauth.get_client(params["client_id"])
    if client is None or not oauth.redirect_uri_matches(
            client["redirect_uris"], params["redirect_uri"]):
        # Never redirect to an address that is not proven to be the client's.
        return _page("Can't connect",
                     intro="<p>This connection request is not valid. Start again "
                           "from the app that sent you here.</p>",
                     status=400)
    error = None
    if params["response_type"] != "code":
        error = ("unsupported_response_type", "response_type must be code.")
    elif not oauth.challenge_valid(params["code_challenge"]):
        error = ("invalid_request", "A valid code_challenge is required.")
    elif params["code_challenge_method"] != "S256":
        error = ("invalid_request", "code_challenge_method must be S256.")
    elif not oauth.resource_ok(params["resource"], base):
        error = ("invalid_target", "Unknown resource.")
    if error:
        return _redirect(params["redirect_uri"],
                         {"error": error[0], "error_description": error[1]},
                         params["state"], base)
    return None


def _session_account(request: Request) -> dict | None:
    # The path is public for the middleware, so the cookie is resolved here.
    return auth.resolve_session(token=request.cookies.get(web_auth.SESSION_COOKIE))


@router.get("/oauth/authorize")
def authorize_page(request: Request, response_type: str = "", client_id: str = "",
                   redirect_uri: str = "", code_challenge: str = "",
                   code_challenge_method: str = "", state: str = "",
                   scope: str = "", resource: str = ""):
    params = {
        "response_type": response_type, "client_id": client_id,
        "redirect_uri": redirect_uri, "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method, "state": state,
        "scope": scope, "resource": resource,
    }
    rejected = _check_request(params, web_auth.public_base_url(request))
    if rejected is not None:
        return rejected
    return _consent_page(params, _session_account(request))


@router.post("/oauth/authorize")
def authorize_submit(request: Request, response_type: str = Form(""),
                     client_id: str = Form(""), redirect_uri: str = Form(""),
                     code_challenge: str = Form(""),
                     code_challenge_method: str = Form(""), state: str = Form(""),
                     scope: str = Form(""), resource: str = Form(""),
                     decision: str = Form(""), username: str = Form(""),
                     password: str = Form("")):
    params = {
        "response_type": response_type, "client_id": client_id,
        "redirect_uri": redirect_uri, "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method, "state": state,
        "scope": scope, "resource": resource,
    }
    base = web_auth.public_base_url(request)
    rejected = _check_request(params, base)
    if rejected is not None:
        return rejected
    if web_auth.origin_state(web_auth._headers(request.scope)) is not True:
        return _page("Can't connect", intro="<p>Cross-origin request refused.</p>",
                     status=403)
    if decision != "allow":
        return _redirect(redirect_uri, {"error": "access_denied"}, state, base)

    session = None
    if username or password:
        try:
            account, session = auth.login(
                username=username, password=password,
                client_key=web_auth.client_key(request.scope),
                user_agent=request.headers.get("user-agent", ""))
        except AuthError as exc:
            logger.warning("login failed (%s)", exc.code)
            return _consent_page(params, None, error=exc.message,
                                 status=web_auth.ERROR_STATUS.get(exc.code, 400))
    else:
        account = _session_account(request)
        if account is None:
            return _consent_page(params, None, error="Please sign in to continue.")
    code = oauth.issue_code(
        client_id=client_id, account_id=account["id"], redirect_uri=redirect_uri,
        code_challenge=code_challenge)
    response = _redirect(redirect_uri, {"code": code}, state, base)
    if session:
        _set_session_cookie(response, request, session)
    return response


# ---------------------------------------------------------------------------
# Token endpoint
# ---------------------------------------------------------------------------

@router.post("/oauth/token")
def token(request: Request, grant_type: str = Form(""), client_id: str = Form(""),
          code: str = Form(""), redirect_uri: str = Form(""),
          code_verifier: str = Form(""), refresh_token: str = Form(""),
          resource: str = Form("")):
    if not grant_type:
        return _error("invalid_request", "grant_type is required.")
    if grant_type not in ("authorization_code", "refresh_token"):
        return _error("unsupported_grant_type", "Unsupported grant_type.")
    if not client_id:
        return _error("invalid_request", "client_id is required.")
    if not oauth.resource_ok(resource, web_auth.public_base_url(request)):
        return _error("invalid_target", "Unknown resource.")
    try:
        if grant_type == "authorization_code":
            if not (code and redirect_uri and code_verifier):
                return _error("invalid_request",
                              "code, redirect_uri and code_verifier are required.")
            tokens = oauth.exchange_code(
                client_id=client_id, code=code, redirect_uri=redirect_uri,
                code_verifier=code_verifier)
        else:
            if not refresh_token:
                return _error("invalid_request", "refresh_token is required.")
            tokens = oauth.refresh(client_id=client_id, refresh_token=refresh_token)
    except OAuthError as exc:
        return _error(exc.error, exc.description, exc.status)
    return _json(tokens)


# ---------------------------------------------------------------------------
# The account's own connections
# ---------------------------------------------------------------------------

@router.get("/api/account/connections")
def get_connections(request: Request):
    me = _me(request)
    return {"mcp_url": web_auth.public_base_url(request) + oauth.MCP_PATH,
            "connections": oauth.list_grants(account_id=me["id"])}


class _NewToken(BaseModel):
    name: str = Field("", max_length=200)


@router.post("/api/account/connections")
def create_connection_token(body: _NewToken, request: Request):
    """A fixed bearer token for /mcp (#1957). Shown only in this answer."""
    me = _me(request)
    token = oauth.create_fixed_token(account_id=me["id"], name=body.name)
    return _json({"token": token,
                  "connections": oauth.list_grants(account_id=me["id"])})


@router.delete("/api/account/connections/{grant_id}")
def delete_connection(grant_id: str, request: Request):
    me = _me(request)
    if not oauth.revoke_grant(account_id=me["id"], grant_id=grant_id):
        raise HTTPException(404, "Connection not found")
    return {"ok": True}
