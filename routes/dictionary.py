"""In-app AI dictionary API (#746): a single-turn structured lookup that
replaces pasting words into a chat AI and copying the answer by hand. Every
result is stored (database/dictionary.py) so the /dict page can show a
searchable history. Adding a word from a result goes through the existing
POST /api/add-word-ai — this router never touches cards/entries directly
(#643's "one add pipeline" rule).
"""
import json
import logging
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import ai
import ai_access
import database
import languages
import translator
from routes.utils import ai_disabled

logger = logging.getLogger(__name__)
router = APIRouter()


# Input caps (#1748, review S2): every request costs the owner money, so one
# request must not be able to carry an arbitrarily large prompt. Over the cap
# FastAPI answers 422. The chat keeps only the last 20 messages anyway; 100
# leaves long /quick conversations working.
MAX_QUERY_CHARS = 500
MAX_CHAT_MESSAGE_CHARS = 8000
MAX_CHAT_MESSAGES = 100


MAX_TRANSLATE_CHARS = 5000
_LANG_CODE_RE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2,4})?")


class TranslateRequest(BaseModel):
    text: str = Field(max_length=MAX_TRANSLATE_CHARS)
    target: str
    source: str = "auto"


@router.post("/api/translate")
def translate(body: TranslateRequest):
    """Server-side fallback of the Mac translate window (#1933). Not gated by
    ai_disabled(): Google Translate is not AI."""
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "text required")
    if not _LANG_CODE_RE.fullmatch(body.target):
        raise HTTPException(400, "invalid target language")
    if body.source != "auto" and not _LANG_CODE_RE.fullmatch(body.source):
        raise HTTPException(400, "invalid source language")
    target, source = ("zh-CN" if c == "zh" else c for c in (body.target, body.source))
    try:
        out, detected = translator.translate_detect(text, target, source)
    except Exception as e:  # noqa: BLE001 — every transport failure becomes a 502
        # Privacy (T71): no user text in logs.
        logger.error("translate failed (%d chars, %s->%s): %s",
                     len(text), source, target, type(e).__name__)
        raise HTTPException(502, "Übersetzung fehlgeschlagen")
    return {"text": out, "detected": detected}


class DictLookupRequest(BaseModel):
    query: str = Field(max_length=MAX_QUERY_CHARS)
    lang: str = "zh"
    model: str | None = None
    # Repeat button (#777): ask the same question again and overwrite this
    # stored row instead of adding a second one. Daniel wants only the latest
    # answer in the history — a repeat means "that one was bad", not "keep both".
    replace_id: int | None = None


def _row_to_result(row: dict) -> dict:
    """Shape shared by POST /lookup and GET /history/{id}: the stored row
    plus the parsed JSON blob under "result"."""
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "query": row["query"],
        "lang": row["lang"],
        "result": json.loads(row["result_json"]),
    }


@router.post("/api/dict/warm")
def warm():
    """#1882: Eingabefeld des Wörterbuchs hat den Fokus -> Codex vorwärmen. Kostet keinen AI-Aufruf."""
    if ai_disabled():
        return {"warming": False}
    return {"warming": ai.prewarm_dictionary()}


@router.post("/api/dict/lookup")
def lookup(body: DictLookupRequest):
    query = _validate_request(body)

    try:
        result, model_used = ai.dictionary_lookup(query, lang=body.lang, model=body.model)
    except ValueError as e:
        # Nothing is written on a parse failure — for a repeat that also means
        # the previous (good) answer stays untouched: a bad retry must never
        # destroy what it was meant to improve.
        # Privacy (T71): no query text and no AI text in INFO+ logs.
        logger.error("dict lookup failed (%d chars, lang=%s): %s",
                     len(query), body.lang, type(e).__name__)
        logger.debug("dict lookup failure detail for %r: %s", query, e)
        raise HTTPException(500, str(e))

    result = ai.ensure_components(result, body.lang, body.model)
    return _store(query, body.lang, body.replace_id, result, model_used)


class ChatMessage(BaseModel):
    role: str
    content: str = Field(default="", max_length=MAX_CHAT_MESSAGE_CHARS)


class DictChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(max_length=MAX_CHAT_MESSAGES)
    lang: str = "zh"
    model: str | None = None


