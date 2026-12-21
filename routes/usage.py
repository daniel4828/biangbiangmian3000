"""Admin: AI usage overview and per-account limits (#1859).

Only in multi-user mode (404 otherwise), same guards as routes/account.py's
admin_router. Reading is for admins, changing limits for the owner only (they
cap the owner's subscription and money).
"""
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import usage_limits
import usage_overview
import web_auth
from database import accounts as accounts_db
from routes.account import _multi_user_only

router = APIRouter(
    prefix="/api/admin",
    dependencies=[Depends(_multi_user_only), Depends(web_auth.require_admin)],
)


class LimitsBody(BaseModel):
    # Any: usage_limits validates, so that e.g. true or "5" is refused, not coerced.
    codex_pct: Any = None
    api_usd: Any = None
    tts_chars: Any = None


@router.get("/usage")
def get_usage(range: str = "today", account: str | None = None):
    try:
        return usage_overview.build(range, account or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))


def _audit(request: Request, target_id: str | None, limits: dict) -> None:
    accounts_db.add_audit(
        actor_id=web_auth.current_account(request)["id"], action="usage_limits_changed",
        target_id=target_id, detail=json.dumps(limits, separators=(",", ":")))


# Declared before /{account_id}, which would otherwise match "default".
@router.put("/usage-limits/default", dependencies=[Depends(web_auth.require_owner)])
def set_default_limits(body: LimitsBody, request: Request):
    try:
        usage_limits.set_default(body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    limits = usage_limits.get_default()
    _audit(request, None, limits)
    return {"limits": limits}


@router.put("/usage-limits/{account_id}", dependencies=[Depends(web_auth.require_owner)])
def set_account_limits(account_id: str, body: LimitsBody, request: Request):
    target = accounts_db.get_account(account_id)
    if target is None:
        raise HTTPException(404, "Account not found")
    if target["is_owner"]:
        raise HTTPException(400, "The owner has no limits.")
    try:
        usage_limits.set_account(account_id, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    limits = usage_limits.get_account(account_id)
    _audit(request, account_id, limits)
    return {"limits": limits}
