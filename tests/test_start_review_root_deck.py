"""#1651: startReview() is a single-category entry point and must clear rootDeckId.

A cancelled mixed-review setup left rootDeckId set; the next category click then
generated a whole-deck 'unified' story instead of using that category's story.
"""
import re
from pathlib import Path

APP_JS = Path(__file__).resolve().parent.parent / "static" / "app.js"


def test_start_review_resets_root_deck_id():
    from frontend_source import app_js_source
    src = app_js_source()
    m = re.search(r"async function startReview\(id, cat, name[^)]*\) \{(.*?)\n  if \(!noStory", src, re.S)
    assert m, "startReview() not found"
    assert re.search(r"\brootDeckId\s*=\s*null\s*;", m.group(1))
