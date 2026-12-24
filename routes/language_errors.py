"""Language errors of the owner (#1935): view, manual analysis, ingest token.

Owner only. The ingest path additionally accepts the write-only bearer token
(web_auth.WebAuthMiddleware)."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import account_context
import database
import language_errors
import web_auth

router = APIRouter(dependencies=[Depends(web_auth.require_owner)])


class AnalyzeBody(BaseModel):
    lang: str = ""


class IngestBody(BaseModel):
    # Any: language_errors.ingest validates per item and skips unusable ones.
    errors: list[Any] = Field(max_length=500)


def _check_lang(lang: str) -> None:
    if not language_errors.is_supported(lang):
        raise HTTPException(400, "Unknown language.")


@router.get("/api/language-errors")
def get_language_errors(lang: str = "zh"):
    _check_lang(lang)
    return language_errors.view(lang)


def _analyze_in_background(lang: str) -> None:
    with database.request_action():
        try:
            language_errors.run_analysis(lang, claimed=True)
        except Exception:  # noqa: BLE001 - run_analysis has logged and stored it
            pass


@router.post("/api/language-errors/analyze")
def analyze(body: AnalyzeBody):
    _check_lang(body.lang)
    if not database.language_error_stats(body.lang)["count"]:
        raise HTTPException(400, "There are no errors to analyse.")
    # claimed before the thread starts, so two clicks cannot both get through
    if not language_errors.claim(body.lang):
        raise HTTPException(409, "The analysis is already running.")
    try:
        account_context.spawn(_analyze_in_background, args=(body.lang,))
    except BaseException:
        language_errors.release(body.lang)
        raise
    return JSONResponse(status_code=202, content={"started": True})


@router.post("/api/language-errors/token")
def create_token(request: Request):
    return {"token": language_errors.create_token(),
            "ingest_url": web_auth.public_base_url(request) + language_errors.INGEST_PATH}


@router.post(language_errors.INGEST_PATH)
def ingest(body: IngestBody):
    return language_errors.ingest(body.errors)
