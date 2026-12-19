"""T63: English labels in the Add sheet and Vocabulary heading."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def _text_nodes(html: str) -> str:
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S | re.I)
    return re.sub(r"<[^>]*>", " ", html)


def test_no_wortschatz_in_visible_text():
    assert "Wortschatz" not in _text_nodes((STATIC / "index.html").read_text(encoding="utf-8"))
    assert "Wortschatz" not in _text_nodes((STATIC / "quick.html").read_text(encoding="utf-8"))
    assert "<h2>Vocabulary</h2>" in (STATIC / "index.html").read_text(encoding="utf-8")


def test_add_word_input_attributes_and_label():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    start = html.index('<input id="add-word-input"')
    tag = html[start:html.index(">", start)]
    for attr in ('autocapitalize="none"', 'autocorrect="off"', 'spellcheck="false"',
                 'enterkeyhint="go"', 'aria-label="Word"'):
        assert attr in tag, attr


def test_add_sheet_has_no_provider_name_and_english_button():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    start = html.index('id="add-word-modal"')
    sheet = html[start:html.index("</div>\n</div>", start)]
    assert "DeepSeek" not in sheet
    assert ">Add</button>" in sheet and 'aria-label="Add word"' in sheet
    review = (STATIC / "js" / "review.js").read_text(encoding="utf-8")
    hints = review[review.index("_ADD_WORD_HINTS"):review.index("function _defaultAddWordTarget")]
    assert "DeepSeek" not in hints
    for lang_placeholder in ("新词…", "Nouveau mot…", "Nueva palabra…"):
        assert lang_placeholder in review
