"""
Code-based (AI-free) new-word detection for Chinese text (#638); used by the
book reader and the review cards' word table. (The podcast summary annotation
that this module once also did was removed in #1748.)

Everything needed to do it deterministically is already in the repo, so no AI
call is involved here (except the optional German gloss via translator.py):

  * `static/hsk_levels.json` — 4991 words with their HSK 1-6 level
  * `entries.word_zh`        — the words Daniel already studies (his collection)
  * `annotate/baseline_zh.txt` — HSK 3.0 1-4, the floor he arrived with (#922)
  * `jieba` / `pypinyin`     — segmentation and toned pinyin
  * `translator.py`          — Google Translate for the German gloss

A word is "new" when it is NOT in Daniel's collection AND is either HSK 5+ or
absent from the HSK list entirely (per #638: annotate generously, a redundant
annotation costs nothing, a missing one costs him a lookup).

Entry points: extract_new_words() and extract_all_words(). Both are
best-effort: any failure returns an empty list rather than breaking the page.
"""
import json
import logging
import os
import re

logger = logging.getLogger(__name__)

_HSK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "static", "hsk_levels.json")

# Words at or below this level count as known — Daniel reads at HSK 4-5.
KNOWN_HSK_MAX = 4

_CJK = r"一-鿿"
_ALL_CJK = re.compile(f"^[{_CJK}]+$")

_hsk_cache: dict[str, int] | None = None
_char_cache: dict[str, int] | None = None
_translation_cache: dict[str, str] = {}


def _hsk_levels() -> dict[str, int]:
    """The HSK 1-6 word list, loaded once. An unreadable file degrades to an
    empty table, which makes every word look unknown — noisy, but it still
    annotates rather than silently doing nothing."""
    global _hsk_cache
    if _hsk_cache is None:
        try:
            with open(_HSK_PATH, encoding="utf-8") as f:
                _hsk_cache = {k: int(v) for k, v in json.load(f).items()}
        except Exception as e:
            logger.error("zh_annotate: cannot read %s — %s", _HSK_PATH, e)
            _hsk_cache = {}
    return _hsk_cache


def _char_levels() -> dict[str, int]:
    """Lowest HSK level each character appears at, derived from the word list
    itself. The list only carries 696 single-character entries, far too few to
    judge "is this character basic?", but a character used in any HSK 1-4 word
    ("变" in "变化") is basic by definition. Built once, alongside the word
    table."""
    global _char_cache
    if _char_cache is None:
        levels: dict[str, int] = {}
        for word, level in _hsk_levels().items():
            for ch in word:
                if level < levels.get(ch, 99):
                    levels[ch] = level
        _char_cache = levels
    return _char_cache


def _known_words(words: list[str]) -> set[str]:
    """Which of these words Daniel already knows: studied here
    (entries.word_zh), marked as known without ever studying it (#710,
    known_words), or part of the HSK 3.0 1-4 baseline he brought with him
    (#922, annotate/baseline_zh.txt). The two database lists are queried per
    call (both grow daily, and it is two indexed IN queries); the baseline is a
    static file cached for the process.

    This union is the ONE place that answers "does Daniel know this word".
    Inline annotations in both summaries and the HSK word table under an
    episode all come through here, which is why marking a word known makes it
    disappear from all of them at once."""
    if not words:
        return set()
    from annotate.baseline import baseline_words
    known = set(words) & baseline_words("zh")
    try:
        import database
        known |= database.word_zh_exists(words) | database.known_words_exists(words)
    except Exception as e:
        logger.warning("zh_annotate: collection lookup failed — %s", e)
    return known


