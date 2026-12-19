"""Translate-then-annotate pipeline for HTML text (book pages).

Moved verbatim from knowledge/rendition.py (#1748) when the knowledge base was
removed: the e-book reader (routes/books.py) is the only remaining caller.
Only the markup-agnostic part stayed; the per-episode renditions are gone.
"""
import logging
import re

import annotate
import languages
import translator

logger = logging.getLogger(__name__)


# Page text is HTML (<p> paragraphs, <b> lead sentences). Sending that whole
# blob to Google Translate is wrong twice over: the free endpoint rejects
# anything past ~5000 characters, and it reorders/eats tags. So we split the
# markup into tag and text nodes here, translate only the text, and put the
# tags back untouched — the rendition keeps exactly the markup the source
# had.
_TAG_RE = re.compile(r"(<[^>]*>)")
# The free Google endpoint's limit is ~5000 chars; translator.py uses the same
# 4500 budget for its own batching.
_CHUNK_CHAR_BUDGET = 4500
_SEP = "\n"


def _translate_html_strict(html: str, target: str, source: str = "de") -> str:
    """Translate the text nodes of `html`, leaving every tag byte-identical.

    Strict on purpose (#804): any failure raises so the caller can report it
    instead of storing German text under a French label. Text nodes are sent
    in newline-joined chunks under the endpoint's size limit; if a chunk comes
    back with a different number of lines than it went out with (Google
    occasionally merges or splits lines) that chunk's nodes are retried one at
    a time, which is slower but keeps every node aligned with its position in
    the document.
    """
    parts = _TAG_RE.split(html)
    text_idx = [i for i, part in enumerate(parts)
                if not part.startswith("<") and part.strip()]
    if not text_idx:
        return html

    chunks: list[list[int]] = []
    budget = 0
    for i in text_idx:
        if chunks and budget + len(parts[i]) > _CHUNK_CHAR_BUDGET:
            chunks.append([])
            budget = 0
        elif not chunks:
            chunks.append([])
        chunks[-1].append(i)
        budget += len(parts[i]) + 1

    for chunk in chunks:
        originals = [parts[i].strip() for i in chunk]
        translated = translator.translate_strict(
            _SEP.join(originals), target=target, source=source)
        lines = (translated or "").split(_SEP)
        if len(lines) != len(originals):
            logger.info(
                "books.html_render: line-count mismatch (%d vs %d), retrying node by node",
                len(lines), len(originals))
            lines = [translator.translate_strict(o, target=target, source=source)
                     for o in originals]
        for i, orig, line in zip(chunk, originals, lines):
            line = (line or "").strip()
            if not line:
                raise RuntimeError("translator returned an empty segment")
            # Keep the original node's surrounding whitespace so words don't
            # get glued to an adjacent tag.
            lead = parts[i][:len(parts[i]) - len(parts[i].lstrip())]
            trail = parts[i][len(parts[i].rstrip()):]
            parts[i] = f"{lead}{line}{trail}"
    return "".join(parts)


class RenditionError(Exception):
    """No rendition could be produced. Callers must report the reason
    instead of writing (or returning) anything — #804 is explicit that a
    half-translated or untranslated text must never be stored or served
    as if it were a real rendition."""


def render_html(html: str, lang: str, source: str = "de") -> tuple[str, list[dict]]:
    """Translate `html` into `lang` and annotate its new words.

    The whole translate-then-annotate pipeline, with nothing episode-specific
    left in it, so the book reader (#836) renders a book page by one
    implementation and one set of annotation results.

    `html` must be markup whose text lives in text nodes (<p>/<b>/…): only
    those are sent to the translator, so the caller gets its markup back
    byte-identical. Raises RenditionError on any failure — a caller must
    never be handed source-language text wearing a target-language label.
    """
    if not languages.is_valid_lang(lang):
        raise RenditionError(f"unknown language: {lang!r}")
    html = (html or "").strip()
    if not html:
        raise RenditionError("nothing to render (empty text)")

    target = languages.get_lang_config(lang)["translator_source"]
    if target == source:
        # Already in the target language: annotate only, don't round-trip it
        # through the translator (which would paraphrase perfectly good text).
        translated = html
    else:
        try:
            translated = _translate_html_strict(html, target=target, source=source)
        except Exception as e:
            logger.warning("books.html_render: translation failed (%s→%s) — %s",
                           source, target, e)
            raise RenditionError(f"translation failed: {e}") from e
        translated = (translated or "").strip()
        if not translated:
            raise RenditionError("translation returned empty text")

    return annotate.annotate_summary(translated, lang)
