"""Language errors of the owner (#1935). Invented data only, everything in tmp_path."""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

import account_context
import ai
import database
import database.core as db_core
import language_errors
import web_auth
from database import accounts

# Fixtures and helpers of the multi-user auth tests (invitation flow, tmp DBs).
from test_auth_routes import ORIGIN, alice, ben, new_client, world  # noqa: F401

INGEST = language_errors.INGEST_PATH


def item(n, lang="es", **changes):
    return {"id": f"e{n}", "lang": lang, "occurred_at": f"2030-03-{n:02d}T10:00:00",
            "wrong": f"wrong {n}", "correct": f"correct {n}", "pinyin": "",
            "explanation": f"rule {n}", "message": f"invented message {n}", **changes}


def answer(**changes):
    data = {
        "summary": "Artikel fehlen oft.",
        "top_errors": [
            {"title": "Selten", "explanation": "x", "numbers": [1]},
            {"title": "Oft", "explanation": "y", "numbers": [1, 2, 3, 4, 4, 99, True],
             "count": 50, "examples": [{"wrong": "model", "correct": "model"}]},
            {"title": "Ohne Nummer", "explanation": "z", "numbers": [77]},
        ],
        "words": [
            {"word": "mesa", "pinyin": "x", "meaning": "Tisch", "reason": "Tisch"},
            {"word": "Mesa", "meaning": "Tisch", "reason": "doppelt"},
            {"word": "", "meaning": "leer", "reason": ""},
            {"word": "silla", "meaning": "Stuhl", "reason": "Stuhl"},
            {"word": "libro", "meaning": "Buch", "reason": "Buch"},
        ],
    }
    data.update(changes)
    return json.dumps(data)


def stub_ai(monkeypatch, raw, calls=None):
    def fake(model, messages, max_tokens, purpose, **kwargs):
        if calls is not None:
            calls.append({"model": model, "purpose": purpose, "prompt": messages[0]["content"],
                          **kwargs})
        return raw
    monkeypatch.setattr(ai, "_call_api", fake)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.delenv("MULTI_USER", raising=False)
    monkeypatch.delenv("LANGUAGE_ERROR_MODEL", raising=False)
    monkeypatch.setattr(db_core, "DB_PATH", str(tmp_path / "single.db"))
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "accounts.db"))
    database.init_db()


def execute(sql, *params):
    conn = db_core.get_db()
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def add_entry(word, lang="es"):
    execute("INSERT INTO entries (word_zh, lang) VALUES (?, ?)", word, lang)


def utc_text(local: datetime) -> str:
    return local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# --- messages -----------------------------------------------------------------------

def test_clean_message():
    assert language_errors.clean_message("  hola  ") == "hola"
    wake = ('<wake reason="x">\n<message id="1">context</message>\n'
            '<message id="2" trigger="true">yo quiero &quot;Tisch&quot; &amp; m&#225;s</message></wake>')
    assert language_errors.clean_message(wake) == 'yo quiero "Tisch" & más'
    assert language_errors.clean_message('<wake><message trigger="true">cut off') == "cut off"
    assert language_errors.clean_message("<wake><message>nothing</message></wake>") is None
    assert language_errors.clean_message(None) is None
    assert language_errors.clean_message("   ") is None
    assert len(language_errors.clean_message("a" * 900)) == 500


# --- ingest --------------------------------------------------------------------------

def test_ingest_dedups_and_skips_unusable_items(db):
    bad = [item(3, lang="xx"), item(4, wrong="  "), item(5, correct=None), item(6, id=""),
           item(7, wrong="x" * 501), item(8, pinyin=5), "not an object", item(9, lang=["es"])]
    result = language_errors.ingest([item(1), item(2), item(1), *bad])
    assert result == {"received": 11, "added": 2, "skipped": 8}
    assert language_errors.ingest([item(1)]) == {"received": 1, "added": 0, "skipped": 0}
    assert [r["id"] for r in database.list_language_errors("es", 10)] == ["e2", "e1"]
    assert database.language_error_stats("es")["count"] == 2
    assert database.langs_with_language_errors() == ["es"]


# --- analysis ------------------------------------------------------------------------

