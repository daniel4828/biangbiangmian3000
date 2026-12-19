"""Log privacy, error handling and health check (#1748, T71).

Learning content (words, sentences, queries, answers) and client identifiers
(client_session, op_id) must never reach a log record of level INFO or higher.
Synthetic data only; the AI is stubbed at ai._call_api.
"""
import json
import logging
import time

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient
from unittest.mock import patch

import account_context
import ai
import database
import database.core
import health
import log_privacy
import main
import routes.dictionary
import routes.imports
import routes.review
import routes.utils
import srs
import tts
import web_auth

# Multi-user fixtures (a world with an owner, login helpers).
from test_auth_routes import ORIGIN, PW, logged_in, world  # noqa: F401

SECRET_WORD = "秘密词语甲"
SECRET_PINYIN = "mimicipinyinxyz"
SECRET_DEF = "SECRETDEFINITIONXYZ"
SECRET_QUERY = "SECRETQUERYXYZ"
SECRET_SESSION = "tabSECRETSESSIONxyz"
SECRET_OP = "opSECRETOPERATIONxyz"
SECRET_TEXT = "秘密句子内容不可记录"
SECRET_ADD = "秘密生态词"

CATS = ("listening", "reading", "creating")

client = TestClient(main.app, raise_server_exceptions=False)


def _info_text(caplog) -> str:
    """All records of level INFO and above, formatted with tracebacks."""
    handler = logging.Formatter("%(levelname)s %(name)s %(message)s")
    return "\n".join(handler.format(r) for r in caplog.records
                     if r.levelno >= logging.INFO)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "log.db"))
    database.init_db()
    routes.utils.queue_mgr.invalidate()
    monkeypatch.setattr(srs, "_fuzz_interval", lambda interval: interval)
    database.set_app_setting("again_regen_enabled", "0")
    monkeypatch.setattr(routes.dictionary, "ai_disabled", lambda: False)
    monkeypatch.setattr(routes.imports, "ai_disabled", lambda: False)
    yield tmp_path
    routes.utils.queue_mgr.invalidate()


# --- review -----------------------------------------------------------------

def test_review_logs_ids_not_words_or_client_ids(tmp_db, caplog):
    root = database.get_or_create_deck("Root")
    leaf = database.get_or_create_deck("reading", parent_id=root, category="reading")
    word_id = database.insert_word({"word_zh": SECRET_WORD, "lang": "zh",
                                    "pinyin": SECRET_PINYIN, "definition": SECRET_DEF})
    cid = database.insert_card(word_id, "reading", leaf, state="new",
                               due=database.anki_today().isoformat())
    caplog.set_level(logging.INFO)
    r = client.post("/api/review", params={
        "card_id": cid, "rating": 3, "op_id": SECRET_OP, "client_session": SECRET_SESSION})
    assert r.status_code == 200, r.text
    # replay of the same operation takes the other log path
    r = client.post("/api/review", params={
        "card_id": cid, "rating": 3, "op_id": SECRET_OP, "client_session": SECRET_SESSION})
    assert r.status_code == 200, r.text

    text = _info_text(caplog)
    for secret in (SECRET_WORD, SECRET_PINYIN, SECRET_DEF, SECRET_SESSION, SECRET_OP):
        assert secret not in text
    # the request log line still has path, status and the harmless keys
    assert f"POST /api/review" in text
    assert "→ 200" in text
    assert f"Card #{cid}" in text
    assert "op_id=*" in text and "client_session=*" in text


# --- tts-file ---------------------------------------------------------------

def test_tts_file_failure_logs_length_not_text(tmp_db, caplog, monkeypatch):
    async def boom(text, lang="zh"):
        raise RuntimeError("provider down")

    monkeypatch.setattr(tts, "get_cached_path", boom)
    caplog.set_level(logging.INFO)
    r = client.get("/api/tts-file", params={"text": SECRET_TEXT, "lang": "zh"})
    assert r.status_code == 503
    text = _info_text(caplog)
    assert SECRET_TEXT not in text
    assert "/api/tts-file" in text and "→ 503" in text
    assert "text=*" in text and "lang=zh" in text


# --- dictionary -------------------------------------------------------------

