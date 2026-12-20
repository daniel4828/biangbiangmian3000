"""Ask tab (#1763): source-level checks (the UI itself is hand-tested on a phone)."""
import pathlib

from frontend_source import app_js_source

_STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"


def _index() -> str:
    return (_STATIC / "index.html").read_text(encoding="utf-8")


def test_tabbar_has_ask_tab():
    html = _index()
    tabbar = html[html.index('<nav class="tabbar"'):html.index("</nav>", html.index('<nav class="tabbar"'))]
    assert 'id="tab-ask"' in tabbar
    assert 'data-tab="ask"' in tabbar
    assert 'id="view-ask"' in html


def test_open_ask_defined_and_wired():
    src = app_js_source()
    assert "function openAsk(" in src
    assert "tab === 'ask'" in src          # shellOpenTab
    assert "openAsk({ keep: true })" in src  # back/forward restore
    assert "onclick=\"openAsk()\"" in src    # side menu entry


def test_composer_hide_toggle_removed():
    for path in _STATIC.rglob("*"):
        if path.suffix not in {".js", ".css", ".html"}:
            continue
        text = path.read_text(encoding="utf-8")
        for needle in ("searchComposerHidden", "hs-edge-tab", "hs-collapse", "hs-hidden"):
            assert needle not in text, f"{needle} still in {path}"