def test_analysis_computes_counts_and_filters_words(db, monkeypatch):
    language_errors.ingest([item(n) for n in range(1, 6)])
    database.add_known_word("silla", "es")
    add_entry("libro")
    calls = []
    stub_ai(monkeypatch, "```json\n" + answer() + "\n```", calls)

    assert language_errors.run_analysis("es") is True

    assert calls[0]["model"] == "gpt-6.2-sol"
    assert calls[0]["purpose"] == "language_error_analysis"
    assert calls[0]["thinking"] is False
    assert "1. [2030-03-01] wrong 1 → correct 1 (rule 1)" in calls[0]["prompt"]
    report = database.get_language_error_report("es")
    assert report["errors_analyzed"] == 5 and report["last_error"] is None
    top = report["payload"]["top_errors"]
    assert [t["title"] for t in top] == ["Oft", "Selten"]
    assert top[0]["count"] == 4
    assert top[0]["examples"] == [{"wrong": f"wrong {n}", "correct": f"correct {n}"}
                                  for n in (4, 3, 2)]
    words = report["payload"]["words"]
    assert [(w["word"], w["in_collection"]) for w in words] == [("mesa", False), ("libro", True)]
    assert words[0]["pinyin"] == ""


def test_chinese_words_need_a_han_character(db, monkeypatch):
    language_errors.ingest([item(1, lang="zh")])
    stub_ai(monkeypatch, answer(words=[{"word": "Tisch"}, {"word": "桌子", "pinyin": "zhuōzi"}]))
    language_errors.run_analysis("zh")
    words = database.get_language_error_report("zh")["payload"]["words"]
    assert [(w["word"], w["pinyin"]) for w in words] == [("桌子", "zhuōzi")]


def test_model_can_be_overridden_by_env(db, monkeypatch):
    monkeypatch.setenv("LANGUAGE_ERROR_MODEL", "gpt-test")
    language_errors.ingest([item(1)])
    calls = []
    stub_ai(monkeypatch, answer(), calls)
    language_errors.run_analysis("es")
    assert calls[0]["model"] == "gpt-test"


@pytest.mark.parametrize("raw", ["not json", "[]", answer(words="x"), answer(summary="")])
def test_malformed_answer_keeps_the_old_report(db, monkeypatch, raw):
    language_errors.ingest([item(1)])
    stub_ai(monkeypatch, answer())
    language_errors.run_analysis("es")
    before = database.get_language_error_report("es")

    stub_ai(monkeypatch, raw)
    with pytest.raises(ValueError):
        language_errors.run_analysis("es")

    after = database.get_language_error_report("es")
    assert after["payload"] == before["payload"]
    assert after["analyzed_at"] == before["analyzed_at"]
    assert after["last_error"]
    assert not language_errors.is_running("es")


def test_a_language_is_never_analysed_twice_at_once(db):
    assert language_errors.claim("es")
    try:
        assert language_errors.run_analysis("es") is False
    finally:
        language_errors.release("es")


def test_is_due(db):
    now = datetime(2030, 3, 10, 12, 0)
    assert not language_errors.is_due("es", now)  # no errors
    language_errors.ingest([item(1)])

    def received(local):
        execute("UPDATE language_errors SET received_at = ?", utc_text(local))

    def report(analyzed=None, attempted=None, error=None):
        execute("DELETE FROM language_error_reports")
        execute("INSERT INTO language_error_reports (lang, analyzed_at, attempted_at, last_error) "
                "VALUES ('es', ?, ?, ?)", analyzed and utc_text(analyzed),
                utc_text(attempted or analyzed), error)

    received(now - timedelta(minutes=2))
    assert not language_errors.is_due("es", now)  # batch may still be arriving
    received(now - timedelta(minutes=10))
    assert language_errors.is_due("es", now)      # no report yet

    yesterday = now - timedelta(days=1)
    report(analyzed=now - timedelta(minutes=5))
    assert not language_errors.is_due("es", now)  # already today
    received(now - timedelta(days=2))
    report(analyzed=yesterday)
    assert not language_errors.is_due("es", now)  # nothing new since
    received(now - timedelta(hours=9))
    report(analyzed=yesterday)
    assert language_errors.is_due("es", now)
    assert not language_errors.is_due("es", now.replace(hour=4))

    report(attempted=now - timedelta(hours=1), error="x")
    assert not language_errors.is_due("es", now)
    report(attempted=now - timedelta(hours=7), error="x")
    assert language_errors.is_due("es", now)


def test_view_filters_at_read_time(db, monkeypatch):
    language_errors.ingest([item(1)])
    add_entry("libro")
    stub_ai(monkeypatch, answer(words=[{"word": w} for w in ("libro", "mesa", "silla", "puerta")]))
    language_errors.run_analysis("es")
    add_entry("mesa")                         # added since the analysis
    database.add_known_word("silla", "es")    # marked as known since

    view = language_errors.view("es")
    words = view["report"]["words"]
    assert [w["word"] for w in words] == ["libro", "puerta"]
    assert words[0]["word_id"] is not None and words[1]["word_id"] is None
    assert set(words[0]) == {"word", "pinyin", "meaning", "reason", "word_id"}
    assert view["connected"] is True and view["count"] == 1 and view["running"] is False
    assert view["report"]["analyzed_at"].endswith("Z") and "T" in view["last_received_at"]


