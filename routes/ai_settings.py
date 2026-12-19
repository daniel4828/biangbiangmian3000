"""GPT-Backend-Einstellung (#1582): bezahlte API oder ChatGPT/Codex-Abo."""
import account_context
import ai
import codex_sub
import database
import web_auth
from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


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
