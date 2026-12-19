"""Source buttons on the story loading screen (issue #929).

#1748: knowledge mode was removed; the knowledge-only tests (summary popup,
snapshot of selected episodes) went with it. The container stays for Kahneman.

Knowledge mode generates from one or more source items (#752) and takes
minutes. During that wait the loading screen now lists those items; tapping one
opens its summary in a popup and closing it lands back on the loading screen,
generation untouched.

Frontend-only feature, so these are static checks on static/. They guard the
three things that would silently rot: the single shared summary renderer, the
snapshot (not a live read of a Map that gets cleared), and the clearing of the
list when the loading screen is left.
"""
import pathlib

from frontend_source import app_js_source

APP_JS = app_js_source()
INDEX_HTML = pathlib.Path("static/index.html").read_text(encoding="utf-8")
STYLE_CSS = pathlib.Path("static/style.css").read_text(encoding="utf-8")


def test_loading_view_has_the_sources_container():
    assert 'id="loading-sources"' in INDEX_HTML
    # Inside the loading view, not floating somewhere else in the page.
    view = INDEX_HTML[INDEX_HTML.index('<div id="view-loading">'):]
    view = view[:view.index('<div id="view-decks">')]
    assert 'id="loading-sources"' in view
    assert "#loading-sources" in STYLE_CSS
    assert ".loading-source-btn" in STYLE_CSS




def test_leaving_the_loading_view_clears_the_sources():
    """Otherwise the buttons of a finished generation reappear on the next
    unrelated setLoading() ("Loading audio…", opening a knowledge item)."""
    show = APP_JS[APP_JS.index("function showView(name)"):]
    show = show[:show.index("\n// Show the loading view.")]
    assert "if (name !== 'loading') _storyLoadingSources = [];" in show



def test_source_button_labels_are_textcontent():
    render = APP_JS[APP_JS.index("function _renderLoadingSources()"):]
    render = render[:render.index("\n}\n")]
    assert "btn.textContent" in render
    assert "innerHTML +=" not in render
