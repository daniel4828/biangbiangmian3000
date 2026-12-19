"""Book reader API (#836).

Upload an EPUB/PDF once (parsed and paginated in a background thread — a
400-page book takes tens of seconds), then read it one page at a time in
whichever language Daniel is studying. A page is translated and annotated on
first view by books/html_render.py's render_html() and cached, so re-reading and paging back are instant.

Reading position is stored per (book, language): the same book read in
Chinese and in French are two independent progressions through it.
"""
import logging
import os
import re
import threading
import time
import uuid

import account_context
import account_state
import ai
import database
from fastapi import APIRouter, Form, HTTPException, UploadFile

import books
from books.paginate import paginate as paginate_book
from books.rendition import ChapterRenditionError, get_or_create_chapter_rendition
from books.html_render import RenditionError, render_html
from languages import DEFAULT_LANG, is_valid_lang
from routes.utils import ai_disabled

logger = logging.getLogger(__name__)
router = APIRouter()

# Uploaded originals live below the account's files root (T41): "data/books" in
# single-user mode, <files_root>/books for every account in multi-user mode.
# Resolved at call time (never at import time), see _upload_dir().
# Books are big; anything past this is more likely a mistake than a book.
_MAX_UPLOAD_BYTES = 80 * 1024 * 1024
_SOURCE_LANGS = ("de", "en", "zh")

# render_html() decides whether to skip translation by comparing its `source`
# argument against languages.get_lang_config(lang)["translator_source"]
# (books/html_render.py's "already in the target language" branch). That
# table spells Chinese "zh-CN", so a book stored with source_lang='zh' has to be
# translated to that code before being handed to render_html() — otherwise
# "zh" != "zh-CN" and a Chinese book would get round-tripped through Google
# Translate for no reason on every uncached page (#1050).
_RENDER_SOURCE_CODES = {"zh": "zh-CN"}


def _render_source_lang(source_lang: str) -> str:
    return _RENDER_SOURCE_CODES.get(source_lang, source_lang)

# Upload/pagination jobs. Deliberately separate from routes/imports.py's
# _import_jobs: that dict is what the header task indicator reads to label
# vocabulary imports, and a book landing in it would be announced as one.
#
# Account-scoped (#1748, T40): each account has its own job dict, so a job id
# from another account is simply "not found" (404) and never leaks status.
_upload_jobs = account_state.ScopedDict()
_upload_jobs_lock = threading.Lock()
_MAX_UPLOAD_JOBS = 10


def _prune_upload_jobs() -> None:
    jobs = _upload_jobs
    with _upload_jobs_lock:
        for job_id in list(jobs):
            if len(jobs) <= _MAX_UPLOAD_JOBS:
                return
            if jobs[job_id]["status"] != "running":
                del jobs[job_id]


def _safe_filename(name: str) -> str:
    """A filesystem-safe basename, uniquified. Uploads keep a recognisable
    name (they are the only copy of the file), but nothing from the client
    is allowed into the path itself."""
    base = os.path.basename(name or "book")
    base = re.sub(r"[^\w.\-]+", "_", base, flags=re.UNICODE).strip("._") or "book"
    return f"{uuid.uuid4().hex[:8]}_{base[:80]}"


def _upload_dir() -> str:
    return account_context.files_dir("books")


def _own_file(path: str | None) -> str | None:
    """`path` if it is an existing file this account may touch, else None.

    book.file_path comes from the account's own database, but the file is
    still only used when it lies below the account's files root (real paths
    compared, so symlinks and ".." cannot lead out of it). Single-user mode
    keeps the old behaviour: any stored path (older books, test fixtures)."""
    if not path or not os.path.isfile(path):
        return None
    if account_context.multi_user_enabled():
        root = os.path.realpath(account_context.files_dir())
        real = os.path.realpath(path)
        if os.path.commonpath([root, real]) != root:
            logger.error("books: stored file path outside the account root: %s", path)
            return None
    return path


def _resolve_lang(lang: str | None) -> str:
    lang = lang or DEFAULT_LANG
    if not is_valid_lang(lang):
        raise HTTPException(status_code=400, detail=f"Unknown language: {lang}")
    return lang


@router.get("/api/books")
def list_books():
    """Every uploaded book with its per-language reading progress."""
    return {"books": database.list_books()}


