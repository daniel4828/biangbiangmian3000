"""POST /api/translate and the /translate page (#1933). No network: every
transport goes through translator._http or is stubbed."""
import time

import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import database
import main
import translator

client = TestClient(main.app)

JSON_REPLY = '[[["Hallo Welt","hola mundo"]],null,"es"]'
MOBILE_REPLY = '<div class="result-container">Hallo</div>'


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    monkeypatch.setattr(translator, "_cooldowns", {})
    monkeypatch.setattr(translator, "_translators", {})
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    def no_network(*args, **kwargs):
        raise AssertionError("test tried to reach the network")

    monkeypatch.setattr(translator.urllib.request, "urlopen", no_network)


def _post(**body):
    return client.post("/api/translate", json={"target": "de", **body})


def test_google_json_detect_parses_translation_and_language(monkeypatch):
    monkeypatch.setattr(translator, "_http", lambda *a, **kw: JSON_REPLY)
    assert translator._google_json_detect("hola mundo", "auto", "de") == ("Hallo Welt", "es")
    assert translator._google_json("hola mundo", "auto", "de") == "Hallo Welt"


def test_google_json_detect_without_language(monkeypatch):
    monkeypatch.setattr(translator, "_http", lambda *a, **kw: '[[["Hallo","hola"]]]')
    assert translator._google_json_detect("hola", "auto", "de") == ("Hallo", None)


def test_endpoint_success(monkeypatch):
    monkeypatch.setattr(translator, "_http", lambda *a, **kw: JSON_REPLY)
    r = _post(text="  hola mundo ")
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Hallo Welt", "detected": "es"}


def test_zh_is_mapped_to_zh_cn(monkeypatch):
    seen = []

    def fake(text, source, target):
        seen.append((source, target))
        return "你好", None

    monkeypatch.setattr(translator, "_google_json_detect", fake)
    assert _post(text="Hallo", target="zh", source="de").json() == {"text": "你好", "detected": "de"}
    assert _post(text="你好", target="de", source="zh").json()["detected"] == "zh-CN"
    assert seen == [("de", "zh-CN"), ("zh-CN", "de")]


@pytest.mark.parametrize("body", [
    {"text": "   "},
    {"text": "x", "target": "auto"},
    {"text": "x", "target": "deutsch"},
    {"text": "x", "target": "de&q=1"},
    {"text": "x", "source": "../"},
])
def test_bad_input_is_400(body):
    assert _post(**body).status_code == 400


def test_too_long_is_422():
    assert _post(text="x" * 5001).status_code == 422


def test_all_transports_failing_is_502(monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(translator, "_http", fail)
    r = _post(text="hola")
    assert r.status_code == 502
    assert r.json()["detail"] == "Übersetzung fehlgeschlagen"


@pytest.mark.parametrize("text,detected", [("hola", None), ("你好", "zh-CN")])
def test_cooldown_skips_google_json(monkeypatch, text, detected):
    def not_allowed(*args, **kwargs):
        raise AssertionError("google-json is cooling down")

    monkeypatch.setattr(translator, "_google_json_detect", not_allowed)
    monkeypatch.setattr(translator, "_http", lambda *a, **kw: MOBILE_REPLY)
    translator._cooldowns["google-json"] = (time.time() + 100, "429")
    r = _post(text=text)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Hallo", "detected": detected}


def test_throttled_google_json_enters_cooldown(monkeypatch):
    def throttled(*args, **kwargs):
        raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(translator, "_google_json_detect", throttled)
    monkeypatch.setattr(translator, "_http", lambda *a, **kw: MOBILE_REPLY)
    assert translator.translate_detect("hola", "de") == ("Hallo", None)
    assert translator._cooldown_left("google-json")[0] > 0


def test_translate_page():
    r = client.get("/translate")
    assert r.status_code == 200
    assert "/static/translate-core.js" in r.text


def test_page_can_be_embedded_in_the_mac_app():
    """mac/bundle.sh copies the page's files flat and TranslatePage inlines them."""
    import pathlib
    import re
    page = pathlib.Path("static/translate.html").read_text(encoding="utf-8")
    files = re.findall(r'"/static/([^"]+\.(?:js|css))"', page)
    embedded = re.findall(r'<(?:script src|link rel="stylesheet" href)="/static/([^"]+)">', page)
    assert files and sorted(files) == sorted(embedded)
    for name in files:
        assert "/" not in name
        text = pathlib.Path("static", name).read_text(encoding="utf-8")
        assert "</script" not in text and "</style" not in text
        assert "/static/" not in name and not re.search(r'<(?:script src|link rel="stylesheet" href)="/static/', text)


def test_window_uses_the_fast_ai_purpose(monkeypatch):
    """Google refuses -> the AI answers on the fast Codex tier (#1991)."""
    import ai
    seen = []

    def throttled(*args, **kwargs):
        raise RuntimeError("429 Too Many Requests")

    def fake_api(model, messages, max_tokens, purpose, thinking=False):
        seen.append(purpose)
        return "1\tHallo"

    monkeypatch.setattr(translator, "_http", throttled)
    monkeypatch.setattr("routes.utils.ai_disabled", lambda: False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    monkeypatch.setattr(ai, "_call_api", fake_api)
    assert translator.translate_detect("hola", "de") == ("Hallo", None)
    assert translator.translate_zh("你好", target="de") == "Hallo"
    assert seen == ["translate_window", "translate_fallback"]
    assert "translate_window" in ai._CODEX_FAST_PURPOSES
