"""Tests for the component-words safety net (#1734): German/English phrase
input that came back with only the whole phrase gets one extra call that adds
one group per component word. AI stubbed at ai._call_api."""
import copy
import json

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient
from unittest.mock import patch

import ai
import database
import main
import routes.dictionary

client = TestClient(main.app)

PHRASE = "réviser ses connaissances sur les serveurs"


def _opt(zh, de="de", key="a"):
    return {"key": key, "zh": zh, "de": de, "usage": "u", "register": "neutral",
            "example_zh": f"Ex {zh}.", "example_de": f"Bsp {zh}."}


def _entry(zh=PHRASE, input_lang="de", kind="phrase"):
    return {
        "input_lang": input_lang, "kind": kind,
        "headline": zh, "headline_de": "das Wissen über Server wiederholen",
        "groups": [{"label": "ganze Wendung", "options": [_opt(zh)]}],
    }


def _components_json(extra_phrase=True):
    groups = [
        {"label": "réviser (Verb)", "options": [_opt("réviser")]},
        {"label": "connaissance (Nomen)", "options": [_opt("connaissance")]},
        {"label": "serveur (Nomen)", "options": [_opt("serveur")]},
    ]
    if extra_phrase:
        groups.append({"label": "Wendung", "options": [_opt(PHRASE.upper())]})
    return json.dumps({"groups": groups}, ensure_ascii=False)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    monkeypatch.setattr(routes.dictionary, "ai_disabled", lambda: False)
    return tmp_path


def test_components_appended_and_duplicate_phrase_dropped():
    with patch.object(ai, "_call_api", return_value=_components_json()) as m:
        out = ai.ensure_components(_entry(), "fr")
    zhs = [g["options"][0]["zh"] for g in out["groups"]]
    assert zhs == [PHRASE, "réviser", "connaissance", "serveur"]
    assert all(g["options"][0]["key"] == "a" for g in out["groups"])
    m.assert_called_once()
    assert m.call_args.kwargs["purpose"] == "dictionary_components"


def test_no_call_when_components_already_present():
    entry = _entry()
    entry["groups"].append({"label": "x", "options": [_opt("réviser")]})
    with patch.object(ai, "_call_api") as m:
        out = ai.ensure_components(entry, "fr")
    m.assert_not_called()
    assert out is entry


def test_no_call_for_target_language_input():
    with patch.object(ai, "_call_api") as m:
        ai.ensure_components(_entry(input_lang="fr"), "fr")
    m.assert_not_called()


def test_no_call_for_missing_input_lang():
    entry = _entry()
    del entry["input_lang"]
    with patch.object(ai, "_call_api") as m:
        ai.ensure_components(entry, "fr")
    m.assert_not_called()


@pytest.mark.parametrize("entry,lang", [
    (_entry(kind="chinese"), "fr"),
    (_entry(kind="word"), "fr"),
    (_entry(zh="派任", kind="phrase"), "zh"),
    (_entry(zh="serveur"), "fr"),
])
def test_no_call_when_not_applicable(entry, lang):
    with patch.object(ai, "_call_api") as m:
        out = ai.ensure_components(entry, lang)
    m.assert_not_called()
    assert out is entry


def test_none_entry_passthrough():
    assert ai.ensure_components(None, "fr") is None


@pytest.mark.parametrize("effect", [
    {"side_effect": ValueError("boom")},
    {"return_value": "kein json"},
    {"return_value": json.dumps({"groups": []})},
])
def test_failure_returns_entry_unchanged(effect):
    entry = _entry()
    before = copy.deepcopy(entry)
    with patch.object(ai, "_call_api", **effect):
        out = ai.ensure_components(entry, "fr")
    assert out == before


def test_zh_phrase_triggers():
    entry = _entry(zh="派任务")
    comps = json.dumps({"groups": [
        {"label": "派 (Verb)", "options": [dict(_opt("派"), pinyin="pài")]},
        {"label": "任务 (Nomen)", "options": [dict(_opt("任务"), pinyin="rènwu")]},
    ]}, ensure_ascii=False)
    with patch.object(ai, "_call_api", return_value=comps) as m:
        out = ai.ensure_components(entry, "zh")
    m.assert_called_once()
    assert [g["options"][0]["zh"] for g in out["groups"]] == ["派任务", "派", "任务"]


def test_chat_endpoint_stores_components(tmp_db):
    chat = json.dumps({"reply": "", "entry": _entry(), "add": []}, ensure_ascii=False)
    body = {"messages": [{"role": "user", "content": "das Wissen über Server wiederholen"}],
            "lang": "fr"}
    with patch.object(ai, "_call_api", side_effect=[chat, _components_json()]) as m:
        r = client.post("/api/dict/chat", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert m.call_count == 2
    assert len(data["entry"]["groups"]) == 4
    stored = client.get(f"/api/dict/history/{data['id']}").json()
    assert len(stored["result"]["groups"]) == 4


def test_lookup_endpoint_stores_components(tmp_db):
    first = json.dumps(_entry(), ensure_ascii=False)
    with patch.object(ai, "_call_api", side_effect=[first, _components_json()]) as m:
        r = client.post("/api/dict/lookup",
                        json={"query": "das Wissen über Server wiederholen", "lang": "fr"})
    assert r.status_code == 200, r.text
    assert m.call_count == 2
    assert len(r.json()["result"]["groups"]) == 4
    stored = client.get(f"/api/dict/history/{r.json()['id']}").json()
    assert len(stored["result"]["groups"]) == 4
