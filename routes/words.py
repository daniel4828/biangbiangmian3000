"""Word-level helper endpoints the learning core needs: the known-words list,
new-word detection and sentence translation. Moved out of routes/knowledge.py
(#1748) so they survive when the knowledge base is discontinued."""
import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import annotate
import database
import languages
import translator

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Known words (#710) ──────────────────────────────────────────────────────
# Words Daniel knows without having studied them here. Marking one only
# widens zh_annotate's "already known" test (see database.known_words_exists)
# — no card is created and nothing is scheduled, which is the whole point:
# these are words he does NOT want to see again.


class KnownWordRequest(BaseModel):
    word: str
    # #804: known_words is keyed per language (see #803's known_words.lang) —
    # a known French word and a known Chinese word that happen to share a
    # surface form must not silently mark each other known. Defaults to 'zh'
    # so pre-#804 callers (no lang field sent) keep their existing behavior.
    lang: str = "zh"


@router.get("/api/known-words")
def get_known_words(lang: str | None = None):
    return {"words": database.list_known_words(lang)}


@router.post("/api/known-words")
def add_known_word(body: KnownWordRequest):
    word = (body.word or "").strip()
    if not word:
        raise HTTPException(400, "word required")
    database.add_known_word(word, body.lang)
    return {"status": "ok", "word": word, "lang": body.lang}


@router.delete("/api/known-words/{word}")
def delete_known_word(word: str, lang: str = "zh"):
    """Undo. Reports a miss instead of pretending — a 404 here means the
    frontend and the database disagree about what is on the list."""
    if not database.remove_known_word(word.strip(), lang):
        raise HTTPException(404, "word not on the known list")
    return {"status": "ok", "word": word, "lang": lang}


# ── New words of one text (#1006) ───────────────────────────────────────────


class NewWordsRequest(BaseModel):
    text: str
    lang: str = "zh"
    mode: str = "new"   # "new" | "all" (#1018)


@router.post("/api/new-words")
def new_words(body: NewWordsRequest):
    """Which words of `text` Daniel does not know yet, in order of first
    appearance — the same answer the knowledge reader and the book reader get,
    because it is the same call (annotate.annotate_summary, #804).

    The listening-hint slider (#1006) is the caller: its middle state blanks
    everything except these words. It used to decide that in the browser from
    /api/vocab-index + static/hsk_levels.json, which knows nothing about
    known_words (#710), the baseline lists (#922) or the transparent-compound
    rule (#638) — so the same word could count as new while reading and as
    known while reviewing. One judge, one answer.

    Never fails: annotate_summary swallows its own errors and returns [], and
    an empty text is not an error either (a card can have no sentence yet).

    mode="all" (#1018): every word of the text gets a gloss, not just the
    ones Daniel doesn't know yet — the "show every gloss" gesture (#996)
    extended past the new-word table. Same never-raises contract via
    annotate.all_words()."""
    text = (body.text or "").strip()
    if not text:
        return {"words": []}
    if body.mode == "all":
        return {"words": _with_entry_ids(annotate.all_words(text, body.lang), body.lang)}
    _, words = annotate.annotate_summary(text, body.lang)
    return {"words": words}


def _with_entry_ids(words: list[dict], lang: str) -> list[dict]:
    """Tag every word that already has an entry with its word_id (#1042).

    Only mode="all" needs this: a *new* word is by definition one without an
    entry. The reader uses it to make a word Daniel has already studied
    tappable — straight into its detail page — instead of leaving it as the
    display-only gloss #1018 gave it.

    Best-effort like everything else on this path: a lookup failure costs the
    links, not the glosses."""
    if not words:
        return words
    try:
        ids = database.entry_ids_for_forms([w.get("word", "") for w in words], lang)
    except Exception as e:
        logger.warning("new-words: entry id lookup failed for lang=%s — %s", lang, e)
        return words
    for w in words:
        wid = ids.get(w.get("word", ""))
        if wid:
            w["word_id"] = wid

    # #1293: a conjugated form ("hablamos") has no entry of its own unless it
    # was stored verbatim, but its lemma may. Second batched lookup, only for
    # words still without an id whose unambiguous lemma differs from the form.
    pending = [w for w in words
               if not w.get("word_id") and w.get("lemma") and w["lemma"] != w.get("word")]
    if pending:
        try:
            lemma_ids = database.entry_ids_for_forms([w["lemma"] for w in pending], lang)
        except Exception as e:
            logger.warning("new-words: lemma entry id lookup failed for lang=%s — %s", lang, e)
            return words
        for w in pending:
            wid = lemma_ids.get(w["lemma"])
            if wid:
                w["word_id"] = wid
    return words


# ── Whole-sentence translation for the gloss-on overlay (#1111) ────────────
# Companion to /api/new-words above: that endpoint answers "which words are
# new", this one answers "what does this block say in German". Both exist so
# the reading UI (knowledge reader, book reader, review cards, the full-screen
# player) can offer language help without any AI spend — Google Translate via
# translator.py, same as everything else under annotate/.


class TranslateSentencesRequest(BaseModel):
    texts: list[str]
    lang: str = languages.DEFAULT_LANG
    target: str = "de"


_MAX_TRANSLATE_TEXTS = 300
_MAX_TRANSLATE_CHARS = 40000


@router.post("/api/translate-sentences")
def translate_sentences(body: TranslateSentencesRequest):
    """Batch-translate whole blocks (paragraphs/sentences) for the gloss-on
    overlay (#1111), which replaced per-word glosses with a single German
    translation under each block — a wall of tiny word-by-word glosses was
    unreadable. Response length always matches `texts` length exactly.

    Never a 500: a translation failure here is a lost convenience during
    reading, not something that should interrupt it. But it must also never
    hand back Chinese/French/etc. text disguised as German — see the
    same-as-source check below, mirroring annotate/romance.py's _glosses().

    #1177: results are cached in sentence_translations, keyed on the exact
    source text — re-opening the same article, or a second reader hitting the
    same sentence from a different track, must not pay for Google Translate
    twice. Only the cache MISSES go to translate_batch(); hits are spliced
    back in by the final loop below so the response order always matches
    `texts` regardless of which texts were already known.
    """
    texts = body.texts or []
    if not texts:
        return {"translations": []}
    if len(texts) > _MAX_TRANSLATE_TEXTS:
        raise HTTPException(400, f"too many texts (max {_MAX_TRANSLATE_TEXTS})")
    if sum(len(t) for t in texts) > _MAX_TRANSLATE_CHARS:
        raise HTTPException(400, f"total text too long (max {_MAX_TRANSLATE_CHARS} chars)")
    if not languages.is_valid_lang(body.lang):
        raise HTTPException(400, f"unknown lang: {body.lang}")

    cached = database.get_sentence_translations(texts, body.lang, body.target)
    # Dict, not a list: several equal texts in one request must only be
    # translated once, and order is restored from `texts` at the very end
    # regardless of how this dict iterates.
    to_translate = list(dict.fromkeys(t for t in texts if t not in cached))

    fresh: dict[str, str] = {}
    error: str | None = None
    if to_translate:
        source = languages.get_lang_config(body.lang)["translator_source"]
        try:
            translated = translator.translate_batch(to_translate, target=body.target, source=source)
        except Exception as e:
            logger.warning("translate-sentences: batch translation failed — %s", e)
            translated = None
            error = str(e) or "translation failed"

        if translated is not None:
            # translate_batch's contract on failure is "return the input
            # unchanged" (see its docstring / annotate/romance.py's
            # _glosses()) — so a translation that comes back identical to its
            # source (modulo whitespace/case) means the call silently didn't
            # happen, not that the text translates to itself. Passing that
            # through would show Chinese/French text under a "German
            # translation" label.
            for src, tr in zip(to_translate, translated):
                tr = (tr or "").strip()
                fresh[src] = tr if tr and tr.lower() != src.strip().lower() else ""

            # Nothing came back for ANY text that needed translating: that is
            # the endpoint refusing us (#1140), not a batch that happens to
            # translate to itself. Only judged on `to_translate` — cache hits
            # already proved the endpoint works, so they must not be thrown
            # away just because this round's fresh calls all failed.
            if any(t.strip() for t in to_translate) and not any(fresh.values()):
                error = "no translation came back"

            database.save_sentence_translations(fresh, body.lang, body.target)

    out = [cached.get(t, fresh.get(t, "")) for t in texts]
    if error:
        return {"translations": out, "error": error}
    return {"translations": out}


@router.get("/api/translate-selftest")
def translate_selftest(lang: str = languages.DEFAULT_LANG, text: str = "你好，世界。"):
    """Which translation transport actually works from this machine (#1140).

    Open it in the browser when reading help goes quiet everywhere at once —
    it names the failing door and quotes what came back instead (a "Sorry..."
    block page, a consent page, a changed format). Both times this module went
    down, that one line was the whole diagnosis and nothing in the UI carried
    it."""
    if not languages.is_valid_lang(lang):
        raise HTTPException(400, f"unknown lang: {lang}")
    source = languages.get_lang_config(lang)["translator_source"]
    results = translator.selftest(text=text, source=source, target="de")
    # charset spelled out (#1144): read on a phone, the Chinese sample text
    # came back as mojibake because the browser guessed the encoding — which
    # looks like the bug being diagnosed rather than the diagnosis.
    return JSONResponse(
        {"source": source, "target": "de", "text": text,
         "working": [r["transport"] for r in results if r["ok"]],
         "results": results},
        media_type="application/json; charset=utf-8")
