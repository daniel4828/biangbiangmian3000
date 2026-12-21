"""Accounts: login/logout, invitations, recovery, own account, admin (#1748, T31).

Only active in multi-user mode: every route here answers 404 otherwise (the
single-user /login stays in main.py and delegates to login_form/login_submit
below when MULTI_USER is on). Business rules live in auth.py, control-database
SQL in database/accounts.py, request authentication in web_auth.py.

Server-rendered pages escape every inserted value. Tokens (and the password in
an admin's account link) only ever appear in URLs handed out once; they are
never logged.
"""
import collections
import html
import logging
import pathlib
import threading
import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

import account_context
import auth
import codex_quota
import limits
import static_assets
import web_auth
from auth import AuthError
from database import accounts as accounts_db

logger = logging.getLogger("routes.account")

_STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"
_NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _multi_user_only():
    if not account_context.multi_user_enabled():
        raise HTTPException(404, "Not found")


router = APIRouter(dependencies=[Depends(_multi_user_only)])
admin_router = APIRouter(
    prefix="/api/admin",
    dependencies=[Depends(_multi_user_only), Depends(web_auth.require_admin)],
)


async def auth_error_handler(request: Request, exc: AuthError):
    """Registered on the app by main.py: AuthError.code -> HTTP status + JSON."""
    return web_auth.error_response(exc)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

_LOGIN_MESSAGES = {
    "1": "Wrong username or password.",
    "invalid_credentials": "Wrong username or password.",
    "too_many_attempts": "Too many failed attempts. Try again later.",
    "account_disabled": "This account is disabled.",
}


def _login_page(error: str = "", notice: str = "", status: int = 200) -> HTMLResponse:
    page = static_assets.rewrite_static_refs(
        (_STATIC / "login.html").read_text(encoding="utf-8"))
    banner = ""
    if error:
        banner = f'<p class="error">{html.escape(error)}</p>'
    elif notice:
        banner = f'<p class="notice">{html.escape(notice)}</p>'
    return HTMLResponse(page.replace("<!--ERROR-->", banner), status_code=status,
                        headers=_NO_STORE)


def _page(name: str, form: str = "", error: str = "", status: int = 200,
          title: str = "", intro: str = "") -> HTMLResponse:
    page = static_assets.rewrite_static_refs(
        (_STATIC / name).read_text(encoding="utf-8"))
    banner = f'<p class="error">{html.escape(error)}</p>' if error else ""
    # {{TITLE}}/{{INTRO}} (invite page only, T62) are escaped here. The form (with
    # escaped user values) is inserted last, so nothing the user typed can be
    # mistaken for a placeholder.
    page = (page.replace("{{TITLE}}", html.escape(title))
                .replace("{{INTRO}}", html.escape(intro))
                .replace("{{ERROR}}", banner).replace("{{FORM}}", form))
    return HTMLResponse(page, status_code=status, headers=_NO_STORE)


# Texts of the invitation screens (MOBILE-UX 5.1, rows 1-2).
_INVITE_TITLE = "Join BiangBiangMian"
_INVITE_BODY = "Learn Chinese, Spanish or French with a few minutes a day."
_INVITE_BAD_TITLE = "This invitation can't be used"
_INVITE_BAD_BODY = ("It may have expired or already been used. "
                    "Ask the person who invited you for a new link.")


def _inviter_name(invitation: dict) -> str:
    """Display name of the account that created the invitation ('' if unknown)."""
    created_by = invitation.get("created_by")
    inviter = accounts_db.get_account(created_by) if created_by else None
    return (inviter or {}).get("display_name") or ""


def _invite_intro(invitation: dict) -> str:
    name = _inviter_name(invitation)
    lead = f"{name} invited you." if name else "You were invited."
    return f"{lead} {_INVITE_BODY}"


def _pw_field(label: str, name: str, hint: str = "") -> str:
    hint_html = f'<span class="hint">{html.escape(hint)}</span>' if hint else ""
    return f"""<label>{html.escape(label)}
        <span class="pw-row">
          <input type="password" name="{name}" autocomplete="new-password"
                 minlength="{auth.PASSWORD_MIN}" maxlength="{auth.PASSWORD_MAX}" required>
          <button type="button" class="pw-toggle" data-target="{name}" aria-pressed="false">Show</button>
        </span>{hint_html}
      </label>"""