def _is_new_word(word: str, hsk: dict[str, int], known: set[str],
                 skip_transparent: bool = False) -> bool:
    """Is this a word Daniel would have to look up? Not in his collection, and
    either HSK 5+ or missing from the list entirely.

    `skip_transparent` (Chinese summary only) drops the main source of noise in
    the "missing from the list" bucket: the list holds 4991 dictionary words,
    so ordinary compounds built from basic characters ("十年", "巨大变化",
    "死掉") land there too. If every character of an unlisted word is itself
    HSK 1-4, Daniel can read it — no annotation. The German summary does not
    use this: a bare Chinese run in German prose needs its pinyin regardless of
    how common its characters are."""
    if word in known:
        return False
    level = hsk.get(word)
    if level is not None:
        return level > KNOWN_HSK_MAX
    if skip_transparent:
        chars = _char_levels()
        return not all(chars.get(ch, 99) <= KNOWN_HSK_MAX for ch in word)
    return True


_PINYIN_PUNCT = str.maketrans("，、。！？；：（）【】《》", ",,.!?;:()[]«»")
_PINYIN_SUBJECTS = {"我", "你", "您", "他", "她", "它", "我们", "你们", "他们", "她们", "大家", "就", "还", "也", "都", "总"}
_PINYIN_OPENING = set("([«“‘")
_PINYIN_CLOSING = set(",.!?;:)]»”’…%")


def _reading(word: str, previous: str, following: str) -> str:
    """pinyin_of(), except for single characters whose common reading as a word
    of their own is not pypinyin's default."""
    if word == "得":  # 你得去 / 跑得快
        return "děi" if previous in _PINYIN_SUBJECTS else "de"
    if word == "地":  # 慢慢地走 / 地很湿
        return "de" if previous and _CJK_CHAR_RE.search(previous) else "dì"
    if word == "长":  # 他长得高 / 路很长
        return "zhǎng" if following in ("得", "了", "着") else "cháng"
    return pinyin_of(word)


def pinyin_text(text: str) -> str:
    """Pinyin of a whole text (#1991), one group per word, line by line:
    "今天很好。" -> "jīntiān hěn hǎo." Everything else stays as it is."""
    import jieba

    jieba.suggest_freq(("今天", "天气"), True)  # one word in jieba's dictionary
    lines = []
    for line in text.split("\n"):
        out = ""
        before = False  # the previous piece asks for a space after it
        words = list(jieba.cut(line, HMM=False))  # HMM glues words together ("我用")
        for i, word in enumerate(words):
            chinese = bool(_CJK_CHAR_RE.search(word))
            piece = (_reading(word, words[i - 1] if i else "", words[i + 1] if i + 1 < len(words) else "")
                     if chinese else word.translate(_PINYIN_PUNCT))
            if (out and (before or chinese) and not out[-1].isspace() and out[-1] not in _PINYIN_OPENING
                    and not piece[:1].isspace() and piece[:1] not in _PINYIN_CLOSING):
                out += " "
            out += piece
            before = chinese or piece != word
        lines.append(out.strip())
    return "\n".join(lines)


def pinyin_of(text: str) -> str:
    """Toned pinyin for one word, syllables joined without spaces
    ("就业" -> "jiùyè"). Returns "" if pypinyin is unavailable."""
    try:
        from pypinyin import pinyin as _pinyin, Style
        return "".join(s[0] for s in _pinyin(text, style=Style.TONE))
    except Exception as e:
        logger.warning("zh_annotate: pinyin failed (%d chars) — %s", len(text), type(e).__name__)
        return ""