def test_view_without_anything(db):
    assert language_errors.view("fr") == {
        "connected": False, "count": 0, "last_received_at": None, "running": False,
        "last_error": None, "report": None}


# --- routes and token -----------------------------------------------------------------

def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_token(client):
    r = client.post("/api/language-errors/token", headers=ORIGIN)
    assert r.status_code == 200, r.text
    assert r.json()["ingest_url"] == "http://testserver" + INGEST
    assert r.json()["token"].startswith("bbmle_")
    return r.json()["token"]


def owner_context(world):
    return account_context.use(web_auth.to_context_account(world))


def test_token_writes_into_the_owners_database(world, alice, ben):
    token = new_token(alice)
    assert token not in str(accounts.get_control_setting(language_errors.TOKEN_SETTING))
    r = new_client().post(INGEST, json={"errors": [item(1)]}, headers=bearer(token))
    assert r.status_code == 200, r.text
    assert r.json() == {"received": 1, "added": 1, "skipped": 0}
    with owner_context(world):
        assert database.language_error_stats("es")["count"] == 1
    ben_ctx = web_auth.to_context_account(accounts.get_account_by_key("ben"))
    with account_context.use(ben_ctx):
        assert database.language_error_stats("es")["count"] == 0


def test_token_works_only_on_ingest_and_rotation_invalidates_it(world, alice):
    old = new_token(alice)
    c = new_client()
    assert c.get("/api/language-errors", headers=bearer(old)).status_code == 401
    assert c.post("/api/language-errors/token", headers=bearer(old)).status_code == 401
    assert c.post("/api/language-errors/analyze", json={"lang": "es"},
                  headers=bearer(old)).status_code == 401
    assert c.get("/api/decks", headers=bearer(old)).status_code == 401
    assert c.post(INGEST, json={"errors": []}, headers=bearer("wrong")).status_code == 401
    assert c.post(INGEST, json={"errors": []}).status_code == 401

    new = new_token(alice)
    assert c.post(INGEST, json={"errors": []}, headers=bearer(old)).status_code == 401
    assert c.post(INGEST, json={"errors": []}, headers=bearer(new)).status_code == 200
    r = c.post(INGEST, json={"errors": [{}] * 501}, headers=bearer(new))
    assert r.status_code == 422


def test_member_gets_403(world, alice, ben):
    assert ben.get("/api/language-errors?lang=es").status_code == 403
    for path, body in (("/api/language-errors/analyze", {"lang": "es"}),
                       ("/api/language-errors/token", {}),
                       (INGEST, {"errors": [item(1)]})):
        r = ben.post(path, json=body, headers=ORIGIN)
        assert r.status_code == 403, f"{path} -> {r.status_code}"
    with owner_context(world):
        assert database.language_error_stats("es")["count"] == 0


def test_view_and_analyze_routes(world, alice, monkeypatch):
    stub_ai(monkeypatch, answer())
    assert alice.get("/api/language-errors?lang=xx").status_code == 400

    def analyze(lang):
        return alice.post("/api/language-errors/analyze", json={"lang": lang}, headers=ORIGIN)

    assert analyze("xx").status_code == 400
    assert analyze("es").status_code == 400  # no errors yet
    assert alice.post(INGEST, json={"errors": [item(1)]}, headers=ORIGIN).status_code == 200

    assert language_errors.claim("es")
    try:
        assert analyze("es").status_code == 409
    finally:
        language_errors.release("es")

    r = analyze("es")
    assert r.status_code == 202 and r.json() == {"started": True}
    deadline = time.time() + 5
    while language_errors.is_running("es") and time.time() < deadline:
        time.sleep(0.02)
    data = alice.get("/api/language-errors?lang=es").json()
    assert data["running"] is False and data["last_error"] is None
    assert data["report"]["summary"] == "Artikel fehlen oft."


def test_daily_round_runs_in_the_owners_account(world, monkeypatch):
    calls = []
    stub_ai(monkeypatch, answer(), calls)
    with owner_context(world):
        language_errors.ingest([item(1)])
        execute("UPDATE language_errors SET received_at = datetime('now', '-1 hour')")

    language_errors.run_due()
    language_errors.run_due()  # not due a second time

    assert len(calls) == 1
    assert account_context.current() is None
    with owner_context(world):
        assert database.get_language_error_report("es")["payload"]["summary"]