def _invite_form(token: str, username: str = "", display_name: str = "") -> str:
    action = html.escape("/invite/" + quote(token, safe=""), quote=True)
    return f"""<form method="post" action="{action}">
      <label>Name
        <input type="text" name="display_name" autocomplete="name" maxlength="64"
               value="{html.escape(display_name, quote=True)}">
      </label>
      <label>Username
        <input type="text" name="username" autocomplete="username" autocapitalize="none"
               autocorrect="off" spellcheck="false" minlength="2" maxlength="32"
               value="{html.escape(username, quote=True)}" required>
      </label>
      {_pw_field("Password", "password", f"At least {auth.PASSWORD_MIN} characters")}
      {_pw_field("Repeat password", "password2")}
      <button type="submit">Create my account</button>
    </form>"""


def _recover_form(token: str, username: str) -> str:
    action = html.escape("/recover/" + quote(token, safe=""), quote=True)
    # Read-only, unnamed username field: lets password managers file the new
    # password under the right account; it is not submitted.
    return f"""<form method="post" action="{action}">
      <label>Username
        <input type="text" autocomplete="username" value="{html.escape(username, quote=True)}"
               readonly>
      </label>
      <label>New password (at least {auth.PASSWORD_MIN} characters)
        <input type="password" name="password" autocomplete="new-password"
               minlength="{auth.PASSWORD_MIN}" maxlength="{auth.PASSWORD_MAX}" required autofocus>
      </label>
      <label>Repeat new password
        <input type="password" name="password2" autocomplete="new-password"
               minlength="{auth.PASSWORD_MIN}" maxlength="{auth.PASSWORD_MAX}" required>
      </label>
      <button type="submit">Save password</button>
    </form>"""


def _set_session_cookie(response, request: Request, token: str) -> None:
    response.set_cookie(
        web_auth.SESSION_COOKIE, token, max_age=auth.SESSION_ABSOLUTE,
        httponly=True, samesite="lax", path="/",
        secure=web_auth.is_secure(request.scope),
    )


# ---------------------------------------------------------------------------
# Login / logout (the single-user /login in main.py delegates here)
# ---------------------------------------------------------------------------

def login_form(request: Request, error: str = "", reset: int = 0):
    message = _LOGIN_MESSAGES.get(error, "Sign-in failed.") if error else ""
    notice = "Password updated. Please sign in." if reset else ""
    return _login_page(error=message, notice=notice)


def login_submit(request: Request, username: str, password: str):
    try:
        _, token = auth.login(
            username=username, password=password,
            client_key=web_auth.client_key(request.scope),
            user_agent=request.headers.get("user-agent", ""))
    except AuthError as exc:
        # Wrong password and unknown user look the same (also in the log).
        logger.warning("login failed (%s)", exc.code)
        code = "1" if exc.code == "invalid_credentials" else exc.code
        return RedirectResponse(f"/login?error={quote(code, safe='')}", status_code=303)
    response = RedirectResponse("/", status_code=303)
    _set_session_cookie(response, request, token)
    return response


@router.post("/logout")
def logout(request: Request):
    auth.logout(token=request.cookies.get(web_auth.SESSION_COOKIE))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(web_auth.SESSION_COOKIE, path="/")
    # T42: browsers that support it wipe localStorage/sessionStorage/Cache
    # Storage of the origin (account.js clears them itself as a fallback).
    response.headers["Clear-Site-Data"] = '"cache", "storage"'
    return response


# ---------------------------------------------------------------------------
# Invitation and recovery pages
# ---------------------------------------------------------------------------

@router.get("/invite/{token}")
def invite_page(token: str):
    try:
        invitation = auth.inspect_invitation(token=token)
    except AuthError as exc:
        return _page("invite.html", error=exc.message, title=_INVITE_BAD_TITLE,
                     intro=_INVITE_BAD_BODY,
                     status=web_auth.ERROR_STATUS.get(exc.code, 400))
    return _page("invite.html", form=_invite_form(token), title=_INVITE_TITLE,
                 intro=_invite_intro(invitation))


