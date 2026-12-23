"""GPT-Backend-Einstellung (#1582): bezahlte API oder ChatGPT/Codex-Abo.

Owner only (#1911): API keys and the Codex sign-in under /api/admin/ai-access.
"""
import logging

import account_context
import ai
import ai_access
import codex_login
import codex_sub
import database
import web_auth
from database import accounts as accounts_db
from fastapi import APIRouter, Depends, HTTPException, Request

logger = logging.getLogger(__name__)
router = APIRouter()
_OWNER_ONLY = [Depends(web_auth.require_owner)]


def _is_owner(request: Request) -> bool:
    """Single-user mode: the one user is the owner."""
    if not account_context.multi_user_enabled():
        return True
    account = web_auth.current_account(request)
    return bool(account and account["is_owner"])


def _state(request: Request) -> dict:
    # The Codex subscription is the owner's: other accounts neither see its
    # login status nor can pick it (T41). They always get the API backend.
    owner = _is_owner(request)
    return {
        "gpt_backend": ai.gpt_backend(),
        "options": list(ai.GPT_BACKENDS) if owner else ["api"],
        "codex": codex_sub.login_status() if owner else None,
    }


@router.get("/api/ai-backend")
def get_ai_backend(request: Request):
    return _state(request)


@router.put("/api/ai-backend")
def put_ai_backend(request: Request, body: dict):
    value = body.get("gpt_backend")
    if value not in ai.GPT_BACKENDS:
        raise HTTPException(400, f"gpt_backend must be one of {list(ai.GPT_BACKENDS)}")
    if value == "subscription":
        web_auth.require_owner(request)  # 403 for everyone else
    database.set_app_setting("gpt_backend", value)
    return _state(request)


# ── AI access (#1911) ───────────────────────────────────────────────────────

def _audit(request: Request, action: str, detail: str = "") -> None:
    """Multi-user mode only; single-user mode has no accounts. Never the key."""
    account = web_auth.current_account(request)
    if account:
        accounts_db.add_audit(actor_id=account["id"], action=action, detail=detail)


@router.get("/api/admin/ai-access", dependencies=_OWNER_ONLY)
def get_ai_access():
    return {"keys": ai_access.key_overview(),
            "codex": {"installed": codex_sub.codex_bin() is not None,
                      "login": codex_login.status()}}


@router.post("/api/admin/ai-access/check", dependencies=_OWNER_ONLY)
def check_ai_access(body: dict):
    target = body.get("target")
    if target == "codex":
        return codex_login.check()
    if isinstance(target, str) and target in ai_access.PROVIDERS:
        return ai_access.check_key(target)
    raise HTTPException(400, "Unknown target.")


@router.put("/api/admin/ai-access/keys/{provider}", dependencies=_OWNER_ONLY)
def put_ai_key(provider: str, request: Request, body: dict):
    if provider not in ai_access.PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    key = body.get("key")
    if not isinstance(key, str):
        raise HTTPException(400, "That does not look like an API key.")
    try:
        check = ai_access.save_key(provider, key)
    except (ValueError, ai_access.KeyRejected) as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        logger.error("API key for %s could not be saved: %s", provider, type(e).__name__)
        raise HTTPException(500, "The key could not be saved on the server.")
    _audit(request, "ai_key_changed", provider)
    return {"keys": ai_access.key_overview(), "check": check}


@router.post("/api/admin/ai-access/codex-login", dependencies=_OWNER_ONLY)
def start_codex_login(request: Request, body: dict):
    # An explicit field, so that an empty request never starts a process.
    if body.get("start") is not True:
        raise HTTPException(400, 'Send {"start": true} to start the sign-in.')
    try:
        state = codex_login.start()
    except codex_sub.CodexError as e:
        raise HTTPException(400, str(e))
    _audit(request, "codex_login_started")
    return state


@router.get("/api/admin/ai-access/codex-login", dependencies=_OWNER_ONLY)
def get_codex_login():
    return codex_login.status()


@router.delete("/api/admin/ai-access/codex-login", dependencies=_OWNER_ONLY)
def cancel_codex_login():
    return codex_login.cancel()
