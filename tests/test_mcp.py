"""MCP server (#1864): protocol and tools of routes/mcp.py.

The dispatcher is called directly (no authentication involved) on a temporary
single-user database; only the HTTP tests switch MULTI_USER on.
Isolation: database.core.DB_PATH is patched (NOT database.DB_PATH).
No network, no AI.
"""
import json
import random
import threading
import time
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import account_context
import database
import database.core
import routes.imports
import routes.mcp as mcp
import routes.review
import routes.utils

VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
TOOL_NAMES = ["get_overview", "get_due_cards", "submit_reviews", "undo_last_review",
              "get_word", "search_words", "add_words", "get_add_status", "restart_word",
              "update_word", "manage_card", "delete_word"]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    path = tmp_path / "mcp.db"
    monkeypatch.setattr(database.core, "DB_PATH", str(path))
    database.init_db()
    routes.utils.queue_mgr.clear_all()
    yield path
    routes.utils.queue_mgr.clear_all()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def rpc(method, params=None, req_id=1):
    msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return mcp.handle_message(msg)


def call(name, **arguments):
    """(result object, isError) of one tool call."""
    status, body = rpc("tools/call", {"name": name, "arguments": arguments})
    assert status == 200
    result = body["result"]
    return json.loads(result["content"][0]["text"]), result["isError"]


def ok(name, **arguments):
    result, is_error = call(name, **arguments)
    assert not is_error, result
    return result


def add_card(word, lang="zh", category="listening"):
    day = database.anki_today().isoformat()
    daily_id, _ = database.get_or_create_daily_deck(day, lang)
    leaf = database.get_or_create_category_decks(daily_id, day)
    word_id = database.insert_word({"word_zh": word, "lang": lang, "pinyin": "pin",
                                    "definition": f"meaning of {word}"})
    card_id = database.insert_card(word_id, category, leaf[category], state="new", due=day)
    return word_id, card_id


def make_review_card(card_id):
    today = database.anki_today()
    database.update_card(card_id, state="review", due=today.isoformat(), step_index=0,
                         interval=20, ease=2.5, repetitions=5, lapses=0,
                         stability=20.0, difficulty=5.0,
                         last_review=(today - timedelta(days=20)).isoformat())


def review_id(card_id):
    return f"{card_id}-{database.card_version(database.get_card(card_id))}"


def review_logs(card_id):
    conn = database.get_db()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM review_log WHERE card_id=?", (card_id,)).fetchall()]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

def test_legacy_handshake():
    status, body = rpc("initialize", {"protocolVersion": "2025-06-18"})
    result = body["result"]
    assert status == 200
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "biangbiangmian"
    assert result["capabilities"] == {"tools": {}}
    assert result["instructions"]
    assert "resultType" not in result and "_meta" not in result
    assert rpc("initialize", {"protocolVersion": "1999-01-01"})[1]["result"][
        "protocolVersion"] == "2025-11-25"
    assert rpc("ping")[1]["result"] == {}


def test_modern_discover_and_tools_list():
    meta = {"_meta": {VERSION_KEY: "2026-07-28"}}
    status, body = rpc("server/discover", meta)
    result = body["result"]
    assert status == 200
    assert result["supportedVersions"][0] == "2026-07-28"
    assert len(result["supportedVersions"]) == 4
    assert result["resultType"] == "complete"
    assert result["cacheScope"] == "private" and result["ttlMs"] == 3600000
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "biangbiangmian"

    result = rpc("tools/list", meta)[1]["result"]
    assert result["resultType"] == "complete" and result["ttlMs"] == 3600000

    status, body = rpc("nope", meta)
    assert status == 404 and body["error"]["code"] == -32601


def test_unsupported_version_and_unknown_method():
    status, body = rpc("tools/list", {"_meta": {VERSION_KEY: "2030-01-01"}})
    assert status == 400
    assert body["error"]["code"] == -32022
    assert body["error"]["data"]["requested"] == "2030-01-01"
    assert body["error"]["data"]["supported"][0] == "2026-07-28"
    status, body = rpc("nope")
    assert status == 200 and body["error"]["code"] == -32601