@router.post("/invite/{token}")
def invite_accept(token: str, request: Request, username: str = Form(""),
                  display_name: str = Form(""), password: str = Form(""),
                  password2: str = Form("")):
    def again(message: str, status: int):
        # The invitation is still usable here (it was just inspected or the error
        # is about the form): keep the same title as the first page.
        return _page("invite.html", form=_invite_form(token, username, display_name),
                     error=message, status=status, title=_INVITE_TITLE,
                     intro=_INVITE_BODY)

    if password != password2:
        return again("The two passwords do not match.", 400)
    try:
        account = auth.accept_invitation(
            token=token, username=username, password=password,
            display_name=display_name)
    except AuthError as exc:
        status = web_auth.ERROR_STATUS.get(exc.code, 400)
        if exc.code.startswith("invitation_"):
            return _page("invite.html", error=exc.message, status=status,
                         title=_INVITE_BAD_TITLE, intro=_INVITE_BAD_BODY)
        return again(exc.message, status)
    # Create the learning database now (the middleware would also do it on the
    # first request). A failure propagates: the account exists, creation is retried.
    web_auth.ensure_account_database(web_auth.to_context_account(account))
    try:
        _, session = auth.login(
            username=account["username"], password=password,
            client_key=web_auth.client_key(request.scope),
            user_agent=request.headers.get("user-agent", ""))
    except AuthError:
        return RedirectResponse("/login", status_code=303)
    response = RedirectResponse("/", status_code=303)
    _set_session_cookie(response, request, session)
    return response


@router.get("/recover/{token}")
def recover_page(token: str):
    try:
        account = auth.inspect_recovery(token=token)
    except AuthError as exc:
        return _page("recover.html", error=exc.message,
                     status=web_auth.ERROR_STATUS.get(exc.code, 400))
    return _page("recover.html", form=_recover_form(token, account["username"]))


@router.post("/recover/{token}")
def recover_submit(token: str, password: str = Form(""), password2: str = Form("")):
    try:
        account = auth.inspect_recovery(token=token)
    except AuthError as exc:
        return _page("recover.html", error=exc.message,
                     status=web_auth.ERROR_STATUS.get(exc.code, 400))
    if password != password2:
        return _page("recover.html", form=_recover_form(token, account["username"]),
                     error="The two passwords do not match.", status=400)
    try:
        auth.reset_password(token=token, new_password=password)
    except AuthError as exc:
        status = web_auth.ERROR_STATUS.get(exc.code, 400)
        if exc.code == "recovery_invalid":
            return _page("recover.html", error=exc.message, status=status)
        return _page("recover.html", form=_recover_form(token, account["username"]),
                     error=exc.message, status=status)
    return RedirectResponse("/login?reset=1", status_code=303)


# ---------------------------------------------------------------------------
# Own account
# ---------------------------------------------------------------------------

_PW_LIMIT = 5
_PW_WINDOW = 15 * 60
_pw_attempts: dict[str, collections.deque] = {}
_pw_lock = threading.Lock()


def _password_rate_limit(account_id: str) -> None:
    """At most _PW_LIMIT password-change attempts per account per window."""
    now = time.monotonic()
    with _pw_lock:
        attempts = _pw_attempts.setdefault(account_id, collections.deque())
        while attempts and now - attempts[0] > _PW_WINDOW:
            attempts.popleft()
        if len(attempts) >= _PW_LIMIT:
            raise AuthError("too_many_attempts")
        attempts.append(now)


def _me(request: Request) -> dict:
    account = web_auth.current_account(request)
    if account is None:
        raise HTTPException(401, "Unauthorized")
    return account


def _public_account(a: dict) -> dict:
    return {"id": a["id"], "username": a["username"], "display_name": a["display_name"],
            "is_admin": a["is_admin"], "is_owner": a["is_owner"]}


class PasswordBody(BaseModel):
    current: str
    new: str


# Not on `router` (404 outside multi-user mode): the frontend asks once at boot
# whether accounts exist at all (T42), so single-user mode answers 200.
info_router = APIRouter()


@info_router.get("/api/account")
def get_me(request: Request):
    if not account_context.multi_user_enabled():
        return {"multi_user": False}
    return {**_public_account(_me(request)), "multi_user": True}