def _validate_chat(body: DictChatRequest) -> list[dict]:
    msgs = [{"role": m.role, "content": (m.content or "").strip()} for m in body.messages]
    if any(m["role"] not in ("user", "assistant") for m in msgs):
        raise HTTPException(400, "each message needs role 'user' or 'assistant'")
    msgs = msgs[-20:]
    if not msgs or msgs[-1]["role"] != "user" or not msgs[-1]["content"]:
        raise HTTPException(400, "last message must be a non-empty user message")
    if ai_disabled():
        raise HTTPException(400, "AI is disabled")
    if not languages.is_valid_lang(body.lang):
        raise HTTPException(400, f"language {body.lang!r} is not supported yet (zh/fr/es/en only)")
    return msgs


@router.post("/api/dict/chat")
def chat(body: DictChatRequest):
    """Stateless multi-turn dictionary chat for the /quick panel (#1510)."""
    msgs = _validate_chat(body)
    try:
        data, model_used = ai.dictionary_chat(msgs, lang=body.lang, model=body.model)
    except ValueError as e:
        logger.error("dict chat failed: %s", type(e).__name__)
        logger.debug("dict chat failure detail: %s", e)
        raise HTTPException(500, str(e))
    return _finish_chat(msgs, body.lang, data, model_used)


@router.post("/api/dict/chat-stream")
def chat_stream(body: DictChatRequest):
    """Streaming /quick chat (#1524), same contract as /api/dict/lookup-stream:
    validation errors are plain HTTP errors before the stream starts; deltas
    follow; the answer is parsed and stored only once complete, and a failure
    becomes an `error` event with nothing written. `done` carries exactly the
    body /api/dict/chat would have returned."""
    msgs = _validate_chat(body)
    model_used = ai.dictionary_model(body.model)

    def gen():
        try:
            parts = []
            for delta in ai.dictionary_chat_stream(msgs, lang=body.lang, model=body.model):
                parts.append(delta)
                yield _sse({"type": "delta", "text": delta})
            data = ai.parse_dictionary_chat_response("".join(parts))
            result = _finish_chat(msgs, body.lang, data, model_used)
        except Exception as e:  # noqa: BLE001 — every failure must reach the client as an error event
            logger.error("dict chat (stream) failed: %s", type(e).__name__)
            logger.debug("dict chat (stream) failure detail: %s", e)
            yield _sse(_error_event(e))
            return
        yield _sse({"type": "done", "data": result})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _finish_chat(msgs: list[dict], lang: str, data: dict, model_used: str) -> dict:
    entry = ai.ensure_components(data["entry"], lang, model_used)
    row_id = None
    if entry is not None:
        row_id = _store(msgs[-1]["content"], lang, None, entry, model_used)["id"]

    parts = [data["reply"]] if data["reply"] else []
    if entry is not None:
        head = entry.get("headline") or ""
        head_de = entry.get("headline_de") or ""
        parts.append(f"[Eintrag: {head} — {head_de}]" if head_de else f"[Eintrag: {head}]")
    if data["add"]:
        parts.append(f"[Hinzugefügt: {', '.join(data['add'])}]")
    return {
        "reply": data["reply"],
        "entry": entry,
        "add": data["add"],
        "model": model_used,
        "id": row_id,
        "history_text": "\n".join(parts),
    }


def _validate_request(body: DictLookupRequest) -> str:
    """Shared up-front checks for both lookup endpoints. A bad language is the
    caller's mistake (400, not a 500 from the ValueError later); a missing
    replace_id is checked *before* spending a paid AI call on a repeat that
    could never be stored."""
    query = (body.query or "").strip()
    if not query:
        raise HTTPException(400, "query required")
    if ai_disabled():
        raise HTTPException(400, "AI is disabled")
    if not languages.is_valid_lang(body.lang):
        raise HTTPException(400, f"language {body.lang!r} is not supported yet (zh/fr/es/en only)")
    if body.replace_id is not None and database.get_dict_query(body.replace_id) is None:
        raise HTTPException(404, "not found")
    return query


