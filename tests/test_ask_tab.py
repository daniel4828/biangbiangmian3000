"""Ask view (#1763), the floating composer's hide toggle (#1834) and its morph
in front of the tab bar (#1869): source-level checks."""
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


def test_composer_morphs_and_folds_on_view_change():
    src = app_js_source()
    assert "function _composerMorph(" in src
    assert "function foldSearchComposer(" in src
    shell = (_STATIC / "js" / "shell.js").read_text(encoding="utf-8")
    start = shell.index("function shellOnViewChange(")
    assert "foldSearchComposer()" in shell[start:shell.index("\n}", start)]
    start = src.index("function _hsLayout(")
    assert "hs-morphing" in src[start:src.index("\n}", start)]


def test_open_composer_sits_in_front_of_the_tab_bar():
    mobile = (_STATIC / "mobile.css").read_text(encoding="utf-8")
    start = mobile.index("body.tabbar-on { --composer-gap:")
    assert "--nav-total" not in mobile[start:mobile.index("}", start)]


def test_open_composer_covers_the_review_dock():
    # #1875: in review it sits at the bottom too, and the buttons behind it are off.
    mobile = (_STATIC / "mobile.css").read_text(encoding="utf-8")
    start = mobile.index("body.review-open { --composer-gap:")
    assert "--review-dock-h" not in mobile[start:mobile.index("}", start)]
    start = mobile.index("body.review-open.hs-review-open #undo-btn,")
    rule = mobile[start:mobile.index("}", start)]
    assert ".r-btn" in rule and ".reveal-btn" in rule and "visibility: hidden" in rule
    # The emptied dock stays under the keyboard instead of riding up with it.
    assert "body.review-open.hs-review-open #view-review .front-actions-row { bottom: 0; }" in mobile