DICT_RESULT = {
    "input_lang": "de", "kind": "word", "headline": SECRET_WORD,
    "headline_pinyin": SECRET_PINYIN, "headline_de": SECRET_DEF,
    "notes": "", "groups": [],
}


def test_dictionary_lookup_does_not_log_the_query(tmp_db, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(ai, "_call_api", return_value=json.dumps(DICT_RESULT, ensure_ascii=False)):
        r = client.post("/api/dict/lookup", json={"query": SECRET_QUERY})
    assert r.status_code == 200, r.text
    text = _info_text(caplog)
    assert SECRET_QUERY not in text
    assert SECRET_WORD not in text and SECRET_DEF not in text


def test_dictionary_failure_does_not_log_the_query(tmp_db, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(ai, "_call_api", return_value="not json at all " + SECRET_DEF):
        r = client.post("/api/dict/lookup", json={"query": SECRET_QUERY})
    assert r.status_code == 500
    text = _info_text(caplog)
    assert SECRET_QUERY not in text and SECRET_DEF not in text


# --- add word ---------------------------------------------------------------

ADD_YAML = f"""- type: word
  date: "08/06"
  simplified: {SECRET_ADD}
  traditional: {SECRET_ADD}
  pinyin: {SECRET_PINYIN}
  english: {SECRET_DEF}
  german: Geheimwort
  definition_zh: 秘密定义
  pos: noun
  hsk: "5"
  register: formal_written
  note: |
    geheime Notiz
  examples:
    - zh: {SECRET_TEXT}
      pinyin: x
      english: secret sentence
      de: geheimer Satz
"""


def test_add_word_does_not_log_the_word_or_its_content(tmp_db, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(ai, "_call_api", return_value=ADD_YAML):
        r = client.post("/api/add-word-ai", json={"word_zh": SECRET_ADD})
        assert r.status_code == 200, r.text
        body = r.json()
        if "job_id" in body:
            for _ in range(200):
                job = client.get(f"/api/add-word-ai/progress/{body['job_id']}").json()
                if job["status"] != "running":
                    break
                time.sleep(0.05)
            else:
                pytest.fail("add-word job never finished")
    text = _info_text(caplog)
    for secret in (SECRET_ADD, SECRET_PINYIN, SECRET_DEF, SECRET_TEXT):
        assert secret not in text


def test_add_word_failure_does_not_log_the_word(tmp_db, caplog):
    caplog.set_level(logging.INFO)
    with patch.object(ai, "_call_api", return_value="no yaml here " + SECRET_DEF):
        r = client.post("/api/add-word-ai", json={"word_zh": SECRET_ADD})
        assert r.status_code == 200, r.text
        body = r.json()
        for _ in range(200):
            if "job_id" not in body:
                break
            job = client.get(f"/api/add-word-ai/progress/{body['job_id']}").json()
            if job["status"] != "running":
                break
            time.sleep(0.05)
    text = _info_text(caplog)
    assert SECRET_ADD not in text and SECRET_DEF not in text


def test_import_validation_skip_does_not_log_the_word(tmp_db, caplog):
    import importer
    root = database.get_or_create_deck("Root")
    content = (f"- type: word\n  simplified: \"{SECRET_WORD}/{SECRET_ADD}\"\n"
               "  pinyin: x\n  english: y\n")
    caplog.set_level(logging.INFO)
    result = importer.import_yaml_content(content, root)
    assert result["skipped_invalid"] == 1
    text = _info_text(caplog)
    assert SECRET_WORD not in text and SECRET_ADD not in text
    assert "SKIP" in text  # still reported, by reason and count


def test_form_card_failure_logs_the_entry_id_not_the_word(tmp_db, caplog, monkeypatch):
    import irregular_cards
    monkeypatch.setattr(database, "get_word", lambda wid: {"word_zh": SECRET_WORD, "lang": "es"})
    monkeypatch.setattr(irregular_cards.verb_grammar, "has", lambda lang: True)
    monkeypatch.setattr(irregular_cards.verb_slots, "split_form_card_word", lambda w, lang: None)
    monkeypatch.setattr(irregular_cards.verb_slots, "irregular_card_plan",
                        lambda w, lang: [{"word_zh": SECRET_ADD, "tense": "pres"}])
    monkeypatch.setattr(database, "live_creating_card",
                        lambda wid: {"deck_id": 1, "due": "2026-01-01"})
    monkeypatch.setattr(database, "get_word_by_zh", lambda w, lang: None)
    monkeypatch.setattr(irregular_cards, "_is_parked", lambda card, marker: False)

    def boom(*a, **k):
        raise RuntimeError(f"cannot create {SECRET_ADD}")

    monkeypatch.setattr(irregular_cards, "_create_form_card", boom)
    caplog.set_level(logging.INFO)
    assert irregular_cards.create_cards_for_verb(4711) == []
    text = _info_text(caplog)
    assert SECRET_ADD not in text and SECRET_WORD not in text
    assert "4711" in text


# --- API docs off in multi-user mode ------------------------------------------

def test_api_docs_are_disabled_in_multi_user_mode(monkeypatch):
    from fastapi import FastAPI
    monkeypatch.delenv("MULTI_USER", raising=False)
    assert main._api_docs_kwargs() == {}
    assert TestClient(FastAPI(**main._api_docs_kwargs())).get("/docs").status_code == 200

    monkeypatch.setenv("MULTI_USER", "1")
    kwargs = main._api_docs_kwargs()
    assert kwargs == {"docs_url": None, "redoc_url": None, "openapi_url": None}
    c = TestClient(FastAPI(**kwargs))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


# --- request log: query redaction, path templates, tokens -------------------

def test_redact_query_allow_list():
    q = log_privacy.redact_query({"deck_id": "3", "text": "geheim", "rating": "3",
                                  "q": "x", "category": "reading",
                                  "client_session": "abc", "limit": "bad value!"})
    assert q.startswith("?")
    assert "deck_id=3" in q and "rating=3" in q and "category=reading" in q
    assert "text=*" in q and "q=*" in q and "client_session=*" in q
    assert "limit=*" in q          # allow-listed key, but the value looks unsafe
    assert "geheim" not in q and "abc" not in q
    assert log_privacy.redact_query({}) == ""


def test_request_log_has_method_path_status_and_duration(tmp_db, caplog):
    caplog.set_level(logging.INFO)
    r = client.delete("/api/word/999999")
    text = _info_text(caplog)
    assert r.status_code in (200, 404)
    assert "DELETE /api/word/" in text   # route template or the path with its id
    assert f"→ {r.status_code}" in text
    assert "ms)" in text


def test_request_path_hides_tokens():
    class Req:
        class url:  # noqa: N801
            path = "/invite/SECRETTOKENxyz"
        scope = {}
    assert log_privacy.request_path(Req) == "/invite/…"


def test_safe_purpose_and_clip_action():
    assert log_privacy.safe_purpose(f"regen:{SECRET_WORD}") == "regen"
    assert log_privacy.safe_purpose("dictionary") == "dictionary"
    assert log_privacy.safe_purpose(None) == ""
    assert log_privacy.clip_action("打开浏览 [openBrowse]") == "openBrowse"
    assert log_privacy.clip_action("SECRETLABEL") == "<text 11 chars>"
    assert "SECRET" not in log_privacy.clip_action("x" * 5000 + "SECRET")


# --- debug level ------------------------------------------------------------

def test_debug_is_refused_in_multi_user_mode_unless_allowed():
    assert log_privacy.effective_level({}) == "INFO"
    assert log_privacy.effective_level({"LOG_LEVEL": "debug"}) == "DEBUG"
    assert log_privacy.effective_level({"LOG_LEVEL": "debug", "MULTI_USER": "1"}) == "INFO"
    assert log_privacy.effective_level(
        {"LOG_LEVEL": "debug", "MULTI_USER": "1", "LOG_ALLOW_DEBUG_CONTENT": "1"}) == "DEBUG"
    assert log_privacy.effective_level({"LOG_LEVEL": "WARNING", "MULTI_USER": "1"}) == "WARNING"


# --- /api/log ---------------------------------------------------------------

def test_ui_click_log_stores_only_the_action_name(caplog):
    caplog.set_level(logging.INFO)
    r = client.post("/api/log", json={"action": "秘密词语 [openWordDetail]"})
    assert r.status_code == 200
    r = client.post("/api/log", json={"action": SECRET_TEXT})
    assert r.status_code == 200
    text = _info_text(caplog)
    assert "openWordDetail" in text
    assert SECRET_TEXT not in text and "秘密词语" not in text
    assert "<text" in text


def test_ui_click_log_rejects_oversized_bodies():
    r = client.post("/api/log", json={"action": "x" * 501})
    assert r.status_code == 422


# --- unhandled errors -------------------------------------------------------

def test_unhandled_exception_returns_json_with_error_id_logged_at_error(caplog, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(health, "run_checks", boom)
    caplog.set_level(logging.INFO)
    r = client.get("/api/health")
    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "internal_error"
    assert body["detail"] == "Something went wrong. Please try again."
    error_id = body["error_id"]
    assert error_id and len(error_id) >= 6
    errors = [rec for rec in caplog.records
              if rec.levelno >= logging.ERROR and error_id in rec.getMessage()]
    assert errors, "the error_id must be in an ERROR log record"
    assert errors[0].exc_info is not None  # the traceback is logged


def test_intentional_http_errors_are_not_touched(tmp_db):
    r = client.post("/api/dict/lookup", json={"query": "   "})
    assert r.status_code == 400
    assert "error_id" not in r.text


# --- health -----------------------------------------------------------------

def test_health_shape_and_no_personal_data(tmp_db, monkeypatch):
    monkeypatch.setattr(health, "_free_mb", lambda path: 5000)
    start = time.perf_counter()
    r = client.get("/api/health")
    elapsed = time.perf_counter() - start
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"status", "version", "checks"}
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"accounts_db", "owner_db", "disk_free_mb"}
    assert body["checks"]["owner_db"] == "ok"
    assert body["checks"]["disk_free_mb"] == 5000
    assert str(tmp_db) not in r.text
    assert elapsed < 1.0  # generous for CI; the check itself is a few ms


def test_health_degraded_on_low_disk(tmp_db, monkeypatch):
    monkeypatch.setattr(health, "_free_mb", lambda path: 100)
    body = client.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["disk_free_mb"] == 100


def test_health_degraded_when_database_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "missing.db"))
    monkeypatch.setattr(health, "_free_mb", lambda path: 5000)
    body = client.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["owner_db"] == "fail"