def _error_event(e: Exception) -> dict:
    """SSE error event; carries `code` only for coded errors (codex_quota, ai_budget_exceeded…)."""
    event = {"type": "error", "detail": ai_access.friendly_error(e) or str(e)}
    code = getattr(e, "code", None)
    if code:
        event["code"] = code
    return event

def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/api/dict/lookup-stream")
def lookup_stream(body: DictLookupRequest):
    """Streaming lookup (#1381). Validation errors are plain HTTP errors raised
    before the stream starts; once streaming, failures arrive as an `error`
    event. The answer is parsed and stored only after the full text is in —
    on any failure nothing is written (a repeat keeps its old answer).
    text/event-stream so GZipMiddleware / the proxy don't buffer the chunks."""
    query = _validate_request(body)
    model_used = ai.dictionary_model(body.model)

    def gen():
        try:
            parts = []
            for delta in ai.dictionary_lookup_stream(query, lang=body.lang, model=body.model):
                parts.append(delta)
                yield _sse({"type": "delta", "text": delta})
            result = ai.parse_dictionary_response("".join(parts))
            result = ai.ensure_components(result, body.lang, body.model)
            record = _store(query, body.lang, body.replace_id, result, model_used)
        except Exception as e:  # noqa: BLE001 — every failure must reach the client as an error event
            logger.error("dict lookup (stream) failed (%d chars, lang=%s): %s",
                         len(query), body.lang, type(e).__name__)
            logger.debug("dict lookup (stream) failure detail for %r: %s", query, e)
            yield _sse(_error_event(e))
            return
        yield _sse({"type": "done", "record": record})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _store(query: str, lang: str, replace_id: int | None, result: dict, model_used: str) -> dict:
    """Save a new row or overwrite replace_id; return the record shape."""
    fields = dict(
        input_lang=result.get("input_lang"),
        kind=result.get("kind"),
        headline=result.get("headline") or None,
        result_json=json.dumps(result, ensure_ascii=False),
        model=model_used,
    )
    if replace_id is not None:
        if not database.update_dict_query(replace_id, **fields):
            raise HTTPException(404, "not found")
        row_id = replace_id
    else:
        row_id = database.save_dict_query(query=query, lang=lang, **fields)
    return _row_to_result(database.get_dict_query(row_id))


class QuickChatSave(BaseModel):
    id: int | None = None
    lang: str = "zh"
    title: str = ""
    turns: list


@router.get("/api/quick-chats")
def quick_chats_list(limit: int = 50):
    return {"items": database.list_quick_chats(limit=limit)}


@router.get("/api/quick-chats/{chat_id}")
def quick_chat_get(chat_id: int):
    chat = database.get_quick_chat(chat_id)
    if chat is None:
        raise HTTPException(404, "not found")
    return chat


@router.put("/api/quick-chats")
def quick_chat_save(body: QuickChatSave):
    """Whole-conversation upsert for the /quick history (#1584)."""
    if not body.turns:
        raise HTTPException(400, "turns must be a non-empty list")
    if not languages.is_valid_lang(body.lang):
        raise HTTPException(400, f"language {body.lang!r} is not supported (zh/fr/es/en only)")
    turns = body.turns[-200:]
    title = (body.title or "").strip()
    if not title:
        first = turns[0].get("user") if isinstance(turns[0], dict) else None
        title = (first or "").strip()[:80]
    saved = database.save_quick_chat(body.id, body.lang, title, turns)
    if saved is None:
        raise HTTPException(404, "not found")
    return saved


@router.delete("/api/quick-chats/{chat_id}")
def quick_chat_delete(chat_id: int):
    if not database.delete_quick_chat(chat_id):
        raise HTTPException(404, "not found")
    return {"ok": True}


@router.get("/api/dict/history")
def history(q: str | None = None, limit: int = 50):
    return {"items": database.list_dict_queries(q=q, limit=limit)}


@router.get("/api/dict/history/{qid}")
def history_item(qid: int):
    row = database.get_dict_query(qid)
    if row is None:
        raise HTTPException(404, "not found")
    return _row_to_result(row)


@router.delete("/api/dict/history/{qid}")
def delete_history_item(qid: int):
    if not database.delete_dict_query(qid):
        raise HTTPException(404, "not found")
    return {"status": "ok"}
