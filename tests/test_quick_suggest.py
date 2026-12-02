"""Source-level guards for the live suggest box in the Mac quick panel (#1686)."""

import pathlib


def _quick():
    return pathlib.Path("static/quick.html").read_text(encoding="utf-8")


def test_suggest_box_queries_word_search():
    html = _quick()
    assert 'id="suggest"' in html
    assert "/api/word-search?q=" in html
    assert "&limit=5" in html


def test_day_buttons_go_through_the_single_add_pipeline():
    html = _quick()
    assert "function addWordStatus(container, word, wlang, day = 'list')" in html
    assert "addWordViaAi(word, day," in html
    assert "function addDirect(day = 'list')" in html
    for day in ("'list'", "'today'", "'tomorrow'"):
        assert day in html


def test_suggest_box_counts_in_panel_height_and_avoids_innerhtml():
    html = _quick()
    assert "outerHeight(suggestEl)" in html
    assert "innerHTML" not in html