def test_health_is_public_in_multi_user_mode(world):  # noqa: F811
    assert web_auth.is_public("/api/health")
    c = TestClient(main.app, follow_redirects=False)  # no session
    r = c.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["checks"]["accounts_db"] == "ok"
    assert body["checks"]["owner_db"] == "ok"
    assert "alice" not in r.text and "Alice" not in r.text


def test_health_degraded_when_the_owner_database_is_gone(world, monkeypatch):  # noqa: F811
    import os
    os.remove(world["db_path"])
    c = TestClient(main.app, follow_redirects=False)
    body = c.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["owner_db"] == "fail"


# --- multi-user: account id in the request log and the buffer ---------------

def test_multi_user_request_log_has_account_id_and_no_content(world, caplog):  # noqa: F811
    alice = logged_in("alice", PW)
    caplog.set_level(logging.INFO)
    r = alice.post("/api/decks", params={"name": "GeheimesDeck"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    text = _info_text(caplog)
    assert "GeheimesDeck" not in text
    assert "POST /api/decks" in text
    assert f"acct={world['id']}" in text


def test_ring_buffer_entries_carry_the_account_id(world):  # noqa: F811
    ctx = web_auth.to_context_account(world)
    marker = "buffer-marker-line"
    with account_context.use(ctx):
        logging.getLogger("test_log_privacy").warning(marker)
    lines = [ln for ln in main._log_buffer_handler.buffer if marker in ln]
    assert lines and f"[{world['id']}]" in lines[-1]


def test_click_logger_never_sends_element_text():
    """The UI click logger posted the clicked element's text (a word, a sentence)
    to /api/log. It may only send the function name, id or tag (#1748, T71)."""
    src = open("static/js/misc.js", encoding="utf-8").read()
    start = src.index("document.addEventListener('click', function(e) {")
    block = src[start:src.index("}, true);", start)]
    assert "/api/log" in block
    assert "textContent" not in block and "innerText" not in block
