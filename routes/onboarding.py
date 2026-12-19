"""First-use onboarding of invited members (#1748, T62).

GET  /api/onboarding  whether the 3-step onboarding is needed, plus the facts the
                      home screen needs for its first-use states (has_cards,
                      has_reviews). `needed` is true only for a non-owner account
                      of a multi-user server whose database is still empty and
                      that never finished onboarding: the owner and single-user
                      mode never see it.
POST /api/onboarding  languages + new cards per day + language deck trees, all in
                      one database transaction (database/onboarding.py).
"""
import logging

from fastapi import APIRouter, HTTPException, Request

import account_context
import database
import web_auth

logger = logging.getLogger("routes.onboarding")

router = APIRouter()


def _member_account(request: Request) -> dict | None:
    """The signed-in non-owner account, or None in single-user mode and for the owner."""
    if not account_context.multi_user_enabled():
        return None
    account = web_auth.current_account(request)
    if account is None:
        raise HTTPException(401, "Unauthorized")
    if account["is_owner"]:
        return None
    return account


@router.get("/api/onboarding")
def get_onboarding(request: Request):
    state = database.get_first_use_state()
    result = {"needed": False, "has_cards": state["has_cards"],
              "has_reviews": state["has_reviews"]}
    if _member_account(request) is None:
        return result
    if state["has_entries"] or state["has_reviews"] or state["done"]:
        return result
    langs = database.get_enabled_langs()
    return {**result, "needed": True, "langs": langs,
            "new_per_day": database.get_new_per_day_by_lang(langs)}


@router.post("/api/onboarding")
def post_onboarding(body: dict, request: Request):
    if not account_context.multi_user_enabled():
        raise HTTPException(404, "Not found")
    if web_auth.current_account(request) is None:
        raise HTTPException(401, "Unauthorized")
    if _member_account(request) is None:
        raise HTTPException(403, "Onboarding is only for invited members.")
    state = database.get_first_use_state()
    if state["has_entries"] or state["has_reviews"]:
        # Existing data is never touched by onboarding.
        raise HTTPException(409, "Onboarding is only for new accounts.")

    langs = body.get("langs")
    if not isinstance(langs, list) or not all(isinstance(l, str) for l in langs):
        raise HTTPException(400, "langs must be a list of language codes.")
    new_per_day = body.get("new_per_day")
    if isinstance(new_per_day, bool) or not isinstance(new_per_day, int):
        raise HTTPException(400, "new_per_day must be a number.")
    try:
        database.apply_onboarding(langs, new_per_day)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    langs = database.get_enabled_langs()
    return {"ok": True, "langs": langs,
            "new_per_day": database.get_new_per_day_by_lang(langs)}