@router.post("/api/books")
async def upload_book(
    file: UploadFile,
    title: str | None = Form(None),
    source_lang: str | None = Form(None),
    char_budget: int = Form(books.DEFAULT_CHAR_BUDGET),
):
    """Store an uploaded EPUB/PDF and parse it in the background.

    Returns {job_id}; poll /api/books/upload-progress/{job_id}. Nothing is
    written to the database until the file has actually yielded text — a
    scan-only PDF or a DRM'd EPUB fails the job instead of creating a book
    that opens to a blank page.
    """
    if source_lang and source_lang not in _SOURCE_LANGS:
        raise HTTPException(
            status_code=400,
            detail=f"source_lang must be one of {', '.join(_SOURCE_LANGS)}")
    char_budget = max(300, min(int(char_budget or books.DEFAULT_CHAR_BUDGET), 5000))

    try:
        fmt = books.format_from_filename(file.filename)
    except books.BookExtractionError as e:
        raise HTTPException(status_code=400, detail=str(e))

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File is too large ({len(content) // (1024 * 1024)} MB, limit "
                   f"{_MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")

    upload_dir = _upload_dir()
    os.makedirs(upload_dir, exist_ok=True)
    path = os.path.join(upload_dir, _safe_filename(file.filename))
    with open(path, "wb") as fh:
        fh.write(content)

    job_id = uuid.uuid4().hex[:8]
    label = title or os.path.basename(file.filename or "book")
    jobs = _upload_jobs  # scoped view; the spawned thread carries the account
    with _upload_jobs_lock:
        jobs[job_id] = {"status": "running", "message": f"Reading {label}…",
                        "title": label, "started_at": time.time()}
    _prune_upload_jobs()

    def _run():
        try:
            result = books.ingest_file(path, file.filename, title=title,
                                       source_lang=source_lang,
                                       char_budget=char_budget)
            with _upload_jobs_lock:
                started = jobs.get(job_id, {}).get("started_at", time.time())
                jobs[job_id] = {
                    "status": "done",
                    "message": f"{result['title']} — {result['page_count']} pages",
                    "title": result["title"], "summary": result, "started_at": started,
                }
        except Exception as e:
            # The file is useless without a book row, so don't leave it behind.
            try:
                os.remove(path)
            except OSError:
                pass
            # The book title is the user's own content: not in the log (T71).
            logger.warning("books: upload job %s (%s) failed — %s", job_id, fmt, type(e).__name__)
            logger.debug("books: upload %s failure detail: %s", label, e)
            with _upload_jobs_lock:
                started = jobs.get(job_id, {}).get("started_at", time.time())
                jobs[job_id] = {"status": "error", "message": "Upload failed",
                                "title": label, "error": str(e),
                                "started_at": started}

    account_context.spawn(_run)
    return {"job_id": job_id}


@router.get("/api/books/upload-progress/{job_id}")
def upload_progress(job_id: str):
    job = _upload_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job id")
    return job


@router.patch("/api/books/{book_id}")
def patch_book(book_id: int, body: dict):
    """Edit title/author/source_lang after upload (#882) — upload metadata is
    frequently wrong (file metadata gives "AI" as a title, or nothing at
    all). format/page_count/char_budget describe the actual pagination and
    are deliberately not editable here — changing them would put the row at
    odds with book_pages.
    """
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    fields: dict = {}
    if "title" in body:
        title = (body.get("title") or "").strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title cannot be empty")
        fields["title"] = title
    if "author" in body:
        fields["author"] = (body.get("author") or "").strip() or None
    if "source_lang" in body:
        source_lang = body.get("source_lang")
        if source_lang not in _SOURCE_LANGS:
            raise HTTPException(
                status_code=400,
                detail=f"source_lang must be one of {', '.join(_SOURCE_LANGS)}")
        fields["source_lang"] = source_lang

    if fields:
        database.update_book(book_id, **fields)
    return database.get_book(book_id)


@router.delete("/api/books/{book_id}")
def delete_book(book_id: int):
    """Delete a book, its pages, its cached renditions and the uploaded file.

    Archived read-along audio rows/files of an earlier version (#1050) are
    left alone: that feature was removed in #1748, its data stays.
    """
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    database.delete_book(book_id)
    path = _own_file(book.get("file_path"))
    if path:
        try:
            os.remove(path)
        except OSError as e:  # the row is gone either way; say so in the log
            logger.warning("books: could not delete %s — %s", path, e)
    return {"deleted": True}


def render_book_page(book: dict, page: dict, lang: str) -> tuple[str, list[dict], bool]:
    """(text, new_words, cached) for one page of `book` in `lang`, generating
    and caching it on a miss.

    "Check the rendition cache, else render_html() and save it". Raises
    RenditionError on failure; nothing is written to the database in that case.
    """
    cached = database.get_book_rendition(book["id"], page["page_no"], lang)
    if cached:
        return cached["text"], cached["new_words"], True
    source = _render_source_lang(book["source_lang"])
    text, new_words = render_html(page["source_text"], lang, source=source)
    database.save_book_rendition(book["id"], page["page_no"], lang, text, new_words)
    return text, new_words, False


@router.get("/api/books/{book_id}/page/{page_no}")
def get_book_page(book_id: int, page_no: int, lang: str | None = None):
    """One page, translated into `lang` and annotated.

    Cached after the first render (`cached` says which it was). A translation
    failure is a 502 with the reason and writes nothing — a page of untouched
    German presented as Chinese would only be discovered halfway down it.
    """
    lang = _resolve_lang(lang)
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    page = database.get_page(book_id, page_no)
    if not page:
        raise HTTPException(
            status_code=404,
            detail=f"Page {page_no} does not exist (book has {book['page_count']} pages)")

    payload = {
        "book_id": book_id,
        # book_pages.id — distinct from page_no (which repeats across every
        # book) — is what the read-along audio track is keyed on (#1050).
        "page_id": page["id"],
        "title": book["title"],
        "author": book.get("author"),
        "page_no": page_no,
        "page_count": book["page_count"],
        "ref_label": page.get("ref_label"),
        "lang": lang,
        "source_lang": book["source_lang"],
        "source_text": page["source_text"],
    }

    try:
        text, new_words, cached = render_book_page(book, page, lang)
    except RenditionError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {**payload, "text": text, "new_words": new_words, "cached": cached}


# ── Chapters (#864) ──────────────────────────────────────────────────────────
# One book chapter at a time, generated on demand (Daniel clicks a button —
# nothing here runs automatically). Same "background thread + poll" shape as
# upload, but there's no need for a job dict of its own: the chapter row
# already carries status/error, so the poll just re-fetches the chapter list.
_summarize_running = account_state.ScopedSet()  # per account: book/chapter ids collide across DBs
_summarize_lock = threading.Lock()


def _localize_chapter_row(chapter: dict, lang: str) -> dict:
    """Return `chapter` (a list_chapters() row) with title_zh/concept_zh
    replaced by their `lang` translation — field names stay the same so the
    frontend doesn't need a language-specific rendering path (#894).

    Only summarized chapters have anything to translate. A translation
    failure must not take down the whole list: the row keeps its Chinese
    fields and gets a `rendition_error` the frontend can show inline."""
    if chapter.get("status") != "summarized":
        return chapter
    out = dict(chapter)
    try:
        rendition = get_or_create_chapter_rendition(chapter, lang, fields="short")
    except ChapterRenditionError as e:
        out["rendition_error"] = str(e)
        return out
    if rendition["title"]:
        out["title_zh"] = rendition["title"]
    if rendition["concept"]:
        out["concept_zh"] = rendition["concept"]
    return out


@router.get("/api/books/{book_id}/chapters")
def get_book_chapters(book_id: int, lang: str | None = None):
    """Table of contents, deriving it from book_pages on first call.

    available=False (with a human-readable reason) for PDFs — their
    ref_label is the real page number, not a chapter marker, so grouping it
    would yield one fake "chapter" per page — and for EPUBs with no
    detectable heading structure.

    `lang` (#894): zh (default) reads title_zh/concept_zh untouched, exactly
    as before. Any other language lazily translates and caches those two
    short fields per chapter — the list view never touches summary_zh/
    examples_zh, so it only ever pays for the cheap half of the translation.
    """
    lang = _resolve_lang(lang)
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    if book["format"] != "epub":
        return {"chapters": [], "available": False,
                "reason": "PDF 没有章节信息，本功能目前只支持 EPUB"}

    chapters = database.derive_chapters(book_id)
    if not chapters:
        return {"chapters": [], "available": False,
                "reason": "这本书没有可识别的章节标题"}
    if lang != DEFAULT_LANG:
        chapters = [_localize_chapter_row(ch, lang) for ch in chapters]
    return {"chapters": chapters, "available": True, "reason": None}


@router.post("/api/books/{book_id}/rescan-chapters")
def rescan_book_chapters(book_id: int):
    """Re-read the original upload to pick up its table of contents (#881),
    for a book uploaded before nav.xhtml/toc.ncx parsing existed.

    Re-cutting an existing book's pages is exactly what #836 forbids — it
    would shift every cached rendition and reading position by an unknown
    amount — so this only ever touches ref_label. It re-parses and re-paginates
    the original file with today's code and requires the result to be
    byte-for-byte identical (same page count, same source_text per page) to
    what's already stored; the same file, the same char_budget and the same
    pagination code can only diverge if the underlying file changed since
    upload, and that is exactly the case where silently re-slicing would be
    unsafe. A mismatch changes nothing and reports 400.
    """
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    if book["format"] != "epub":
        raise HTTPException(status_code=400, detail="只有 EPUB 支持章节重新识别")
    path = _own_file(book.get("file_path"))
    if not path:
        raise HTTPException(status_code=400, detail="找不到原始文件，请重新上传这本书")

    try:
        extracted = books.epub.extract(path)
    except books.BookExtractionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    fresh_pages = paginate_book(extracted["blocks"], book["char_budget"])

    existing = database.get_all_pages(book_id)
    if len(fresh_pages) != len(existing) or any(
            fp["source_text"] != ep["source_text"] for fp, ep in zip(fresh_pages, existing)):
        raise HTTPException(
            status_code=400,
            detail="重新解析得到的分页与已存内容不一致，这本书需要重新上传才能识别章节")

    database.update_page_ref_labels(book_id, [p.get("ref_label") for p in fresh_pages])
    result = database.rescan_chapter_labels(book_id)
    return {
        "chapters": result["chapters"],
        "available": bool(result["chapters"]),
        # Same contract as GET .../chapters: an empty list always comes with a
        # reason, or the page renders a blank panel that explains nothing.
        "reason": None if result["chapters"] else "这本书没有可识别的章节标题",
        "stale_summarized_count": result["stale_summarized_count"],
    }


@router.get("/api/books/{book_id}/chapters/{number}")
def get_book_chapter(book_id: int, number: int, lang: str | None = None):
    """One full chapter. `lang` (#894): zh (default) returns the _zh columns
    untouched. Any other language lazily translates and caches all four
    fields (title/concept/summary/examples); on failure the Chinese fields
    are returned as-is plus a `rendition_error` explaining why."""
    lang = _resolve_lang(lang)
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    chapter = database.get_chapter(book_id, number)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    if lang == DEFAULT_LANG or chapter.get("status") != "summarized":
        return chapter
    try:
        rendition = get_or_create_chapter_rendition(chapter, lang, fields="full")
    except ChapterRenditionError as e:
        return {**chapter, "rendition_error": str(e)}
    return {
        **chapter,
        "title_zh": rendition["title"] or chapter["title_zh"],
        "concept_zh": rendition["concept"] or chapter["concept_zh"],
        "summary_zh": rendition["summary"] or chapter["summary_zh"],
        "examples_zh": rendition["examples"] or chapter["examples_zh"],
    }


@router.post("/api/books/{book_id}/chapters/{number}/summarize")
def summarize_book_chapter(book_id: int, number: int):
    """Kick off DeepSeek summarization for one chapter in a background
    thread; poll GET .../chapters or .../chapters/{number} for the result.

    Repeat submissions while one is already running for this chapter get
    409, not a second thread racing the first to write the same row.
    """
    if ai_disabled():
        # Offline/hard-offline: edge cases aside, the call would just hang on
        # a dead socket until it times out. Say so instead.
        raise HTTPException(status_code=400, detail="AI is disabled (offline mode)")
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    chapter = database.get_chapter(book_id, number)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")

    key = (book_id, number)
    running = _summarize_running  # scoped view; the spawned thread carries the account
    with _summarize_lock:
        if key in running:
            raise HTTPException(status_code=409, detail="This chapter is already being summarized")
        running.add(key)

    def _run():
        try:
            text = database.chapter_source_text(book_id, number)
            if not text or not text.strip():
                database.set_chapter_error(book_id, number, "Chapter has no source text")
                return
            label = chapter.get("ref_label") or f"第{number}章"
            result = ai.summarize_book_chapter(text, book_title=book["title"], chapter_label=label)
            database.save_chapter_summary(
                book_id, number,
                title_zh=result["title_zh"], title_en=result["title_en"],
                concept_zh=result["concept_zh"], summary_zh=result["summary_zh"],
                examples_zh=result["examples_zh"],
            )
        except Exception as e:
            logger.warning("books: chapter summary failed (book=%s, ch=%s) — %s",
                           book_id, number, type(e).__name__)
            logger.debug("books: chapter summary failure detail: %s", e)
            database.set_chapter_error(book_id, number, str(e))
        finally:
            # A leaked entry here means this chapter can never be
            # (re)generated again for the rest of the process's life.
            with _summarize_lock:
                running.discard(key)

    account_context.spawn(_run)
    return {"status": "started"}


@router.post("/api/books/{book_id}/progress")
def save_progress(book_id: int, body: dict):
    """Remember where Daniel is: body {lang, page_no}."""
    book = database.get_book(book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")
    lang = _resolve_lang(body.get("lang"))
    try:
        page_no = int(body.get("page_no"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="page_no must be an integer")
    if not 1 <= page_no <= book["page_count"]:
        raise HTTPException(
            status_code=400,
            detail=f"page_no out of range (1–{book['page_count']})")
    database.set_book_progress(book_id, lang, page_no)
    return {"book_id": book_id, "lang": lang, "last_page": page_no}
