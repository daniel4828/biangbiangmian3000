"""Whole frontend app code as one string (static/app.js + static/js/*.js).

Since #1668 the old static/app.js is split into classic scripts. index.html
lists them in load order; this module reads that order so text-based tests
see the same code as the browser.
"""
import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parent.parent
_SCRIPT_RE = re.compile(r'<script\s+src="(/static/[^"?]+)(?:\?[^"]*)?"')


def app_js_files() -> list:
    html = (_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    srcs = _SCRIPT_RE.findall(html)
    start = next((i for i, s in enumerate(srcs) if s == "/static/app.js"), None)
    assert start is not None, "/static/app.js script tag not found in static/index.html"
    last = start
    for i, s in enumerate(srcs):
        if i > start and s.startswith("/static/js/"):
            last = i
    return [_ROOT / s.lstrip("/") for s in srcs[start:last + 1]]


def app_js_source() -> str:
    return "".join(p.read_text(encoding="utf-8") for p in app_js_files())
