import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import ai
import database
import main
import routes.imports

client = TestClient(main.app)
rows = [{"target": "Bonjour", "translation": "Hallo"},
        {"target": "Je pars.", "translation": "Ich gehe.", "sentence": True}]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "list.db"))
    database.init_db()
    monkeypatch.setattr(routes.imports, "ai_disabled", lambda: False)


@pytest.mark.parametrize("day", ["today", "tomorrow", "list"])
def test_review(day, monkeypatch):
    def answer(model, messages, **kwargs):
        assert "Je pars." in messages[0]["content"] and "Hallo" in messages[0]["content"]
        return json.dumps(rows)
    monkeypatch.setattr(ai, "_call_api", answer)
    res = client.post("/api/word-list/preview", json={"lang": "fr", "text": "Hallo\nJe pars.\nHallo"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["native"] == "de"
    assert not database.get_word_by_zh("Je pars.", "fr")
    data.update(lang="fr", day=day)
    data["cards"].pop(0)
    data["cards"][0]["translation"] = "Ich gehe weg."
    assert client.post("/api/word-list/save", json=data).json()["added"] == 1
    assert client.post("/api/word-list/save", json=dict(data, day="today")).json()["skipped"] == 1
    assert not database.get_word_by_zh("Bonjour", "fr")
    entry = database.get_word_by_zh("Je pars.", "fr")
    assert entry["definition_de"] == "Ich gehe weg."
    conn = database.get_db()
    cards = conn.execute("SELECT * FROM cards WHERE word_id=?", (entry["id"],)).fetchall()
    conn.close()
    assert len(cards) == 3
    if day == "list":
        assert all(c["state"] == "suspended" and c["deck_id"] == database.get_or_create_saved_deck("fr") for c in cards)
    else:
        due = database.anki_today() + timedelta(days=int(day == "tomorrow"))
        assert [c["due"] for c in cards if c["state"] == "new"] == [due.isoformat()] * 2


def test_bad_preview(monkeypatch):
    client.put("/api/native-language", json={"native": "en"})
    assert client.get("/api/native-language").json()["native"] == "en"
    monkeypatch.setattr(ai, "_call_api", lambda *a, **kw: "[]")
    assert client.post("/api/word-list/preview", json={"lang": "fr", "text": "Hello"}).status_code == 502


def test_invalid_batch_keeps_dictionary_unchanged():
    body = {"lang": "fr", "native": "de", "day": "today",
            "cards": [rows[0], {"target": "123", "translation": "Zahl"}]}
    assert client.post("/api/word-list/save", json=body).status_code == 400
    assert not database.get_word_by_zh("Bonjour", "fr")


def test_english_vocabulary():
    body = {"lang": "es", "native": "en", "day": "list",
            "cards": [{"target": "hola", "translation": "hello"}]}
    assert client.post("/api/word-list/save", json=body).json()["added"] == 1
    entry = database.get_word_by_zh("hola", "es")
    assert entry["definition"] == "hello"
    assert not entry["definition_de"]


def test_english_target():
    body = {"lang": "en", "native": "de", "day": "today",
            "cards": [{"target": "hello", "translation": "Hallo"}]}
    assert client.post("/api/word-list/save", json=body).json()["added"] == 1
    assert database.get_word_by_zh("hello", "en")["definition_de"] == "Hallo"