@router.post("/api/account/password")
def change_password(body: PasswordBody, request: Request):
    me = _me(request)
    _password_rate_limit(me["id"])
    auth.change_password(
        account_id=me["id"], current=body.current, new=body.new,
        keep_token=request.scope.get("bbm_session_token"))
    return {"ok": True}


@router.get("/api/account/sessions")
def get_sessions(request: Request):
    me = _me(request)
    return {"sessions": auth.list_sessions(
        account_id=me["id"], current_token=request.scope.get("bbm_session_token"))}


@router.post("/api/account/sessions/revoke-others")
def revoke_other_sessions(request: Request):
    me = _me(request)
    n = auth.revoke_all_sessions(
        account_id=me["id"], except_token=request.scope.get("bbm_session_token"))
    return {"revoked": n}


@router.delete("/api/account/sessions/{session_id}")
def revoke_one_session(session_id: str, request: Request):
    me = _me(request)
    if not auth.revoke_session(account_id=me["id"], session_id=session_id):
        raise HTTPException(404, "Session not found")
    return {"ok": True}


@router.post("/api/account/quota-request")
def quota_request(request: Request):
    """'Ask Daniel for more' (T66): today's pending request of the caller (a
    second click returns the existing one) and a message to the owner."""
    me = _me(request)
    if not limits.is_limited():
        raise HTTPException(400, "This account has no AI share limit.")
    if not codex_quota.members_can_use_subscription():
        return JSONResponse(status_code=400, content={
            "code": "codex_quota_off", "detail": "Members do not use the subscription."})
    try:
        req, created = codex_quota.create_request(me["id"])
    except codex_quota.QuotaRequestLimit as e:
        return JSONResponse(status_code=409, content={
            "code": "quota_request_limit", "detail": str(e)})
    if created:
        codex_quota.notify_owner(req, _public_account(me))
    return {"request": req}


# ---------------------------------------------------------------------------
# Admin (never touches learning content)
# ---------------------------------------------------------------------------

class InviteBody(BaseModel):
    note: str = ""


class AdminBody(BaseModel):
    is_admin: bool


class AccountBody(BaseModel):
    username: str
    password: str


def _link(request: Request, path: str, token: str) -> str:
    return web_auth.public_base_url(request) + f"{path}/{token}"


def _login_link(request: Request, username: str, password: str) -> str:
    # The credentials go in the fragment: browsers never send it to the server,
    # so it stays out of server and proxy logs. The trailing "&v=1" keeps the
    # link ending in an alphanumeric: chat apps cut trailing "." etc. off links.
    return (web_auth.public_base_url(request)
            + f"/login#u={quote(username, safe='')}&p={quote(password, safe='')}&v=1")


def _admin_view(a: dict) -> dict:
    # No db_path / files_root: the admin UI has no business with file locations.
    return {
        "id": a["id"], "username": a["username"], "display_name": a["display_name"],
        "is_admin": a["is_admin"], "is_owner": a["is_owner"],
        "disabled": a["disabled_at"] is not None,
        "created_at": a["created_at"], "last_login_at": a["last_login_at"],
    }


def _invitation_view(inv: dict, now: int) -> dict:
    if inv["revoked_at"] is not None:
        status = "revoked"
    elif inv["accepted_at"] is not None:
        status = "accepted"
    elif inv["expires_at"] <= now:
        status = "expired"
    else:
        status = "pending"
    return {**inv, "status": status}


@admin_router.get("/accounts")
def admin_accounts():
    return {"accounts": [_admin_view(a) for a in accounts_db.list_accounts()]}


@admin_router.post("/accounts")
def admin_create_account(body: AccountBody, request: Request):
    me = _me(request)
    account = auth.create_account(
        username=body.username.strip(), password=body.password, created_by=me["id"])
    return {"account": _admin_view(account),
            "link": _login_link(request, account["username"], body.password)}


@admin_router.post("/invitations")
def admin_create_invitation(request: Request, body: InviteBody | None = None):
    me = _me(request)
    invitation, token = auth.create_invitation(
        created_by=me["id"], note=(body.note if body else ""))
    return {"invitation": invitation, "link": _link(request, "/invite", token)}


@admin_router.get("/invitations")
def admin_invitations():
    now = int(time.time())
    return {"invitations": [_invitation_view(i, now) for i in accounts_db.list_invitations()]}


