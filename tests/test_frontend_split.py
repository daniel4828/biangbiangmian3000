"""Guards for the app.js split into classic scripts (#1668)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
SRCS = re.findall(r'<script\s+src="(/static/[^"?]+)(?:\?[^"]*)?"', HTML)
JS_SRCS = [s for s in SRCS if s.startswith("/static/js/")]


def test_every_js_file_referenced_exactly_once():
    on_disk = sorted("/static/js/" + p.name for p in (ROOT / "static" / "js").glob("*.js"))
    assert sorted(JS_SRCS) == on_disk
    assert len(JS_SRCS) == len(set(JS_SRCS))


def test_referenced_files_exist():
    for s in JS_SRCS:
        assert (ROOT / s.lstrip("/")).is_file(), s


def test_boot_is_last():
    assert JS_SRCS and JS_SRCS[-1] == "/static/js/boot.js"


def test_app_js_before_all_js_files():
    assert SRCS.count("/static/app.js") == 1
    app_idx = SRCS.index("/static/app.js")
    for s in JS_SRCS:
        assert SRCS.index(s) > app_idx, s