def _gloss_de_many(words: list[str]) -> dict[str, str]:
    """German glosses for many words in ONE batched request (#1140).

    🔴 This is the only place that asks Google for a word gloss. It used to be
    one HTTP request per word (_gloss_de below, in a loop over every new word
    of the text), which was tolerable for a summary but not for what the
    read-along screen sends: the full transcript of an 18-minute podcast has
    hundreds of new words, so one tap produced hundreds of sequential requests
    to the free endpoint. Google throttles long before the end of that burst —
    and then EVERY gloss comes back empty, including the whole-block
    translations (/api/translate-sentences) issued right after from the same
    IP. That is exactly how it was reported: "neither the paragraphs nor the
    single words translate any more".

    🔴 A failed lookup is never cached. The old code wrote "" into
    _translation_cache on failure, so one throttled burst poisoned every word
    for the lifetime of the process — and the server only restarts on a
    deploy. Only real answers are remembered; a miss is retried next time.

    Best-effort like the rest of this module: on failure every word simply has
    no gloss (pinyin alone), never a wrong one."""
    wanted = list(dict.fromkeys(w for w in words if w))
    missing = [w for w in wanted if w not in _translation_cache]
    if missing:
        try:
            import translator
            # translate_batch's failure contract is "hand the input back
            # unchanged", so a result equal to its word means no translation
            # happened — not cached, see above.
            translated = translator.translate_batch(missing, target="de", source="zh-CN")
            for w, t in zip(missing, translated):
                t = (t or "").strip()
                if t and t != w:
                    _translation_cache[w] = t
        except Exception as e:
            logger.warning("zh_annotate: batch translation failed for %d words — %s",
                           len(missing), e)
    return {w: _translation_cache.get(w, "") for w in wanted}


def _gloss_de(word: str) -> str:
    """One word's German gloss — a batch of one. Returns "" when translation
    is unavailable, so the caller annotates with pinyin alone instead of
    printing "就业（jiùyè - 就业）"."""
    return _gloss_de_many([word]).get(word, "")


def _segment(text: str) -> list[tuple[str, str]]:
    """(word, pos) pairs from jieba. An import failure yields no pairs, so the
    caller returns the text untouched."""
    try:
        import jieba.posseg as pseg
        return [(w.word, w.flag) for w in pseg.cut(text)]
    except Exception as e:
        logger.warning("zh_annotate: segmentation failed — %s", e)
        return []


def find_new_words(text: str) -> list[str]:
    """The annotatable words of a Chinese text, in order of first appearance:
    multi-character, all-CJK, not in the collection, HSK 5+ or unlisted.

    Proper names are NOT filtered out (#961): a place or person he cannot
    pronounce blocks the sentence exactly like any other unknown word, and the
    German summary has always annotated them for that reason."""
    return _new_words_from_pairs(_segment(text))


def _new_words_from_pairs(pairs: list[tuple[str, str]]) -> list[str]:
    if not pairs:
        return []
    candidates: list[str] = []
    for word, _pos in pairs:
        if len(word) >= 2 and _ALL_CJK.match(word) and word not in candidates:
            candidates.append(word)
    hsk = _hsk_levels()
    known = _known_words(candidates)
    return [w for w in candidates
            if _is_new_word(w, hsk, known, skip_transparent=True)]


def extract_new_words(text: str) -> list[dict]:
    """Scan `text` for every new word (same criteria as annotate_zh_summary,
    reusing _segment/_new_words_from_pairs) and return
    [{word, pinyin, definition_de, hsk}] in order of first appearance.
    `hsk` is None for words absent from the HSK 1-6 table.

    `text` may be plain Chinese or HTML with embedded Chinese runs (e.g. a
    German summary) — jieba tokenizes non-CJK characters (tags, punctuation,
    German words) into their own tokens, and only whole-token, multi-char,
    all-CJK candidates are considered (see _new_words_from_pairs), so no
    pre-stripping of HTML is needed.

    Best-effort like the rest of this module: any failure returns []."""
    if not text or not text.strip():
        return []
    try:
        pairs = _segment(text)
        if not pairs:
            return []
        words = _new_words_from_pairs(pairs)
        hsk = _hsk_levels()
        # One batched request for the whole text (#1140), not one per word:
        # the read-along screen sends a full transcript through here.
        glosses = _gloss_de_many(words)
        return [
            {
                "word": w,
                "pinyin": pinyin_of(w),
                "definition_de": glosses.get(w, ""),
                "hsk": hsk.get(w),
            }
            for w in words
        ]
    except Exception as e:
        logger.warning("zh_annotate: extract_new_words failed — %s", e)
        return []


