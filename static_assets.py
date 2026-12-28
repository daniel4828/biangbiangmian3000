"""Content-hash cache busting for /static files (#1764).

The HTML pages reference assets as ``/static/js/home.js``. Here the server
appends ``?v=<hash of the file>`` to every such reference when it serves the
page, so the URL changes exactly when the file changes. A request whose ``v``
matches the current hash can then be cached by the browser for a year
(``immutable``); a changed file gets a new URL, so deploys are picked up at
once and nobody has to bump version numbers by hand any more.
"""
import hashlib
import re
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

STATIC_DIR = (Path(__file__).resolve().parent / "static")

HASH_LEN = 10

# Quote or "(" + /static/<path> + optional old ?v=… (replaced by the hash).
_REF_RE = re.compile(r"""(["'(])/static/([^"'?#)\s]+)(?:\?v=[^"'#)\s]*)?""")

# rel_path -> ((mtime_ns, size), hash)
_hash_cache: dict[str, tuple[tuple[int, int], str]] = {}


def _resolve(rel_path: str) -> Path | None:
    """The file below static/ for rel_path, or None if it does not exist or
    the path escapes static/."""
    if not rel_path or "\x00" in rel_path:
        return None
    try:
        base = STATIC_DIR.resolve()
        target = (base / rel_path).resolve()
        target.relative_to(base)
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


def asset_hash(rel_path: str) -> str | None:
    """First 10 hex chars of the sha256 of static/<rel_path>; None if missing
    or outside static/. Cached until the file's mtime or size changes."""
    target = _resolve(rel_path)
    if target is None:
        return None
    try:
        st = target.stat()
    except OSError:
        return None
    sig = (st.st_mtime_ns, st.st_size)
    cached = _hash_cache.get(rel_path)
    if cached and cached[0] == sig:
        return cached[1]
    digest = hashlib.sha256(target.read_bytes()).hexdigest()[:HASH_LEN]
    _hash_cache[rel_path] = (sig, digest)
    return digest


def rewrite_static_refs(html: str) -> str:
    """Replace every /static/<file>[?v=old] reference by /static/<file>?v=<hash>.
    References to files that do not exist are left untouched."""
    def repl(m: re.Match) -> str:
        h = asset_hash(m.group(2))
        if h is None:
            return m.group(0)
        return f"{m.group(1)}/static/{m.group(2)}?v={h}"
    return _REF_RE.sub(repl, html)


def versioned_html(name: str) -> tuple[str, str]:
    """(html with hashed asset URLs, ETag) for static/<name>.

    The asset hashes are re-checked on every call (a stat per asset, hashes
    cached by mtime/size), so a changed script changes the page and its ETag.
    A <meta name="app-version"> lets an open page notice that (auto-update.js)."""
    target = _resolve(name)
    if target is None:
        raise FileNotFoundError(f"static/{name}")
    raw = target.read_text(encoding="utf-8")
    html = rewrite_static_refs(raw)
    version = hashlib.sha256(html.encode("utf-8")).hexdigest()[:16]
    html = html.replace("</head>", f'<meta name="app-version" content="{version}"></head>', 1)
    etag = '"' + hashlib.sha256(html.encode("utf-8")).hexdigest()[:16] + '"'
    return html, etag


def html_response(request: Request, name: str, extra_headers: dict | None = None) -> Response:
    """Serve static/<name> with hashed asset URLs. no-cache = the browser may
    store the page but must revalidate each time; an unchanged page costs a
    304 without body."""
    html, etag = versioned_html(name)
    # deploy.sh pulls the files before it restarts the server: in between, the
    # old backend serves new frontend files and a restart is imminent, so open
    # pages must wait (X-App-Ready: 0). Also sent on 304, which updates the
    # stored headers.
    ready = "1" if _BOOT_ETAGS.get(name) == etag else "0"
    headers = {"Cache-Control": "no-cache", "ETag": etag, "X-App-Ready": ready}
    if extra_headers:
        headers.update(extra_headers)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return HTMLResponse(html, headers=headers)


def immutable_ok(path: str, query_v: str | None) -> bool:
    """True when the URL carries the file's current content hash, i.e. it may be
    cached forever."""
    prefix = "/static/"
    if not path.startswith(prefix) or not query_v:
        return False
    h = asset_hash(path[len(prefix):])
    return h is not None and query_v == h


# ETag of every page as this process was started with it.
_BOOT_ETAGS: dict[str, str] = {p.name: versioned_html(p.name)[1] for p in STATIC_DIR.glob("*.html")}