@admin_router.delete("/invitations/{invitation_id}")
def admin_revoke_invitation(invitation_id: str, request: Request):
    me = _me(request)
    if not auth.revoke_invitation(invitation_id=invitation_id, actor_id=me["id"]):
        raise HTTPException(404, "Invitation not found or no longer open")
    return {"ok": True}


def _set_disabled(account_id: str, disabled: bool, request: Request):
    me = _me(request)
    try:
        account = auth.set_disabled(account_id=account_id, disabled=disabled,
                                    actor_id=me["id"])
    except LookupError:
        raise HTTPException(404, "Account not found")
    return _admin_view(account)


@admin_router.post("/accounts/{account_id}/disable")
def admin_disable(account_id: str, request: Request):
    return _set_disabled(account_id, True, request)


@admin_router.post("/accounts/{account_id}/enable")
def admin_enable(account_id: str, request: Request):
    return _set_disabled(account_id, False, request)


@admin_router.post("/accounts/{account_id}/admin")
def admin_set_admin(account_id: str, body: AdminBody, request: Request):
    me = _me(request)
    try:
        account = auth.set_admin(account_id=account_id, is_admin=body.is_admin,
                                 actor_id=me["id"])
    except LookupError:
        raise HTTPException(404, "Account not found")
    return _admin_view(account)


@admin_router.post("/accounts/{account_id}/recovery")
def admin_recovery(account_id: str, request: Request):
    me = _me(request)
    try:
        token = auth.create_recovery(account_id=account_id, created_by=me["id"])
    except LookupError:
        raise HTTPException(404, "Account not found")
    return {"link": _link(request, "/recover", token),
            "expires_in": auth.RECOVERY_TTL}


class MembersSubscriptionBody(BaseModel):
    enabled: bool


def _quota_view(day: str) -> dict:
    """Members with today's Codex share, allowed share and latest request."""
    members = []
    for a in accounts_db.list_accounts():
        if a["is_owner"] or a["disabled_at"] is not None:
            continue
        members.append({
            "id": a["id"], "username": a["username"], "display_name": a["display_name"],
            "share_pct": round(codex_quota.share_pct(a["id"], day), 1),
            "allowed_pct": codex_quota.allowed_pct(a["id"], day),
            "request": accounts_db.latest_quota_request(a["id"], day),
        })
    return {
        "members_use_subscription": codex_quota.members_use_subscription(),
        "daily_pct": codex_quota.daily_pct(),
        "grant_pct": codex_quota.grant_pct(),
        "tokens_per_percent": round(codex_quota.tokens_per_percent()),
        "members": members,
        "requests": codex_quota.pending_requests_today(),
    }


@admin_router.get("/quota")
def admin_quota():
    return _quota_view(limits.today_key())


def _decide_quota(request_id: str, status: str, request: Request):
    me = _me(request)
    req = codex_quota.decide_request(request_id, status, me["id"])
    if req is None:
        raise HTTPException(404, "Request not found or expired")
    return {"request": req}


# Owner only: the share is the owner's subscription, an admin must not grant
# themselves (or anybody) more of it.
@admin_router.post("/quota-requests/{request_id}/approve",
                   dependencies=[Depends(web_auth.require_owner)])
def admin_quota_approve(request_id: str, request: Request):
    return _decide_quota(request_id, "approved", request)


@admin_router.post("/quota-requests/{request_id}/deny",
                   dependencies=[Depends(web_auth.require_owner)])
def admin_quota_deny(request_id: str, request: Request):
    return _decide_quota(request_id, "denied", request)


@admin_router.put("/settings/members-use-subscription",
                  dependencies=[Depends(web_auth.require_owner)])
def admin_set_members_use_subscription(body: MembersSubscriptionBody, request: Request):
    me = _me(request)
    codex_quota.set_members_use_subscription(body.enabled)
    accounts_db.add_audit(actor_id=me["id"], action="members_use_subscription_changed",
                          detail="on" if body.enabled else "off")
    return {"members_use_subscription": body.enabled}


@admin_router.get("/audit")
def admin_audit(limit: int = 100):
    return {"audit": accounts_db.list_audit(limit=max(1, min(limit, 500)))}