def test_notifications_responses_and_batches():
    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert mcp.handle_message(note) == (202, None)
    assert mcp.handle_message({"jsonrpc": "2.0", "id": 1, "result": {}}) == (202, None)
    assert mcp.handle_payload([note, note]) == (202, None)
    status, answers = mcp.handle_payload(
        [note, {"jsonrpc": "2.0", "id": 7, "method": "ping"}])
    assert status == 200 and [a["id"] for a in answers] == [7]
    assert mcp.handle_payload([note] * 21)[0] == 400
    assert mcp.handle_payload([])[0] == 400
    status, body = mcp.handle_message("hello")
    assert status == 400 and body["error"]["code"] == -32600


def test_tools_list_schema():
    result = rpc("tools/list")[1]["result"]
    assert [t["name"] for t in result["tools"]] == TOOL_NAMES
    assert "ttlMs" not in result
    for tool in result["tools"]:
        assert tool["title"] and tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema.get("required", [])) <= set(schema["properties"])
        assert set(tool["annotations"]) == {
            "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}


@pytest.mark.parametrize("name,arguments", [
    ("get_due_cards", {}),
    ("get_due_cards", {"lang": "xx"}),
    ("get_due_cards", {"lang": "zh", "limit": True}),
    ("get_due_cards", {"lang": "zh", "limit": 51}),
    ("get_due_cards", {"lang": "zh", "extra": 1}),
    ("submit_reviews", {"reviews": []}),
    ("submit_reviews", {"reviews": [{"review_id": "1-000000000000", "rating": "great"}]}),
    ("add_words", {"words": ["x" * 101], "lang": "zh"}),
])
def test_invalid_arguments(db, name, arguments):
    # A tool error, not a protocol error: the model reads it and corrects itself.
    result, is_error = call(name, **arguments)
    assert is_error and result["error"].startswith("Invalid arguments")


def test_unknown_tool(db):
    status, body = rpc("tools/call", {"name": "nope", "arguments": {}})
    assert status == 200 and body["error"]["code"] == -32602


def test_learning_step_later_today_is_not_due_yet(db):
    _, card_id = add_card("生态")
    rid = ok("get_due_cards", lang="zh")["cards"][0]["review_id"]
    assert ok("submit_reviews", reviews=[{"review_id": rid, "rating": "again"}])["saved"] == 1
    assert database.get_card(card_id)["state"] == "learning"
    assert ok("get_due_cards", lang="zh")["total_due"] == 0


def test_integral_float_is_accepted(db):
    assert ok("get_due_cards", lang="zh", limit=3.0)["returned"] == 0


def test_internal_error_does_not_leak(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("very private content")

    monkeypatch.setattr(database, "search_entries", boom)
    result, is_error = call("search_words", query="x")
    assert is_error
    assert result["error"].startswith("Internal error (id ")
    assert "private" not in result["error"]


# ---------------------------------------------------------------------------
# Studying
# ---------------------------------------------------------------------------

def test_due_cards_per_language(db):
    _, zh_card = add_card("学习")
    _, es_card = add_card("aprender", lang="es")
    zh = ok("get_due_cards", lang="zh")
    assert [c["card_id"] for c in zh["cards"]] == [zh_card]
    card = zh["cards"][0]
    assert card["word"] == "学习" and card["review_id"] == review_id(zh_card)
    assert set(card["if_rated"]) == {"again", "hard", "good", "easy"}
    assert "definition_de" not in card  # empty fields are left out
    es = ok("get_due_cards", lang="es")
    assert [c["card_id"] for c in es["cards"]] == [es_card]
    assert ok("get_due_cards", lang="es", category="creating")["total_due"] == 0

    overview = ok("get_overview")
    due = {entry["lang"]: entry["due"] for entry in overview["languages"]}
    assert due["zh"]["new"] == 1 and due["es"]["new"] == 1
    assert "fr" not in due  # switched off by default


def test_submit_saves_like_the_app(db):
    _, mine = add_card("学习")
    _, theirs = add_card("工作")
    make_review_card(mine)
    make_review_card(theirs)

    random.seed(5)
    out = ok("submit_reviews", reviews=[
        {"review_id": review_id(mine), "rating": "good", "note": "tones"}])
    random.seed(5)
    routes.review.submit_review(card_id=theirs, rating=3)

    assert out["saved"] == 1 and out["failed"] == 0
    assert out["results"][0]["status"] == "saved"
    a, b = database.get_card(mine), database.get_card(theirs)
    assert len(review_logs(mine)) == 1 and review_logs(mine)[0]["rating"] == 3
    assert a["state"] == b["state"] == "review"
    assert a["stability"] == pytest.approx(b["stability"])
    assert a["difficulty"] == pytest.approx(b["difficulty"])
    assert a["repetitions"] == b["repetitions"]
    assert a["interval"] == pytest.approx(b["interval"], rel=0.2)
    assert a["next_note"] == "tones"


def test_retry_and_different_rating(db):
    _, card_id = add_card("学习")
    rid = review_id(card_id)
    ok("submit_reviews", reviews=[{"review_id": rid, "rating": "good"}])

    again = ok("submit_reviews", reviews=[{"review_id": rid, "rating": "good"}])
    assert again["results"][0]["status"] == "already_saved"
    assert len(review_logs(card_id)) == 1

    other = ok("submit_reviews", reviews=[{"review_id": rid, "rating": "easy"}])
    assert other["failed"] == 1
    assert "already rated differently" in other["results"][0]["error"]
    assert len(review_logs(card_id)) == 1


def test_stale_review_id(db):
    _, card_id = add_card("学习")
    out = ok("submit_reviews",
             reviews=[{"review_id": f"{card_id}-000000000000", "rating": "good"}])
    assert "card changed" in out["results"][0]["error"]
    assert review_logs(card_id) == []


def test_bad_items_do_not_stop_good_ones_and_queue_is_invalidated(db, monkeypatch):
    _, first = add_card("一")
    _, second = add_card("二")
    _, suspended = add_card("三")
    database.suspend_card(suspended)
    calls = []
    monkeypatch.setattr(mcp._queue_mgr, "invalidate", lambda *a: calls.append(a))

    out = ok("submit_reviews", reviews=[
        {"review_id": review_id(first), "rating": "again"},
        {"review_id": "nonsense", "rating": "good"},
        {"review_id": "999999-000000000000", "rating": "good"},
        {"review_id": review_id(suspended), "rating": "good"},
        {"review_id": review_id(second), "rating": "good"},
    ])

    assert out["saved"] == 2 and out["failed"] == 3
    assert [r["status"] for r in out["results"]] == [
        "saved", "error", "error", "error", "saved"]
    assert len(calls) == 1
    assert review_logs(suspended) == []


def test_undo_then_rate_differently(db):
    _, card_id = add_card("学习")
    rid = review_id(card_id)
    ok("submit_reviews", reviews=[{"review_id": rid, "rating": "good"}])

    undone = ok("undo_last_review")
    assert undone["undone_word"] == "学习" and undone["state"] == "new"
    assert undone["review_id"] == rid and undone["remaining"] == 0

    out = ok("submit_reviews", reviews=[{"review_id": rid, "rating": "easy"}])
    assert out["results"][0]["status"] == "saved"
    assert [log["rating"] for log in review_logs(card_id)] == [4]
    retry = ok("submit_reviews", reviews=[{"review_id": rid, "rating": "easy"}])
    assert retry["results"][0]["status"] == "already_saved"

    ok("undo_last_review")
    result, is_error = call("undo_last_review")
    assert is_error and "Nothing to undo" in result["error"]


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_generation(db, monkeypatch):
    def generate(word_zh, lang, deck_id, due_offset_days, to_list):
        if word_zh == "坏":
            raise ValueError("AI returned invalid YAML")
        if word_zh == "空":
            return {"imported": 0, "word_zh": word_zh, "word_id": None}
        word_id = database.insert_word({"word_zh": word_zh, "lang": lang})
        return {"imported": 1, "word_zh": word_zh, "word_id": word_id}

    monkeypatch.setattr(routes.imports, "ai_disabled", lambda: False)
    monkeypatch.setattr(routes.imports, "_generate_and_import_word", generate)


def test_add_words(fake_generation):
    results = ok("add_words", words=["生态", "坏", "空", "hello"], lang="zh")["results"]
    by_input = {r["input"]: r for r in results}
    assert by_input["生态"]["status"] == "added"
    assert by_input["生态"]["word_id"] == database.get_word_by_zh("生态", "zh")["id"]
    assert by_input["坏"]["status"] == "error"
    assert by_input["空"]["status"] == "error"    # never claim success
    assert by_input["hello"]["status"] == "error"  # not Chinese


def test_add_words_still_running(db, monkeypatch):
    release = threading.Event()

    def slow(word_zh, lang, deck_id, due_offset_days, to_list):
        release.wait(5)
        return {"imported": 1, "word_zh": word_zh, "word_id": 1}

    monkeypatch.setattr(routes.imports, "ai_disabled", lambda: False)
    monkeypatch.setattr(routes.imports, "_generate_and_import_word", slow)
    monkeypatch.setattr(mcp, "_ADD_WAIT_SECONDS", 0)

    first = ok("add_words", words=["生态"], lang="zh")["results"][0]
    assert first["status"] == "running"
    release.set()
    for _ in range(100):
        state = ok("get_add_status", job_ids=[first["job_id"]])["results"][0]
        if state["status"] != "running":
            break
        time.sleep(0.05)
    assert state["status"] == "added"
    assert ok("get_add_status", job_ids=["nope"])["results"][0]["status"] == "unknown"


def test_add_existing_word_needs_confirmation(fake_generation):
    _, card_id = add_card("学习")
    make_review_card(card_id)
    result = ok("add_words", words=["学习"], lang="zh")["results"][0]
    assert result["status"] == "exists_needs_confirmation"
    assert result["reviews_discarded"] == 5 and result["current_decks"]
    assert database.get_card(card_id)["state"] == "review"  # nothing changed


def test_add_words_is_not_destructive(db):
    tools = {t["name"]: t for t in rpc("tools/list")[1]["result"]["tools"]}
    assert tools["add_words"]["annotations"]["destructiveHint"] is False
    assert tools["restart_word"]["annotations"]["destructiveHint"] is True
    result, is_error = call("add_words", words=["学习"], lang="zh", reset_existing=True)
    assert is_error and result["error"].startswith("Invalid arguments")


def test_restart_word(fake_generation):
    _, card_id = add_card("学习")
    make_review_card(card_id)
    result = ok("restart_word", word=" 学习 ", lang="zh")
    assert result["status"] == "reset" and result["reviews_discarded"] == 5
    assert database.get_card(card_id)["state"] == "new"


def test_restart_word_unknown_word(db, monkeypatch):
    generated = []
    monkeypatch.setattr(routes.imports, "ai_disabled", lambda: False)
    monkeypatch.setattr(routes.imports, "_generate_and_import_word",
                        lambda *a: generated.append(a))
    result, is_error = call("restart_word", word="生态", lang="zh")
    assert is_error and result["error"] == "Word not found; use add_words"
    assert generated == []
    assert database.get_word_by_zh("生态", "zh") is None


def test_get_search_and_update_word(db):
    word_id, card_id = add_card("学习")
    assert ok("search_words", query="学")["words"][0]["word_id"] == word_id

    out = ok("update_word", word_id=word_id, definition_en="to study", hsk_level=1,
             add_examples=[{"text": "我学习中文。", "translation_de": "Ich lerne Chinesisch."}])
    assert out["definition_en"] == "to study" and out["hsk_level"] == 1
    assert out["examples"][0]["text"] == "我学习中文。"
    assert "cards" not in out

    full = ok("get_word", word_id=word_id)
    assert full["cards"][0]["card_id"] == card_id
    assert "conjugations" not in full
    assert call("get_word", word_id=999999)[1]
    assert call("update_word", word_id=word_id)[1]            # nothing to change
    assert call("update_word", word_id=word_id, word="  ")[1]


def test_update_word_duplicate_headword(db):
    word_id, _ = add_card("学习")
    add_card("工作")
    result, is_error = call("update_word", word_id=word_id, word="工作",
                            add_examples=[{"text": "例子"}])
    assert is_error and "already exists" in result["error"]
    assert database.get_word(word_id)["word_zh"] == "学习"
    assert database.get_word_examples(word_id) == []


def test_manage_card(db):
    _, card_id = add_card("学习")
    assert ok("manage_card", card_id=card_id, action="unsuspend")["changed"] is False
    assert database.get_card(card_id)["state"] == "new"
    assert ok("manage_card", card_id=card_id, action="suspend")["state"] == "suspended"
    assert ok("manage_card", card_id=card_id, action="suspend")["changed"] is False
    assert ok("manage_card", card_id=card_id, action="unsuspend")["state"] == "new"
    ok("manage_card", card_id=card_id, action="skip_today")
    assert database.get_card(card_id)["buried_until"]
    ok("manage_card", card_id=card_id, action="unskip")
    assert database.get_card(card_id)["buried_until"] is None
    assert call("manage_card", card_id=999999, action="reset")[1]


def test_delete_word_needs_matching_headword(db):
    word_id, _ = add_card("学习")
    result, is_error = call("delete_word", word_id=word_id, word="工作")
    assert is_error and database.get_word(word_id)
    assert ok("delete_word", word_id=word_id, word="学习")["deleted"] is True
    assert database.get_word(word_id) is None


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class _WithAccount:
    """Stands in for the auth middleware: sets the account context."""

    def __init__(self, app, account):
        self.app, self.account = app, account

    async def __call__(self, scope, receive, send):
        with account_context.use(self.account):
            await self.app(scope, receive, send)


def _client(account=None) -> TestClient:
    app = FastAPI()
    app.include_router(mcp.router)
    return TestClient(_WithAccount(app, account) if account else app)


PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def test_http_is_off_without_multi_user(db):
    client = _client()
    assert client.post("/mcp", json=PING).status_code == 404
    assert client.get("/mcp").status_code == 404
    assert client.delete("/mcp").status_code == 404


def test_http_transport(db, monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    client = _client()
    for response in (client.get("/mcp"), client.delete("/mcp")):
        assert response.status_code == 405 and response.headers["allow"] == "POST"
    assert client.post("/mcp", json=PING).json()["result"] == {}
    accepted = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/x"})
    assert accepted.status_code == 202 and accepted.content == b""
    broken = client.post("/mcp", content=b"{nope")
    assert broken.status_code == 400 and broken.json()["error"]["code"] == -32700
    assert client.post("/mcp", content=b" " * (1024 * 1024 + 1)).status_code == 413


def test_http_tool_call_carries_the_account(db, tmp_path, monkeypatch):
    add_card("学习")
    monkeypatch.setenv("MULTI_USER", "1")
    account = account_context.Account(id="mcp-test", db_path=str(db),
                                      files_root=str(tmp_path), is_owner=True)
    response = _client(account).post("/mcp", json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_due_cards", "arguments": {"lang": "zh"}}})
    result = response.json()["result"]
    assert result["isError"] is False, result
    assert json.loads(result["content"][0]["text"])["total_due"] == 1
