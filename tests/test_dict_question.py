"""Questions about language in the AI dictionary: kind "question" with an "answer".

The AI is stubbed at ai._call_api / ai._stream_api (see tests/test_dictionary.py).
"""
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

QUESTION = "was ist der Unterschied zwischen ocultar und esconder"


def _group(word):
    return {
        "label": f"{word} (Verb)",
        "options": [{
            "key": "a", "zh": word, "de": "verstecken", "usage": "neutral",
            "register": "neutral", "example_zh": f"Quiero {word} esto.",
            "example_de": "Ich will das verstecken.",
        }],
    }


RESULT = {
    "input_lang": "de",
    "kind": "question",
    "answer": "Beide heißen „verstecken“ und sind oft austauschbar.",
    "headline": "ocultar / esconder",
    "groups": [_group("ocultar"), _group("esconder")],
}


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    """Fresh temp database. Patch database.core.DB_PATH — the package-level
    name is only a copy (issue #615)."""
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    monkeypatch.setattr(routes.dictionary, "ai_disabled", lambda: False)
    return tmp_path


def _fake_stream(text, n=7):
    def fake(*args, **kwargs):
        yield from (text[i:i + n] for i in range(0, len(text), n))
    return fake


def _events(resp):
    out = []
    for block in resp.text.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data: "):
                out.append(json.loads(line[len("data: "):]))
    return out


def _dump(result):
    return json.dumps(result, ensure_ascii=False)


def test_stream_question_is_stored_and_returned(tmp_db):
    with patch.object(ai, "_stream_api", _fake_stream(_dump(RESULT))):
        r = client.post("/api/dict/lookup-stream", json={"query": QUESTION, "lang": "es"})
    assert r.status_code == 200, r.text
    done = _events(r)[-1]
    assert done["type"] == "done"
    result = done["record"]["result"]
    assert result["kind"] == "question"
    assert result["answer"] == RESULT["answer"]
    assert [g["options"][0]["zh"] for g in result["groups"]] == ["ocultar", "esconder"]
    stored = database.get_dict_query(done["record"]["id"])
    assert json.loads(stored["result_json"]) == result


def test_question_drops_sentence_and_strips_answer():
    raw = _dump(dict(RESULT, answer="  Antwort.  ", sentence={"zh": "x", "de": "y"}))
    result = ai.parse_dictionary_response(raw)
    assert "sentence" not in result
    assert result["answer"] == "Antwort."


@pytest.mark.parametrize("groups", ["absent", None])
def test_question_without_groups_gets_empty_list(groups):
    data = dict(RESULT)
    if groups == "absent":
        del data["groups"]
    else:
        data["groups"] = None
    assert ai.parse_dictionary_response(_dump(data))["groups"] == []


@pytest.mark.parametrize("answer", ["absent", "", "   ", None, 5])
def test_question_without_answer_is_rejected(answer):
    data = dict(RESULT)
    if answer == "absent":
        del data["answer"]
    else:
        data["answer"] = answer
    with pytest.raises(ValueError, match="answer"):
        ai.parse_dictionary_response(_dump(data))


def test_ensure_components_makes_no_ai_call_for_question():
    entry = dict(RESULT, groups=[_group("darse cuenta")])
    with patch.object(ai, "_call_api") as call:
        assert ai.ensure_components(entry, "es") == entry
    call.assert_not_called()


@pytest.mark.parametrize("lang", ["zh", "es", "fr"])
def test_prompt_covers_questions_and_ends_with_input(lang):
    prompt = ai._dictionary_prompt(QUESTION, lang)
    assert "QUESTIONS ABOUT LANGUAGE" in prompt
    assert '"kind": "question"' in prompt
    assert prompt.endswith(f"Input to look up: {QUESTION}")
