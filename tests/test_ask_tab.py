"""Ask view (#1763) and the floating composer's hide toggle (#1834): source-level checks."""
import pathlib

from frontend_source import app_js_source

_STATIC = pathlib.Path(__file__).resolve().parent.parent / "static"


def _index() -> str:
    return (_STATIC / "index.html").read_text(encoding="utf-8")


def test_tabbar_has_five_tabs_and_no_ask_tab():
    # #1834: the composer is back on phones, so Ask left the tab bar again.
    html = _index()
    start = html.index('<nav class="tabbar"')
    tabbar = html[start:html.index("</nav>", start)]
    assert 'id="tab-ask"' not in tabbar
    assert tabbar.count('data-tab="') == 5
    assert 'id="view-ask"' in html


def test_open_ask_defined_and_wired():
    src = app_js_source()
    assert "function openAsk(" in src
    assert "openAsk({ keep: true })" in src  # back/forward restore
    assert "onclick=\"openAsk()\"" in src    # side menu / More sheet entry


def test_composer_hide_toggle_restored():
    html = _index()
    src = app_js_source()
    assert 'id="hs-collapse"' in html
    assert "function setSearchComposerHidden(" in src
    assert "_initSearchComposerToggle();" in src
    mobile = (_STATIC / "mobile.css").read_text(encoding="utf-8")
    assert "header #header-search-wrap { display: none !important; }" not in mobile