def _hint_hsk_level(word: str, hsk: dict[str, int]) -> int | None:
    """Hint-only estimate for productive grammar, never an official HSK label.

    Keep complete vocabulary entries authoritative. Unknown compounds are
    NOT reduced to character levels: simple characters can form hard words.
    """
    if word in hsk:
        return hsk[word]
    if len(word) == 2 and word[-1] == '们' and word[0] in '我你他她它您':
        return hsk.get(word[0])
    if len(word) > 1 and word[-1] in '给到完过着了':
        base, suffix = word[:-1], word[-1]
        if base in hsk and suffix in hsk:
            # A noun followed by one of these characters is not sufficient.
            pairs = _segment(base)
            if len(pairs) == 1 and pairs[0][0] == base and pairs[0][1].startswith('v'):
                return max(hsk[base], hsk[suffix])
    return None


def extract_all_words(text: str) -> list[dict]:
    """Every CJK word segment of `text` (not filtered to "new" — the new-word
    criterion doesn't apply here), each carrying pinyin + a German gloss.
    Counterpart to extract_new_words() for the "show every gloss" gesture
    (#996) extended past the new-word table (#1018): Daniel wants the
    translation of every word, not just the ones he doesn't know yet.

    Same segmentation as extract_new_words (jieba via _segment), and shares
    _translation_cache with _gloss_de — a word already glossed as "new"
    elsewhere in the process is free here, and vice versa. Cache misses go
    through one batched translator.translate_batch() call rather than one
    Google request per word.

    Best-effort like the rest of this module: any failure returns []."""
    if not text or not text.strip():
        return []
    try:
        pairs = _segment(text)
        if not pairs:
            return []
        words: list[str] = []
        for w, _pos in pairs:
            if _ALL_CJK.match(w) and w not in words:
                words.append(w)
        if not words:
            return []
        glosses = _gloss_de_many(words)
        hsk = _hsk_levels()
        return [
            {"word": w, "pinyin": pinyin_of(w), "definition_de": glosses.get(w, ""),
             "hsk": hsk.get(w), "hint_hsk": _hint_hsk_level(w, hsk)}
            for w in words
        ]
    except Exception as e:
        logger.warning("zh_annotate: extract_all_words failed — %s", e)
        return []


def segment_words(text: str) -> list[dict]:
    """Segmentation only (#1838): the same words extract_all_words picks, in
    the same order, but no glosses, pinyin or translator call — so it answers
    fast. The listening hint needs only the word boundaries.

    Best-effort: any failure returns []."""
    if not text or not text.strip():
        return []
    try:
        words: list[str] = []
        for w, _pos in _segment(text):
            if _ALL_CJK.match(w) and w not in words:
                words.append(w)
        return [{"word": w} for w in words]
    except Exception as e:
        logger.warning("zh_annotate: segment_words failed — %s", e)
        return []


# (annotate_zh_summary / strip_chinese_annotations / strip_inline_glosses served
# only the removed podcast summaries and were removed with them, #1748.)


# ---------------------------------------------------------------------------
# Script detection (#904)
# ---------------------------------------------------------------------------

_CJK_CHAR_RE = re.compile(r"[一-鿿]")

# A German summary legitimately carries a few Chinese asides — the annotations
# this very module inserts ("(bólínqiáng/柏林墙)") plus whatever names the model
# spells out in hanzi. Measured over the production knowledge base those sit at
# or below 0.023 CJK, while summaries the model mistakenly wrote *in Chinese*
# start at 0.225. 0.10 lands in the empty middle of that gap.
NON_CHINESE_TEXT_MAX_CJK = 0.10


def cjk_ratio(text: str) -> float:
    """Fraction of `text`'s non-whitespace characters that are CJK (0.0 for
    empty text). The shared primitive behind every "which script is this
    written in?" check in the app (ai.py, lang_detect.py, books)."""
    stripped = re.sub(r"\s+", "", text or "")
    if not stripped:
        return 0.0
    return len(_CJK_CHAR_RE.findall(stripped)) / len(stripped)


def is_chinese_text(text: str, threshold: float = 0.2) -> bool:
    """True when at least `threshold` of `text` is CJK. See cjk_ratio()."""
    return cjk_ratio(text) >= threshold
