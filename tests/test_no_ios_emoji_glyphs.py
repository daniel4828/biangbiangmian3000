"""No text symbols in static/ that iOS turns into coloured emoji tiles.

Characters like the play triangle or the warning sign are plain text symbols on
desktop, but iOS renders them as emoji tiles. Use uiIcon() (static/app.js)
instead (#1877 and follow-up). A symbol directly followed by U+FE0F marks a
deliberate emoji and is allowed. Comments are ignored.
"""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
FORBIDDEN = "▶◀⏸⏹⏺⏭⏮⏯⚠ℹ↗↘↙↖↔↕↩↪✈✏✒✂✉☎⚙☀☁✔✖❤♻⬅➡⬆⬇🗑"

# One alternation, so whichever comment starts first wins (a "//" line mentioning
# "/*" does not open a block). The lookbehind keeps "image/*" or "*/*" in a
# string from being read as the start of a block comment.
_COMMENT = re.compile(
    r"""(?<!\S)//[^\n]*|(?<![\w"'*/])/\*(?s:.*?)\*/|<!--(?s:.*?)-->"""
)
_GLYPH = re.compile(f"[{FORBIDDEN}](?!\ufe0f)")


def _find_glyphs(text):
    """Return (line number, char) for every forbidden symbol outside comments."""
    # Comments are replaced by their newlines so line numbers stay correct.
    code = _COMMENT.sub(lambda m: "\n" * m.group().count("\n"), text)
    return [
        (number, match.group())
        for number, line in enumerate(code.split("\n"), 1)
        for match in _GLYPH.finditer(line)
    ]


def test_scanner_flags_code_and_ignores_comments():
    assert _find_glyphs("x = '▶'") == [(1, "▶")]
    assert _find_glyphs("// ▶") == []
    assert _find_glyphs("/* ▶\n ▶ */\n<!-- ▶\n-->\ny = '⚠'") == [(5, "⚠")]
    assert _find_glyphs("x = '⚠\ufe0f'") == []


def test_static_has_no_ios_emoji_glyphs():
    files = sorted(
        path for path in STATIC.rglob("*")
        if path.suffix in {".js", ".html", ".css"}
    )
    assert files
    hits = [
        f"static/{path.relative_to(STATIC).as_posix()}:{number} {char}"
        for path in files
        for number, char in _find_glyphs(path.read_text(encoding="utf-8"))
    ]
    assert not hits, "Use uiIcon() instead of these symbols:\n" + "\n".join(hits)
