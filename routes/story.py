import asyncio
import concurrent.futures
import json
import logging
import math
import os
import random
import re
import sqlite3
import threading

import jieba
import database
import ai
import languages
import tts
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .utils import ai_disabled, leaf_ids, queue_mgr, MULTI_LANG
from . import tasks

KAHNEMAN_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "kahneman_chapters.json")

# 每次 Kahneman AI 调用最多处理的词数（词太多会漏词、句子质量下降）
MAX_KAHNEMAN_BATCH = 10

# Again 单句重生成的成本动作标签（issue #578）——按故事模式区分；
# get_api_costs 会把相邻的同标签 "… Again Sentences" 动作合并成一行。
_AGAIN_ACTION_LABELS = {
    # mode="podcast" kept alongside "knowledge" (issue #654 renamed the
    # identifier for *new* stories; historical mode='podcast' stories still
    # regenerate single sentences through generate_sentence_for_word below).
    "podcast": "Podcast Again Sentences",
    "knowledge": "Knowledge Again Sentences",
    "book": "Book Again Sentences",
    "kahneman": "Kahneman Again Sentences",
    # "news"/"briefing" are historical identifiers (#512, #1011) whose stories
    # still regenerate single sentences; "contextsummary" is the live mode.
    "news": "News Again Sentences",
    "briefing": "News Again Sentences",
    "contextsummary": "Kontextsummary Again Sentences",
    "paste": "Paste Again Sentences",
}

# 知识库素材正文截断长度（issue #661）——与 knowledge/article.py 的
# _MAX_ARTICLE_CHARS 一致，是上下文窗口的长度护栏，不是省钱考量
# （成本已实测约 $0.003/次，见 #661）。
_KNOWLEDGE_MATERIAL_MAX_CHARS = 15000


def _knowledge_material(episode: dict) -> str:
    """Return the text to feed knowledge-mode story generation for `episode`.

    issue #661: prefer the full transcript (transcript_zh, truncated to
    _KNOWLEDGE_MATERIAL_MAX_CHARS) — Daniel explicitly asked for this when
    the feature shipped; #561 switched to summary_de purely to cut
    cost/latency (skip fact-check + fewer tokens per call), which stopped
    mattering once the per-generation cost was confirmed to be ~$0.003. Rows
    synced down before this change (or otherwise missing a transcript) may
    only have summary_de — fall back to it rather than erroring, so old
    episodes keep working.

    issue #776: each selected source now gets its own AI call (see the
    knowledge branch below), so there's no longer a shared context-window
    budget to split across sources — every source gets the full
    _KNOWLEDGE_MATERIAL_MAX_CHARS, same as when only one was ever selected."""
    transcript = (episode.get("transcript_zh") or "").strip()
    if transcript:
        return transcript[:_KNOWLEDGE_MATERIAL_MAX_CHARS]
    return (episode.get("summary_de") or "").strip()[:_KNOWLEDGE_MATERIAL_MAX_CHARS]


def _contextsummary_material(episode: dict) -> str:
    """Return the text Kontextsummary summarizes for `episode` (issue #1027).

    Unlike knowledge mode (_knowledge_material above), this reads the AI
    summary, not the raw transcript. Two reasons:

    * Daniel's goal for this mode is "read my briefing in the morning while
      reviewing the day's words", and the rule that makes that work is "every
      point of the source has to show up". That is only satisfiable against a
      text that is already condensed — summary_de of an F.A.Z. Frühdenker is
      ~3.5k chars with ~10 topics, one per due word.
    * transcript_zh is truncated at _KNOWLEDGE_MATERIAL_MAX_CHARS, and a
      newsletter body routinely exceeds it. Demanding full coverage of a text
      we already cut off is a rule that cannot be met.

    summary_de is <p>/<b> HTML (#567), so tags are flattened first — the model
    would otherwise spend attention on markup, and stray tags leak into
    sentences. Rows without a summary (never processed, or synced down before
    the summary existed) fall back to the transcript rather than failing:
    knowledge mode's material is still usable material, just less ideal.
    """
    import podcast
    summary = podcast._summary_to_plain_text(episode.get("summary_de"))
    if summary:
        return summary[:_KNOWLEDGE_MATERIAL_MAX_CHARS]
    return _knowledge_material(episode)


def _knowledge_sources(episode_ids: list[int] | None,
                       material_of=_knowledge_material) -> tuple[list[dict], str]:
    """Build the knowledge-mode `sources` list (+ overall `kind`) from selected
    episode ids. Extracted from the knowledge branch of _generate_and_store_body
    (issue #865) so book mode's single-chapter source (_book_source below) can
    share everything downstream of "sources exists" — one AI-call pipeline for
    both, per #643's single-pipeline principle.

    #752 let episode_ids hold several source items; #776 removed the
    interleaving machinery so each source now gets its own call(s), one at a
    time — sources[] only includes items that actually have material, an id
    that resolves to nothing usable is dropped with a warning rather than
    failing the whole batch (Daniel picking 3 items where 1 has no transcript
    yet shouldn't block the other 2). Raises ValueError (never returns an
    empty list) when nothing usable was selected."""
    if not episode_ids:
        raise ValueError("Knowledge mode requires selecting at least one source item.")
    episodes = []
    for eid in episode_ids:
        episode = database.get_episode(eid)
        if not episode:
            raise ValueError(f"Knowledge item {eid} not found.")
        episodes.append(episode)
    sources: list[dict] = []
    for eid, episode in zip(episode_ids, episodes):
        material = material_of(episode)
        if not material:
            logger.warning("story  knowledge item %d has no transcript/summary — skipped", eid)
            continue
        ep_kind = episode.get("kind") or "podcast"
        sources.append({
            "title": episode.get("title") or "",
            "kind": ep_kind,
            # #790: always the in-app knowledge detail page, never the
            # external video/article URL — the detail page carries the
            # summary, bilingual transcript and new-word table, and has
            # its own "Open ↗" button to the original. Hash shape must
            # match the frontend router (app.js): podcasts keep the
            # legacy #podcast-<id>, everything else is #knowledge-<id>
            # (the old f"/#{ep_kind}-…" produced dead #video-<id> links).
            "url": f"/#{'podcast' if ep_kind == 'podcast' else 'knowledge'}-{eid}",
            "material": material,
        })
    if not sources:
        raise ValueError("Selected item has no transcript or summary yet.")
    # kind recorded in gen_params (issue #654): single source keeps its own
    # kind, multiple sources collapse to "mixed" — there is no single kind to
    # show in the frontend once items are combined.
    kind = sources[0]["kind"] if len(sources) == 1 else "mixed"
    return sources, kind


def _book_source(chapter_id: int | None) -> dict:
    """Build a knowledge-pipeline `source` dict from one book chapter (#865).

    Only single-chapter selection is supported (unlike knowledge mode's
    multi-select) — Daniel's ask was "pick a book, pick a chapter", not a
    reading list. material = the chapter's Chinese summary (so the model
    grasps the point first) followed by the chapter's original text (for
    detail), same truncation budget as knowledge mode
    (_KNOWLEDGE_MATERIAL_MAX_CHARS) since it goes through the same prompt.
    Missing original text (e.g. pages were pruned) is not an error — the
    summary alone is still usable material.

    Never silently falls back to a plain story: missing chapter id, unknown
    chapter, or a chapter that hasn't been summarized yet all raise
    ValueError with a message the setup modal can show as-is."""
    if not chapter_id:
        raise ValueError("Book mode requires selecting a chapter.")
    chapter = database.get_chapter_by_id(chapter_id)
    if not chapter:
        raise ValueError(f"Book chapter {chapter_id} not found.")
    if chapter.get("status") != "summarized" or not chapter.get("summary_zh"):
        raise ValueError("这一章还没有生成摘要，请先在书籍页点「✨ 生成摘要」。")
    book = database.get_book(chapter["book_id"])
    book_title = book["title"] if book else ""
    chapter_label = chapter.get("title_zh") or chapter.get("ref_label") or ""
    title = f"《{book_title}》第{chapter['number']}章 · {chapter_label}" if book_title else f"第{chapter['number']}章 · {chapter_label}"

    raw_text = database.chapter_source_text(chapter["book_id"], chapter["number"]) or ""
    plain_text = ai._HTML_TAG_RE.sub(" ", raw_text).strip()
    material = f"【本章中文摘要】\n{chapter['summary_zh']}"
    if plain_text:
        material += f"\n\n【本章原文】\n{plain_text[:_KNOWLEDGE_MATERIAL_MAX_CHARS]}"

    return {
        "title": title,
        "kind": "book",
        "url": f"/#book-{chapter['book_id']}-chapter-{chapter['number']}",
        "material": material,
        # Not part of the ai.generate_podcast_sentences contract (it only
        # reads title/kind/url/material) — kept here so the concept_zh
        # step and Again single-sentence regen can build the chapter label
        # without a second database round trip.
        "chapter": chapter,
    }


def _parse_episode_ids(episode_ids: str | None, episode_id: int | None) -> list[int]:
    """Parse the multi-select `episode_ids` query param (issue #752) into a
    deduped, order-preserving list of ints.

    `episode_ids` is a comma-separated string like "12,34,56" from the new
    multi-select frontend. Falls back to the single legacy `episode_id` param
    when `episode_ids` is absent — old bookmarked URLs / iOS shortcuts using
    the singular param keep working unchanged. Malformed fragments (empty,
    non-numeric) are dropped rather than raising: one bad id in a multi-select
    submission shouldn't blow up the whole generation."""
    if not episode_ids:
        return [episode_id] if episode_id else []
    seen: set[int] = set()
    result: list[int] = []
    for chunk in episode_ids.split(","):
        chunk = chunk.strip()
        if not chunk.lstrip("-").isdigit():
            continue
        eid = int(chunk)
        if eid not in seen:
            seen.add(eid)
            result.append(eid)
    return result

# 《思考，快与慢》原书的 5 个部分（Part）—— 按章节号区间划分。
# 数据文件不存部分信息，统一在此按章节号计算，保证一致性。
_KAHNEMAN_PARTS = [
    (1, 9, 1, "两个系统", "Two Systems"),
    (10, 18, 2, "启发法与偏见", "Heuristics and Biases"),
    (19, 24, 3, "过度自信", "Overconfidence"),
    (25, 34, 4, "选择", "Choices"),
    (35, 38, 5, "两个自我", "Two Selves"),
]

# 部分序号 → 中文数字（用于「第一部分」等标签）
_PART_CN_NUM = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五"}
# 部分序号 → 罗马数字（原书英文用「Part I.」格式）
_PART_ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}


def _attach_part(chapter: dict) -> dict:
    """Return a copy of `chapter` with part_number / part_zh / part_en attached."""
    num = chapter.get("number")
    for lo, hi, pnum, pzh, pen in _KAHNEMAN_PARTS:
        if num is not None and lo <= num <= hi:
            return {
                **chapter,
                "part_number": pnum,
                "part_zh": f"第{_PART_CN_NUM[pnum]}部分 {pzh}",
                "part_en": f"Part {_PART_ROMAN[pnum]}. {pen}",
            }
    return dict(chapter)


# Suppress jieba's startup log messages
jieba.setLogLevel(logging.ERROR)


def _add_tokens(sentences: list[dict], lang: str = "zh") -> list[dict]:
    """Ensure every sentence has tokens in [[text, word_id_or_null], ...] format.

    New stories already have AI-provided tokens stored in the DB.
    Old stories without tokens fall back to segmentation (word_id=null for all):
    jieba for zh, whitespace-preserving split for other languages (so the
    frontend can rejoin tokens back into the exact original string).
    """
    for s in sentences:
        if s.get("tokens"):
            continue
        zh = s.get("sentence_zh") or ""
        # Multi-language stories carry the language per sentence (#1378); an
        # unknown/legacy "multi" falls through to the whitespace split.
        s_lang = s.get("lang") or lang
        if not zh:
            s["tokens"] = []
        elif s_lang == "zh":
            s["tokens"] = [[tok, None] for tok in jieba.lcut(zh)]
        else:
            s["tokens"] = [[tok, None] for tok in re.findall(r"\s+|\S+", zh)]
    return sentences

logger = logging.getLogger(__name__)
router = APIRouter()

# In-flight background story generations, keyed by f"{deck_id}/{category}".
# Guards against starting a second generation for the same deck+category while
# one is already running (e.g. the frontend polling repeatedly in background mode).
_generating: set[str] = set()
_gen_lock = threading.Lock()


def _log_story(story: dict) -> None:
    if not logger.isEnabledFor(logging.DEBUG):
        return
    sentences = story.get("sentences", [])
    lines = [f"  Story id={story['id']} ({len(sentences)} sentences):"]
    for s in sentences:
        lines.append(f"    {s['position']+1}. {s['sentence_zh']}")
        lines.append(f"       {s['sentence_en']}")
    logger.debug("\n".join(lines))


def _get_cards_for_story(deck_id: int, category: str, lang: str | None = None) -> list:
    if database.ensure_daily_targets(lang):
        queue_mgr.invalidate()
    if category == "unified":
        cards = database.get_due_cards_unified(deck_id, lang=lang)
    else:
        ids = leaf_ids(deck_id, category, lang=lang)
        if not ids:
            return []
        # sibling_suppression=True: each word appears only once across all categories
        # (the AI prompt should not receive the same word from both Listening and Reading)
        # root_deck_id is mandatory (#883): without it every daily leaf deck lets
        # through its own new_per_day quota, so a deck tree with dozens of dated
        # leaves handed the AI hundreds of new words the queue caps at zero —
        # paid for, never reviewed. The review queue passes it (routes/review.py).
        cards = (database.get_due_cards_multi(ids, category, root_deck_id=deck_id)
                 if len(ids) > 1
                 else database.get_due_cards(ids[0], category))
        # Sentence notes are standalone — never embed them in AI-generated stories
        cards = [c for c in cards if c.get("note_type") != "sentence"]

    if logger.isEnabledFor(logging.DEBUG):
        logger.debug(
            "=== [story] 发给 AI 的词表（AI词表）===\n"
            "  deck=%d  cat=%s  共 %d 词（埋藏卡已排除，new/learning已交错，这就是故事句子的顺序）:\n%s",
            deck_id, category, len(cards),
            "\n".join(
                f"  {c.get('word_zh', '?'):<16}  {c.get('pinyin', ''):<28}  [{c.get('state', '?')}]"
                for c in cards
            ) or "  (empty)",
        )
    return cards


CHUNK_SIZE = 70


def _generate_story_sentences(cards: list, *, topic, max_hsk, model, progress_key,
                               grammar_focus, grammar_pct, mode, lang: str = "zh",
                               batch_size: int | None = None) -> tuple[list, str]:
    """Generate story sentences, splitting into chunks of CHUNK_SIZE when cards > CHUNK_SIZE.

    batch_size (issue #574): user-chosen words-per-AI-call from the setup modal;
    overrides CHUNK_SIZE when set."""
    chunk_limit = batch_size if batch_size and batch_size > 0 else CHUNK_SIZE
    if len(cards) <= chunk_limit:
        return ai.generate_story(cards, topic=topic, max_hsk=max_hsk, model=model,
                                 progress_key=progress_key, grammar_focus=grammar_focus,
                                 grammar_pct=grammar_pct, mode=mode, lang=lang)

    chunks = [cards[i:i + chunk_limit] for i in range(0, len(cards), chunk_limit)]
    logger.info("story  CHUNKED %d cards → %d chunks of ≤%d", len(cards), len(chunks), chunk_limit)
    def _run_chunk(chunk):
        ai.raise_if_cancelled(progress_key)
        return ai.generate_story(
            chunk, topic=topic, max_hsk=max_hsk, model=model,
            progress_key=None,  # suppress per-chunk progress spam
            grammar_focus=grammar_focus, grammar_pct=grammar_pct, mode=mode, lang=lang,
        )

    def _progress(done: int):
        ai._set_progress(progress_key, phase="generating",
                         msg=f"Generating chunk {done}/{len(chunks)}…",
                         percent=5 + int(85 * done / len(chunks)))

    ai.raise_if_cancelled(progress_key)
    _progress(0)
    results: list = [None] * len(chunks)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    try:
        index_of = {executor.submit(_run_chunk, ch): i for i, ch in enumerate(chunks)}
        done_count = 0
        for fut in concurrent.futures.as_completed(index_of):
            results[index_of[fut]] = fut.result()  # first failure propagates
            done_count += 1
            ai.raise_if_cancelled(progress_key)
            _progress(done_count)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    all_sentences: list[dict] = []
    for chunk_sentences, _p in results:
        all_sentences.extend(chunk_sentences)
    return all_sentences, results[0][1]


ALLOWED_MODELS = {
    "glm-4-flash",
    "glm-4-air",
    "deepseek-v4-flash",
    "deepseek-v4-pro",
    "qwen-turbo",
    "claude-haiku-4-5-20251001",
    "claude-sonnet-4-6",
    "claude-opus-4-6",
    "gpt-5-mini",
    "gpt-5",
    # gpt-5.1 retired here and in the model dropdown (#731) — gpt-5.6-luna
    # does the same job at a sixth of the price. Old stories that stored it
    # fall back via _validated_model; its pricing row stays in
    # database/stats.py so historical cost records still resolve.
    "gpt-5.6-luna",
    "gpt-5.6-terra",
    "gpt-5.6-sol",
    "gpt-6-luna",
    "gpt-6-sol",
    "gpt-6.1-sol",
    "gpt-6.2-sol",
    "gpt-6-astra",
    "glm-5",
    "glm-4.7",
    "glm-4.7-flashx",
    "glm-4.7-flash",
}
DEFAULT_MODEL = ai.DEFAULT_MODEL


# Frontend placeholder meaning "let the server pick" — the default the model
# dropdown carries for paste (#910) and contextsummary (#1011). It is
# deliberately NOT in ALLOWED_MODELS: it is not a model.
SERVER_MODEL_SENTINEL = "briefing-server"


def _pipeline_model(model: str | None) -> str:
    """Model for the briefing-style pipeline modes — paste (#910) and
    contextsummary (#1011): the dropdown is not locked.

    Both share the briefing pipeline but not its reason for having been
    OpenAI-only — DeepSeek censors *news*, and neither pasted text nor a
    knowledge-base item is news. Same call knowledge mode already made
    (#561/#640). The news auto-fetch that made that lock necessary is gone
    entirely since #1011.

    BRIEFING_MODEL stays the default, and is also where an unknown model falls
    back to: it is the configuration this pipeline is actually verified on.
    Never resolve it when the user did pick a model — resolve_briefing_model()
    probes the API on first use.
    """
    if model and model != SERVER_MODEL_SENTINEL:
        if model in ALLOWED_MODELS:
            return model
        # 同 _validated_model：静默用错模型是 #721 三个月没被发现的原因。
        logger.warning("pipeline model %r not in ALLOWED_MODELS — using BRIEFING_MODEL", model)
    return ai.resolve_briefing_model()


def _requested_model(model: str | None, mode: str) -> str:
    """Validate the dropdown's pick, but keep SERVER_MODEL_SENTINEL intact for
    the two modes that understand it (paste/contextsummary, #910/#1011).

    The routes validate before _generate_and_store, and _validated_model would
    turn the sentinel into DEFAULT_MODEL right here — paste's branch, which
    reads the sentinel as "resolve BRIEFING_MODEL", would then silently run on
    DeepSeek instead. Every other mode falls through to normal validation, so
    the sentinel can never reach an API call as if it were a model name.
    """
    if model == SERVER_MODEL_SENTINEL and mode in ("paste", "contextsummary"):
        return model
    return _validated_model(model)


def _validated_model(model: str | None, default: str | None = None) -> str:
    if model and model in ALLOWED_MODELS:
        return model
    fallback = default or DEFAULT_MODEL
    if model:
        # 静默丢弃用户选的模型正是 #721 三个月没被发现的原因：下拉框加了
        # gpt-5.6-*，白名单忘了同步，界面照常显示成功但用的是别的模型。
        logger.warning("model %r not in ALLOWED_MODELS — falling back to %s", model, fallback)
    return fallback


def _generate_and_store(deck_id: int, category: str, today: str, cards: list, *,
                        topic, max_hsk, model, grammar_focus, grammar_pct, mode,
                        chapter_ids, articles=None, progress_key, lang: str | None = None,
                        origin: str | None = None, episode_ids: list[int] | None = None,
                        batch_size: int | None = None,
                        book_chapter_id: int | None = None) -> dict | None:
    """Generate a story for `cards`, persist it, and return the stored story
    (with sentences) — or an error dict on failure, or None if there is nothing
    to generate. Shared by the synchronous GET, the background thread, and regenerate.

    `lang`: resolved target language (query param, or database.get_deck_lang(deck_id)
    if the caller didn't resolve it already). Overrides get_deck_lang so the lang
    tab the user is on wins even for an aggregate deck spanning multiple languages.

    Sets ai._story_progress[progress_key] to a "starting" state up front; the
    generate functions update it during the run. Callers own terminal cleanup.
    """
    if not cards:
        return None
    lang = lang or database.get_deck_lang(deck_id)
    ai._story_progress[progress_key] = {"phase": "starting", "msg": "Starting…", "percent": 5}
    # #642: a fresh run starts with a fresh log — the previous run's lines would
    # otherwise stay on the loading screen and read as if they belonged to this one.
    ai.reset_story_log(progress_key)
    # #980: same reasoning for the loading screen's source buttons — the
    # previous run's chapters must not linger next to this run's progress bar.
    ai.reset_story_sources(progress_key)
    action_label = _action_label_for_story(mode, deck_id)
    with database.action_context(action_label):
        # Comma repair is off the critical path: zh cards only, in a daemon thread
        # on copies (the story prompt does not wait for it). The thread opens the
        # same action context so cost rows keep their label (issue #578).
        zh_cards = [dict(c) for c in cards
                    if (c.get("word_lang") or lang or "zh") == "zh"]
        if zh_cards:
            def _fix_commas_bg():
                try:
                    with database.action_context(action_label):
                        ai.fix_definition_commas(zh_cards)
                except Exception as e:
                    logger.warning("fix_commas background run failed: %s", e)
            threading.Thread(target=_fix_commas_bg, daemon=True).start()
        result = _generate_and_store_body(
            deck_id, category, today, cards,
            topic=topic, max_hsk=max_hsk, model=model, grammar_focus=grammar_focus,
            grammar_pct=grammar_pct, mode=mode, chapter_ids=chapter_ids,
            articles=articles, progress_key=progress_key, lang=lang,
            origin=origin, episode_ids=episode_ids, batch_size=batch_size,
            book_chapter_id=book_chapter_id,
        )
    # A new story means the word→position mapping changed — invalidate every
    # in-memory session queue so the review order picks up the narrative order on
    # next access (issue #454). This lives here, not in the regenerate endpoint,
    # because all three generation paths go through it: the synchronous GET, the
    # background thread, and regenerate. Only regenerate invalidated before, so a
    # story first generated by GET /api/story (the "none yet → generate" path) left
    # the queue on its pre-story learning-first order and the session started at a
    # sentence in the middle of the story (issue #783).
    # Full invalidation is coarse but cheap: queues are rebuilt lazily.
    if result and not (isinstance(result, dict)
                       and (result.get("error") or result.get("cancelled"))):
        queue_mgr.invalidate()
    return result


def _action_label_for_story(mode: str, deck_id: int) -> str:
    """Cost-modal action label for a story generation run (issue #525)."""
    if mode == "contextsummary":
        return "Generate Kontextsummary"
    if mode == "kahneman":
        return "Generate Kahneman Story"
    if mode == "paste":
        return "Generate Paste Story"
    if mode == "knowledge":
        return "Generate Knowledge Review"
    if mode == "book":
        return "Generate Book Review"
    deck = database.get_deck(deck_id)
    deck_name = deck["name"] if deck else str(deck_id)
    return f"Generate Story: {deck_name}"


def _generate_and_store_body(deck_id: int, category: str, today: str, cards: list, *,
                             topic, max_hsk, model, grammar_focus, grammar_pct, mode,
                             chapter_ids, articles, progress_key, lang: str,
                             origin: str | None, episode_ids: list[int] | None,
                             batch_size: int | None = None,
                             book_chapter_id: int | None = None) -> dict | None:
    kind = None  # knowledge mode's source kind (podcast/video/article, issue #654)
    try:
        if mode == "news":
            # Issue #512: the old auto-fetch-only "news" mode has been removed
            # from new-story generation — briefing (News flow) replaced it.
            # Old stories generated with mode='news' still display fine and
            # their per-word Again regeneration still works (see
            # generate_sentence_for_word below), only *new* full-story
            # generation with this mode is rejected.
            raise ValueError("mode 'news' has been removed — use 'contextsummary' instead")
        if mode == "briefing":
            # Issue #1011: "News flow" was renamed "contextsummary"
            # (Kontextsummary) and repointed from auto-fetched news at the
            # knowledge base — the news fetcher is gone, so this identifier has
            # no source to draw from any more. Old mode='briefing' stories
            # still display fine and their per-word Again regeneration still
            # works (see generate_sentence_for_word below); only *new* full
            # story generation with this identifier is rejected — same pattern
            # as the #512 removal of mode='news' and the #654 rename of
            # mode='podcast'.
            raise ValueError("mode 'briefing' has been renamed — use 'contextsummary' instead")
        if mode == "podcast":
            # Issue #654: the podcast-only story mode was renamed "knowledge"
            # (episodes now cover podcast/video/article sources uniformly).
            # Old mode='podcast' stories still display fine and their per-word
            # Again regeneration still works (see generate_sentence_for_word
            # below), only *new* full-story generation with this identifier
            # is rejected — same pattern as the #512 removal of mode='news'.
            raise ValueError("mode 'podcast' has been renamed — use 'knowledge' instead")
        if lang == MULTI_LANG:
            # #1378: the cross-language session only supports the plain prose
            # modes; the others are built around one language's source material.
            if mode not in ("story", "qa", "expository"):
                raise ValueError(
                    f"mode '{mode}' is not available for the multi-language deck")
        elif lang != "zh":
            # Issue #806: knowledge mode is language-agnostic (the AI writes
            # in the deck's target language regardless of the source
            # material's language) and gets its own feature flag so it isn't
            # bundled with the still-Chinese-only kahneman/paste/briefing
            # modes, which stay gated by extended_story_modes.
            feats = languages.get_lang_config(lang)["features"]
            gate = "knowledge_story_mode" if mode in ("knowledge", "book") else "extended_story_modes"
            if mode in ("kahneman", "paste", "contextsummary", "knowledge", "book") and not feats.get(gate):
                raise ValueError(f"mode '{mode}' is only available for Chinese decks")
        if mode == "kahneman":
            parsed_chapter_ids = [int(x) for x in chapter_ids.split(",") if x.strip()] if chapter_ids else []
            sentences, prompt_text = _generate_kahneman_story_sentences(
                cards, parsed_chapter_ids, model=model, progress_key=progress_key,
                batch_size=batch_size)
        elif mode in ("paste", "contextsummary"):
            # Paste (issue #481) and contextsummary (issue #1011, the renamed
            # "News flow" of #399/#444) share the briefing pipeline: context
            # sentences, Python validation, dedup, fact-check, topic-by-topic
            # regrouping. The only difference is where the source texts come
            # from — the setup modal's textareas for paste, the knowledge base
            # for contextsummary. Both honour the model dropdown (see
            # _pipeline_model): the OpenAI lock only ever existed because
            # DeepSeek censors *news*, and #1011 removed the news fetcher.
            model = _pipeline_model(model)
            logger.info("story  %s model in use: %s", mode, model)
            if mode == "contextsummary":
                # Same multi-select source list as knowledge mode (#752/#776),
                # adapted to the briefing pipeline's article shape. `url` stays
                # the in-app knowledge detail page (#790), so the source line
                # on a card opens the item with its summary and transcript.
                # Rebinding `articles` also persists the material in gen_params
                # below, so Again-regeneration reuses the same source text.
                # #1027: the AI summary, not the transcript — see
                # _contextsummary_material for why this mode reads a different
                # text than knowledge mode does.
                sources, kind = _knowledge_sources(
                    episode_ids, material_of=_contextsummary_material)
                articles = [{"url": src["url"], "title": src["title"],
                             "text": src["material"]} for src in sources]
                logger.info("story  contextsummary kind=%s sources=%d", kind, len(sources))
            # Neither mode auto-fetches anything, so an empty source list
            # surfaces as a clear error inside _generate_briefing_story_sentences
            # rather than silently degrading to a plain story.
            sentences, prompt_text = _generate_briefing_story_sentences(
                cards, articles, model=model, progress_key=progress_key,
                max_hsk=max_hsk, include_context=True, batch_size=batch_size)
        elif mode in ("knowledge", "book"):
            # Book mode (issue #865): shares this entire branch with knowledge
            # mode — the only difference is where `sources` comes from. Book
            # mode builds its single source from a chosen chapter's summary +
            # original text (_book_source) instead of an episode's transcript;
            # everything after that (word splitting, per-source AI calls,
            # prompt concatenation) is byte-for-byte the same pipeline so a
            # fix to one mode's generation quality applies to both (#643's
            # single-pipeline principle).
            if mode == "book":
                sources: list[dict] = [_book_source(book_chapter_id)]
                kind = "book"
                model = _validated_model(model, default=ai.DEFAULT_MODEL)
                logger.info("story  book model in use: %s chapter_id=%s batch_size=%s",
                            model, book_chapter_id, batch_size)
            else:
                sources, kind = _knowledge_sources(episode_ids)
                model = _validated_model(model, default=ai.DEFAULT_MODEL)
                logger.info("story  knowledge model in use: %s kind=%s sources=%d batch_size=%s",
                            model, kind, len(sources), batch_size)
            # Knowledge mode (issue #654, renamed from "podcast" #482/#561):
            # after the knowledge-base generalization (#650) podcast_episodes
            # covers podcast/video/article sources uniformly, so this path
            # needs zero changes beyond the identifier — database.get_episode()
            # already returns any kind. Drops the briefing pipeline (no
            # fact-check / whole-batch validation retry — see
            # generate_podcast_sentences' docstring), one lean call per batch
            # of MAX_NEWS_BATCH words plus missing-word top-ups. The model is
            # the user's dropdown pick, no longer locked to BRIEFING_MODEL.
            # Default is ai.DEFAULT_MODEL (DeepSeek) since #640 — the
            # gpt-5-mini default was inherited from the news path, whose
            # reason (DeepSeek censors news content) doesn't apply here, and
            # kahneman has always run on DeepSeek. If an item's topic does
            # trip DeepSeek's filter, the per-word fallback sentences make it
            # obvious and the dropdown switches back to GPT without a code change.
            #
            # Material (issue #661): the full transcript (transcript_zh,
            # truncated to _KNOWLEDGE_MATERIAL_MAX_CHARS) is sent, not the
            # German summary — #561 sent only summary_de purely to cut cost/
            # latency, which Daniel confirmed no longer matters at ~$0.003/
            # generation. See _knowledge_material()'s docstring. Rows without
            # a transcript (synced-down snapshots, etc.) fall back to
            # summary_de automatically.
            # #752 let episode_ids hold several source items and crammed them
            # into one AI call with a "source_index" tag per sentence so the
            # model could interleave sources. Daniel didn't want interleaving
            # — he wants source 1 finished before source 2 starts (#776). So
            # each source now gets its own call(s), one at a time, and the
            # results are concatenated in source order. `sources` (built by
            # _knowledge_sources() above for knowledge mode, or as a single
            # book-chapter source for book mode) is never empty at this point —
            # both builders raise ValueError instead of returning one.

            # Split the due-word list evenly across sources (issue #776):
            # remainder words go to the earlier sources (16 words / 3 sources
            # → 6/5/5). Sentences are generated and appended source by source,
            # so the finished story reads "source 1 in full, then source 2"
            # instead of the words being interleaved.
            n_sources = len(sources)
            word_groups: list[list] = []
            start = 0
            for i in range(n_sources):
                size = len(cards) // n_sources + (1 if i < len(cards) % n_sources else 0)
                word_groups.append(cards[start:start + size])
                start += size

            # batch_size (issue #563): user-controlled words-per-call from the
            # setup modal; empty/0 = one call per source, capped at
            # MAX_PODCAST_BATCH (#634). Spreading a source's words over its
            # own material's topics only works if one call sees them all, so
            # one call per source stays the default — but past ~20 words the
            # model starts dropping rules, hence the ceiling.
            per_source_chunks: list[list[list]] = []
            for group in word_groups:
                if not group:
                    per_source_chunks.append([])
                    continue
                chunk_size = (batch_size if batch_size and batch_size > 0
                              else min(len(group), ai.MAX_PODCAST_BATCH))
                per_source_chunks.append(
                    [group[i:i + chunk_size] for i in range(0, len(group), chunk_size)])
            total_calls = sum(len(c) for c in per_source_chunks)

            # #1038: when a source needs several calls, divide its material
            # between them instead of sending the whole transcript every time —
            # the same mismatch #1029 fixed in the briefing pipeline. The prompt
            # tells every call to cover the beginning, middle and end of the
            # material it is given, so N calls on the full transcript produce N
            # passes over the same opening topics while the later half is paid
            # for in input tokens and never used.
            # Material that cannot be cut into as many pieces as there are calls
            # (a short summary, one unbroken paragraph) keeps the old shape:
            # repeating the source is worse coverage, but merging chunks to fit
            # would risk one call overrunning the reply budget.
            per_source_slices: list[list[dict]] = []
            for source, chunks in zip(sources, per_source_chunks):
                parts = (_split_text_into_parts(source.get("material") or "", len(chunks))
                         if len(chunks) > 1 else [])
                if len(parts) != len(chunks):
                    if len(chunks) > 1:
                        logger.info("story  knowledge: material of %r not divisible into "
                                    "%d parts — every call gets the full source",
                                    source.get("title"), len(chunks))
                    per_source_slices.append([source] * len(chunks))
                    continue
                per_source_slices.append([
                    {**source, "material": part,
                     "section_label": f"·第{i + 1}/{len(parts)}段"}
                    for i, part in enumerate(parts)])

            sentences = []
            chunk_prompts = []
            for s_idx, (source, chunks, slices) in enumerate(
                    zip(sources, per_source_chunks, per_source_slices)):
                for c_idx, chunk in enumerate(chunks):
                    if n_sources > 1:
                        label = f" (素材 {s_idx + 1}/{n_sources}"
                        if len(chunks) > 1:
                            label += f" · {c_idx + 1}/{len(chunks)}"
                        label += ")"
                    elif len(chunks) > 1:
                        label = f" ({c_idx + 1}/{len(chunks)})"
                    else:
                        label = ""
                    chunk_sentences, chunk_prompt = ai.generate_podcast_sentences(
                        chunk, slices[c_idx],
                        model=model, max_hsk=max_hsk, progress_key=progress_key,
                        attempt_label=label, lang=lang)
                    sentences.extend(chunk_sentences)
                    if chunk_prompt and total_calls > 1:
                        heading = f"══ 素材 {s_idx + 1}/{n_sources}《{source.get('title') or '（无标题）'}》"
                        if len(chunks) > 1:
                            heading += f" · {c_idx + 1}/{len(chunks)}"
                        heading += " ══"
                        chunk_prompts.append(f"{heading}\n{chunk_prompt}")
                    elif chunk_prompt:
                        chunk_prompts.append(chunk_prompt)
            # #697: this used to store a placeholder string, so knowledge stories —
            # the mode being actively tuned — were the one mode whose prompt you
            # couldn't go back and read.
            prompt_text = "\n\n".join(chunk_prompts)
            if mode == "book":
                # Concept box (#865, Daniel's explicit ask): every sentence gets
                # the chapter label so the review card can show "Chapter N: …"
                # the same way kahneman shows its concept — only set when the
                # model didn't already produce one, never overwritten.
                chapter = sources[0]["chapter"]
                chapter_label = f"第{chapter['number']}章：{chapter.get('title_zh') or chapter.get('ref_label') or ''}"
                for s in sentences:
                    if not s.get("concept_zh"):
                        s["concept_zh"] = chapter_label
        else:
            sentences, prompt_text = _generate_story_sentences(
                cards, topic=topic, max_hsk=max_hsk, model=model,
                progress_key=progress_key, grammar_focus=grammar_focus,
                grammar_pct=grammar_pct, mode=mode, lang=lang,
                batch_size=batch_size)
        for i, s in enumerate(sentences):
            s["position"] = i
        gen_params = _gen_params_dict(
            topic=topic, max_hsk=max_hsk, model=model,
            grammar_focus=grammar_focus, grammar_pct=grammar_pct,
            mode=mode, chapter_ids=chapter_ids, articles=articles, lang=lang,
            origin=origin, episode_ids=episode_ids, batch_size=batch_size, kind=kind,
            book_chapter_id=book_chapter_id)
        # Last checkpoint before the write (#828): everything above is throwaway
        # work, a stored story is not — cancelling and then finding a story you
        # did not want waiting for you is worse than no cancel button at all.
        ai.raise_if_cancelled(progress_key)
        database.create_story(today, category, deck_id, sentences, prompt_text, topic, gen_params, lang=lang)
        story = database.get_active_story(today, category, deck_id, lang=lang)
    except ai.StoryCancelled:
        logger.info("story  CANCELLED deck=%d cat=%s", deck_id, category)
        return {"cancelled": True}
    except Exception as e:
        logger.error("story  generation error: %s", e)
        return {
            "error": True,
            "reason": str(e),
            "model": model,
            "has_history": database.has_story_history(deck_id, category),
        }
    if story:
        story["sentences"] = _add_tokens(database.get_story_sentences(story["id"]), lang=lang)
        logger.info("story  SAVED  deck=%d cat=%s sentences=%d",
                    deck_id, category, len(story["sentences"]))
        _log_story(story)
    return story


def _start_background_generation(deck_id: int, category: str, today: str, cards: list, *,
                                 topic, max_hsk, model, grammar_focus, grammar_pct,
                                 mode, chapter_ids, articles=None, progress_key,
                                 lang: str | None = None, episode_ids: list[int] | None = None,
                                 batch_size: int | None = None,
                                 book_chapter_id: int | None = None) -> None:
    """Spawn a daemon thread that generates+stores a story, recording a terminal
    progress state (done/error) the frontend can poll. De-duped by progress_key."""
    def _run() -> None:
        logger.info("story  BG-START deck=%d cat=%s model=%s", deck_id, category, model)
        try:
            result = _generate_and_store(
                deck_id, category, today, cards,
                topic=topic, max_hsk=max_hsk, model=model,
                grammar_focus=grammar_focus, grammar_pct=grammar_pct,
                mode=mode, chapter_ids=chapter_ids, articles=articles, progress_key=progress_key,
                lang=lang, episode_ids=episode_ids, batch_size=batch_size,
                book_chapter_id=book_chapter_id)
            if isinstance(result, dict) and result.get("cancelled"):
                # Leave no terminal state behind: the user is already gone, and
                # a sticky done/error entry would keep the #821 task indicator
                # and the "Story ready" banner talking about a run nobody
                # wanted finished.
                ai._story_progress.pop(progress_key, None)
                logger.info("story  BG-CANCEL deck=%d cat=%s", deck_id, category)
            elif isinstance(result, dict) and result.get("error"):
                ai._story_progress[progress_key] = {
                    "phase": "error", "percent": 0, "msg": result.get("reason", "Generation failed")}
                logger.warning("story  BG-ERROR deck=%d cat=%s: %s",
                               deck_id, category, result.get("reason"))
            else:
                ai._story_progress[progress_key] = {
                    "phase": "done", "percent": 100, "msg": "Story ready!"}
                logger.info("story  BG-DONE  deck=%d cat=%s", deck_id, category)
        except Exception as e:
            ai._story_progress[progress_key] = {"phase": "error", "percent": 0, "msg": str(e)}
            logger.warning("story  BG-ERROR deck=%d cat=%s: %s", deck_id, category, e)
        finally:
            with _gen_lock:
                _generating.discard(progress_key)
            # A leftover cancel flag would kill the next run for this deck the
            # instant it starts, so it is cleared with the same guarantee.
            ai.clear_cancel(progress_key)

    threading.Thread(target=_run, daemon=True).start()


def _gen_params_dict(*, topic, max_hsk, model, grammar_focus, grammar_pct,
                     mode, chapter_ids, articles=None, lang="zh",
                     origin=None, episode_ids=None, batch_size=None,
                     kind=None, book_chapter_id=None) -> dict:
    """Bundle the story generation settings persisted on each story row, so the
    Again regeneration can reproduce the same style (see generate_sentence_for_word).

    articles: the briefing pipeline's source texts ({url, title, text}) —
    pasted by the user (paste) or built from the selected knowledge items
    (contextsummary, #1011), stored so single-word "Again" regenerations reuse
    the same context.
    origin: "pregen" when the story was created by the morning pregen —
    get_recent_story_keys skips those rows so pregen only ever reproduces
    user-initiated generations instead of feeding on its own output (issue #468).
    episode_ids: knowledge mode's selected source item(s) (issue #482, renamed
    from "podcast" mode in #654; lean pipeline since #561, transcript-first
    material since #661; multi-source since #752) — Again-regen re-fetches
    each item's transcript_zh (falling back to summary_de) by these ids rather
    than reusing `articles` (knowledge stories don't store any). The legacy
    singular `episode_id` key is also written (= episode_ids[0]) so old code
    paths and old story rows reading that key keep working unchanged.
    kind: the selected item's source kind (podcast/video/article, issue #654;
    "mixed" when multiple sources were selected, #752) at generation time —
    purely informational (regen re-derives it from the episode row(s) via
    episode_ids), kept here so the frontend can show what kind of source a
    knowledge story came from without an extra lookup.
    batch_size: user-chosen words-per-AI-call (issue #563 podcast-only, #574 all
    modes); None/0 = each mode's default chunking (knowledge: all at once; story
    family: CHUNK_SIZE; kahneman: per-chapter split capped at MAX_KAHNEMAN_BATCH;
    paste/contextsummary: MAX_NEWS_BATCH). Stored for handoff/reproducibility only —
    Again-regen is single-card.
    book_chapter_id: book mode's selected chapter (issue #865, book_chapters.id)
    — Again-regen re-fetches the chapter (and re-derives its summary+text
    material) by this id, same pattern as episode_ids for knowledge mode.
    Always written (even None) so the key's shape is stable across modes.
    """
    return {
        "mode": mode,
        "topic": topic,
        "max_hsk": max_hsk,
        "model": model,
        "grammar_focus": grammar_focus,
        "grammar_pct": grammar_pct,
        "chapter_ids": chapter_ids,
        "articles": articles,
        "lang": lang,
        "origin": origin,
        "episode_id": episode_ids[0] if episode_ids else None,
        "episode_ids": episode_ids,
        "batch_size": batch_size,
        "kind": kind,
        "book_chapter_id": book_chapter_id,
    }


def _pick_kahneman_chapter(chapter_ids) -> dict | None:
    """Pick one chapter to regenerate a single Again sentence in kahneman mode.

    chapter_ids: the chapters the story was generated from (list/comma-string).
    Picks one at random among them; falls back to a random chapter from the book.
    """
    if not os.path.exists(KAHNEMAN_PATH):
        return None
    with open(KAHNEMAN_PATH, encoding="utf-8") as f:
        all_chapters = json.load(f).get("chapters", [])
    if not all_chapters:
        return None
    ids: list[int] = []
    if isinstance(chapter_ids, str):
        ids = [int(x) for x in chapter_ids.split(",") if x.strip()]
    elif isinstance(chapter_ids, (list, tuple)):
        ids = [int(x) for x in chapter_ids]
    if ids:
        num_map = {ch["number"]: ch for ch in all_chapters}
        pool = [num_map[i] for i in ids if i in num_map]
        if pool:
            return random.choice(pool)
    return random.choice(all_chapters)


def generate_sentence_for_word(card: dict, gen_params: dict | None) -> dict | None:
    """Regenerate ONE sentence for a single word, honoring the deck story's
    generation settings (mode/topic/grammar/model; a random chapter for kahneman).

    Used by the Again background regeneration so the new sentence matches the deck's
    style instead of always being a plain story sentence. Returns a tokenized
    sentence dict (ready for store_again_sentence) or None.
    """
    gp = gen_params or {}
    mode = gp.get("mode") or "story"
    model = _validated_model(gp.get("model"))
    lang = gp.get("lang") or database.get_deck_lang(card["deck_id"])
    # A card from the 🌐 multi-language story is regenerated on its own, in its
    # own deck's language (#1378).
    from_multi = lang == MULTI_LANG
    if from_multi:
        lang = database.get_deck_lang(card["deck_id"])
    # Action label (issue #578): without this the calls logged NULL action_ids
    # and the cost history showed them as cryptic "podcast · legacy" rows.
    # get_api_costs merges adjacent same-label "… Again Sentences" actions into
    # one expandable row, so each click doesn't clutter the list.
    action_label = _AGAIN_ACTION_LABELS.get(mode, "Story Again Sentences")
    try:
        with database.action_context(action_label):
            if mode == "kahneman":
                chapter = _pick_kahneman_chapter(gp.get("chapter_ids"))
                if chapter is not None:
                    sentences = ai.generate_kahneman_sentences([card], chapter, model=model)
                else:  # book data missing → fall back to a plain sentence
                    sentences, _ = ai.generate_story([card], model=model, lang=lang)
            elif mode == "book":
                # Book Again-regen (issue #865): same _book_source() the main
                # generation uses, so a single regenerated sentence stays
                # anchored to the same chapter's material. A chapter that's
                # since been deleted or un-summarized falls back to a plain
                # sentence rather than failing the whole Again click — the
                # user just wanted one word regenerated, not a chapter status
                # report.
                try:
                    source = _book_source(gp.get("book_chapter_id"))
                except ValueError:
                    source = None
                if source:
                    sentences, _ = ai.generate_podcast_sentences(
                        [card], source,
                        model=_validated_model(gp.get("model"), default=ai.DEFAULT_MODEL),
                        max_hsk=gp.get("max_hsk", 3), lang=lang)
                    if sentences and not sentences[0].get("concept_zh"):
                        chapter = source["chapter"]
                        sentences[0]["concept_zh"] = (
                            f"第{chapter['number']}章：{chapter.get('title_zh') or chapter.get('ref_label') or ''}")
                else:
                    sentences, _ = ai.generate_story([card], model=model, lang=lang)
            elif mode in ("knowledge", "podcast"):
                # Knowledge Again-regen (issue #561, renamed from "podcast" in
                # #654): same lean pipeline, one card + one source's material,
                # honoring the story's stored user-picked model (old stories
                # stored gpt-5.1, which is not whitelisted, so
                # _validated_model falls back). mode="podcast" here means a
                # *historical* story (new stories are generated with
                # mode="knowledge" — #654 rejects "podcast" at generation
                # time, but old stories must keep regenerating). Material is
                # transcript_zh with a summary_de fallback (issue #661, see
                # _knowledge_material()); no material at all → plain sentence.
                #
                # There is no reliable way to know which single source (of the
                # story's several, #752) this particular card's earlier
                # sentence came from, and since #776 removed the mechanism
                # that let a call juggle several sources at once, this is a
                # deliberate simplification rather than "let the model pick":
                # just use the first stored source that still has material.
                # Which exact source narrates one regenerated sentence barely
                # matters — what matters is that the style/material stays
                # consistent with the rest of the story.
                episode_ids = gp.get("episode_ids") or ([gp["episode_id"]] if gp.get("episode_id") else [])
                source = None
                for eid in episode_ids:
                    ep = database.get_episode(eid)
                    if not ep:
                        continue
                    material = _knowledge_material(ep)
                    if not material:
                        continue
                    ep_kind = ep.get("kind") or "podcast"
                    source = {
                        "title": ep.get("title") or "",
                        "kind": ep_kind,
                        "url": ep.get("youtube_url") or f"/#{ep_kind}-{ep['id']}",
                        "material": material,
                    }
                    break
                if source:
                    sentences, _ = ai.generate_podcast_sentences(
                        [card], source,
                        model=_validated_model(gp.get("model"), default=ai.DEFAULT_MODEL),
                        max_hsk=gp.get("max_hsk", 3), lang=lang)
                else:
                    sentences, _ = ai.generate_story([card], model=model, lang=lang)
            elif mode in ("news", "paste", "briefing", "contextsummary"):
                # Again-regen for every mode built on the briefing pipeline:
                # one word gets one fresh sentence from the same source texts
                # (no context chain). mode="news"/"briefing" here means a
                # *historical* story — new stories use "contextsummary" (#1011
                # rejects both identifiers at generation time), but old stories
                # must keep regenerating.
                #
                # Model: the story's stored pick (#910) for the live modes, so
                # the regenerated sentence comes from the same model as the rest
                # of the story; historical briefing stories were generated on
                # BRIEFING_MODEL, so they keep resolving it.
                if mode == "briefing":
                    news_model = ai.resolve_briefing_model()
                elif mode in ("paste", "contextsummary"):
                    news_model = _pipeline_model(gp.get("model"))
                else:
                    news_model = model
                articles = gp.get("articles") or []
                if articles:
                    # generic=False only for the historical news/briefing
                    # stories that really were about news.
                    sentences = ai.generate_news_sentences(
                        [card], articles, model=news_model,
                        generic=(mode in ("paste", "contextsummary")))
                else:  # no articles context saved → fall back to a plain sentence
                    sentences, _ = ai.generate_story([card], model=news_model, lang=lang)
            else:
                sentences, _ = ai.generate_story(
                    [card], topic=gp.get("topic"), max_hsk=gp.get("max_hsk", 2),
                    model=model, grammar_focus=gp.get("grammar_focus"),
                    grammar_pct=gp.get("grammar_pct", 75), mode=mode, lang=lang)
    except Exception as e:
        logger.warning("again-regen  generation error for word=%s: %s", card.get("word_zh"), e)
        return None
    if not sentences:
        return None
    if from_multi:
        sentences[0]["lang"] = lang
    _add_tokens(sentences, lang=lang)
    return sentences[0]


@router.get("/api/story/{deck_id}/{category}")
def get_story(deck_id: int, category: str,
              topic: str | None = None, max_hsk: int = 3,
              model: str | None = None,
              grammar_focus: str | None = None, grammar_pct: int = 75,
              mode: str = "story",
              chapter_ids: str | None = None,
              episode_id: int | None = None,
              episode_ids: str | None = None,
              batch_size: int | None = None,
              book_chapter_id: int | None = None,
              no_generate: bool = False,
              background: bool = False,
              lang: str | None = None):
    """Return today's story for (deck_id, category).

    background=False (default): generate synchronously and return the story
      (or an error dict). Used by regenerate flows and callers that block.
    background=True: never block — return the cached story if ready, else kick
      off generation in a daemon thread and return {"generating": True}. The
      frontend polls this endpoint (and /api/story-progress) until the story is
      ready, and can navigate away meanwhile. A failed background run is sticky
      (returns the error dict) so polling stops instead of restarting forever.

    `lang` (optional query param): the active language tab. Resolution rule is
    `lang or database.get_deck_lang(deck_id)` everywhere — lets the frontend force
    a language on an aggregate deck (e.g. "All") that spans several languages.
    """
    today = database.anki_today().isoformat()
    lang = lang or database.get_deck_lang(deck_id)
    parsed_episode_ids = _parse_episode_ids(episode_ids, episode_id)
    # progress_key includes lang: without it, a zh generation and a fr generation
    # started back-to-back for the same aggregate deck+category would collide in
    # the _generating set / ai._story_progress dict (only one runs at a time via
    # _generating, so the *other* language's request would report "generating"
    # for the wrong story, or see the wrong terminal state once it finishes).
    progress_key = f"{deck_id}/{category}/{lang}"

    # Always return today's cached story — custom params only apply when generating a new one
    story = database.get_active_story(today, category, deck_id, lang=lang)
    if story:
        story["sentences"] = _add_tokens(database.get_story_sentences(story["id"]), lang=lang)
        logger.info("story  CACHED deck=%d cat=%s lang=%s sentences=%d story_id=%d",
                    deck_id, category, lang, len(story["sentences"]), story["id"])
        _log_story(story)
        if background:
            ai._story_progress.pop(progress_key, None)  # clear any terminal state
        _maybe_start_topup(story, deck_id, category, lang, today)
        return story

    # Caller only wants an already-generated story (e.g. "use existing" mode):
    # no cached story → return nothing instead of generating a new one.
    if no_generate:
        logger.info("story  NO-GEN (no_generate=1) deck=%d cat=%s — no cached story", deck_id, category)
        return None

    if ai_disabled():
        logger.info("story  DISABLED (DISABLE_AI=1) deck=%d cat=%s", deck_id, category)
        return None

    chosen_model = _requested_model(model, mode)

    # ── Background mode: don't block — start a thread and report progress ──────
    if background:
        # A finished-with-error background run is sticky so polling stops here
        # (the user can retry via regenerate, which overwrites the progress state).
        prog = ai._story_progress.get(progress_key)
        if prog and prog.get("phase") == "error":
            return {
                "error": True,
                "reason": prog.get("msg", "Generation failed"),
                "model": chosen_model,
                "has_history": database.has_story_history(deck_id, category),
            }
        with _gen_lock:
            if progress_key in _generating:
                return {"generating": True}
            cards = _get_cards_for_story(deck_id, category, lang=lang)
            if not cards:
                return None
            _generating.add(progress_key)
        logger.info("story  BG-QUEUE deck=%d cat=%s lang=%s due_cards=%d model=%s mode=%s",
                    deck_id, category, lang, len(cards), chosen_model, mode)
        _start_background_generation(
            deck_id, category, today, cards,
            topic=topic, max_hsk=max_hsk, model=chosen_model,
            grammar_focus=grammar_focus, grammar_pct=grammar_pct,
            mode=mode, chapter_ids=chapter_ids, progress_key=progress_key, lang=lang,
            episode_ids=parsed_episode_ids, batch_size=batch_size,
            book_chapter_id=book_chapter_id)
        return {"generating": True}

    # ── Synchronous mode (default): generate now and return the story ─────────
    cards = _get_cards_for_story(deck_id, category, lang=lang)
    logger.info("story  GENERATE deck=%d cat=%s lang=%s due_cards=%d topic=%r max_hsk=%d model=%s mode=%s",
                deck_id, category, lang, len(cards), topic, max_hsk, chosen_model, mode)
    if not cards:
        return None
    result = _generate_and_store(
        deck_id, category, today, cards,
        topic=topic, max_hsk=max_hsk, model=chosen_model,
        grammar_focus=grammar_focus, grammar_pct=grammar_pct,
        mode=mode, chapter_ids=chapter_ids, progress_key=progress_key, lang=lang,
        episode_ids=parsed_episode_ids, batch_size=batch_size,
        book_chapter_id=book_chapter_id)
    ai._story_progress.pop(progress_key, None)
    return result


@router.post("/api/story/{deck_id}/{category}/regenerate")
def regenerate_story(deck_id: int, category: str,
                     topic: str | None = None, max_hsk: int = 3,
                     model: str | None = None,
                     grammar_focus: str | None = None, grammar_pct: int = 75,
                     mode: str = "story",
                     chapter_ids: str | None = None,
                     episode_id: int | None = None,
                     episode_ids: str | None = None,
                     batch_size: int | None = None,
                     book_chapter_id: int | None = None,
                     body: dict | None = None,
                     lang: str | None = None):
    """Regenerate today's story. body (optional JSON): {"articles": [{"url", "title", "text"}]}
    — pasted texts for mode="paste" (too long to fit in a query string).
    mode="paste" with no articles is an error (issue #396);
    mode="contextsummary" (issue #1011) builds its articles server-side from the
    selected episode_ids, so it ignores the body;
    mode="knowledge" (renamed from "podcast" in #654) uses the episode_id's
    transcript_zh directly (falling back to summary_de for rows without one,
    issue #661), no articles involved (lean pipeline since #561).
    mode="news" (#512), mode="podcast" (#654) and mode="briefing" (#1011) have all
    been retired — they are rejected for *new* generation, but stories already
    stored with any of those identifiers still display and still support per-word
    Again regeneration."""
    if ai_disabled():
        return None
    chosen_model = _requested_model(model, mode)
    today = database.anki_today().isoformat()
    lang = lang or database.get_deck_lang(deck_id)
    parsed_episode_ids = _parse_episode_ids(episode_ids, episode_id)
    progress_key = f"{deck_id}/{category}/{lang}"
    articles = (body or {}).get("articles") or []
    cards = _get_cards_for_story(deck_id, category, lang=lang)
    logger.info("regen  deck=%d cat=%s lang=%s due_cards=%d topic=%r max_hsk=%d model=%s mode=%s articles=%d",
                deck_id, category, lang, len(cards), topic, max_hsk, chosen_model, mode, len(articles))
    if not cards:
        return None
    # Register in _generating so POST .../cancel can reach this run (#868). The
    # cancel endpoint only flags keys it finds there, so before this the Cancel
    # button on the regenerate loading screen could not have worked at all — it
    # would have answered {"cancelled": false} while the run kept spending money.
    # Another generation for the same key already running means this request has
    # nothing of its own to cancel, so leave that registration alone.
    with _gen_lock:
        owns_key = progress_key not in _generating
        if owns_key:
            _generating.add(progress_key)
    try:
        result = _generate_and_store(
            deck_id, category, today, cards,
            topic=topic, max_hsk=max_hsk, model=chosen_model,
            grammar_focus=grammar_focus, grammar_pct=grammar_pct,
            mode=mode, chapter_ids=chapter_ids, articles=articles, progress_key=progress_key, lang=lang,
            episode_ids=parsed_episode_ids, batch_size=batch_size,
            book_chapter_id=book_chapter_id)
    finally:
        # finally: a leaked key makes every later cancel for this deck a silent
        # no-op ("nothing running") and blocks background generation outright.
        if owns_key:
            with _gen_lock:
                _generating.discard(progress_key)
            ai.clear_cancel(progress_key)
    ai._story_progress.pop(progress_key, None)
    # Queue invalidation happens inside _generate_and_store (issue #783).
    return result


# ── 加星句子（issue #692）────────────────────────────────────────────────────
# 复习时看到写得好的句子就地加星，之后集中回看，作为改进生成提示词的正例样本。

@router.post("/api/story-sentence/{sentence_id}/star")
def star_sentence(sentence_id: int, body: dict | None = None):
    starred = bool((body or {}).get("starred", True))
    result = database.set_sentence_starred(sentence_id, starred)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No sentence with id {sentence_id}")
    return result


@router.get("/api/starred-sentences")
def list_starred_sentences(lang: str | None = None, limit: int = 500):
    return {"sentences": database.get_starred_sentences(lang=lang, limit=limit)}


# ── 标记差句子（issue #854，加星的反面）───────────────────────────────────────
# 复习时读到写得别扭/有语法问题的句子就地标记，之后集中回看，作为改进提示词的反例样本。

@router.post("/api/story-sentence/{sentence_id}/flag")
def flag_sentence(sentence_id: int, body: dict | None = None):
    flagged = bool((body or {}).get("flagged", True))
    result = database.set_sentence_flagged(sentence_id, flagged)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No sentence with id {sentence_id}")
    return result


@router.get("/api/flagged-sentences")
def list_flagged_sentences(lang: str | None = None, limit: int = 500):
    return {"sentences": database.get_flagged_sentences(lang=lang, limit=limit)}


# NOT /api/story/{story_id}/prompt: GET /api/story/{deck_id}/{category} is
# registered earlier and would swallow it with category="prompt".
@router.get("/api/story-prompt/{story_id}")
def get_story_prompt(story_id: int):
    """The prompt that generated this story — the point of starring a sentence is
    being able to go back and read it (#697)."""
    result = database.get_story_prompt(story_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No story with id {story_id}")
    return result


# ── 提示词版本库（issue #610；原单份自定义模板见 #581）──────────────────────────

def _require_editable_mode(mode: str) -> None:
    if mode not in ai.DEFAULT_PROMPT_TEMPLATES:
        raise HTTPException(status_code=404,
                            detail=f"Mode '{mode}' has no editable prompt template")


def _validate_template(template: str) -> None:
    if "{words}" not in (template or ""):
        raise HTTPException(status_code=400,
                            detail="Template must contain the {words} placeholder")


@router.get("/api/prompt-template/{mode}")
def get_prompt_template(mode: str):
    """当前生效模板（生效 preset 优先）+ 内置默认 + 可用记号列表 + 版本列表。

    字段 template/default/is_custom/variables 与 #581 时保持一致（向后兼容）；
    presets/active_id 是 #610 新增的版本库信息。
    """
    _require_editable_mode(mode)
    custom = database.get_prompt_template(mode)
    default = ai.DEFAULT_PROMPT_TEMPLATES[mode]
    presets = database.list_prompt_presets(mode)
    active = next((p for p in presets if p["is_active"]), None)
    return {"mode": mode, "template": custom or default, "default": default,
            "is_custom": custom is not None,
            "variables": ai.PROMPT_TEMPLATE_VARIABLES[mode],
            "presets": presets,
            "active_id": active["id"] if active else None}


@router.post("/api/prompt-presets/{mode}")
def create_prompt_preset(mode: str, body: dict):
    """新建一个命名版本并立即设为生效版本。"""
    _require_editable_mode(mode)
    name = ((body or {}).get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name must not be empty")
    template = (body or {}).get("template") or ""
    _validate_template(template)
    try:
        new_id = database.create_prompt_preset(mode, name, template)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409,
                            detail="A preset with that name already exists")
    return {"id": new_id, "mode": mode, "name": name, "is_active": True}


@router.put("/api/prompt-presets/{preset_id}")
def update_prompt_preset(preset_id: int, body: dict):
    """改名和/或改内容；两者都是可选的。"""
    preset = database.get_prompt_preset(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail="Preset not found")
    body = body or {}
    name = body.get("name")
    if name is not None:
        name = name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name must not be empty")
    template = body.get("template")
    if template is not None:
        _validate_template(template)
    try:
        database.update_prompt_preset(preset_id, name=name, template=template)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409,
                            detail="A preset with that name already exists")
    updated = database.get_prompt_preset(preset_id)
    return {"id": preset_id, "name": updated["name"]}


@router.post("/api/prompt-presets/{preset_id}/activate")
def activate_prompt_preset(preset_id: int):
    preset = database.get_prompt_preset(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail="Preset not found")
    database.activate_prompt_preset(preset_id)
    return {"id": preset_id, "mode": preset["mode"], "is_active": True}


@router.delete("/api/prompt-presets/{preset_id}")
def delete_prompt_preset(preset_id: int):
    preset = database.get_prompt_preset(preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail="Preset not found")
    database.delete_prompt_preset(preset_id)
    return {"deleted": True}


@router.delete("/api/prompt-template/{mode}")
def reset_prompt_template(mode: str):
    """取消该 mode 的生效版本（issue #610 起语义变化：不再删除已保存版本，
    只是回落到内置默认模板；原来的 #581 行为是彻底删除唯一的自定义模板，
    效果相同但现在版本本身继续保留，可随时重新 activate）。"""
    _require_editable_mode(mode)
    database.deactivate_prompt_presets(mode)
    return {"mode": mode, "is_active": False}


@router.get("/api/stories")
def list_stories(lang: str | None = None, limit: int = 300):
    """Every story ever generated, newest first — the Archive view (#1023).

    Metadata only (no sentences): the list shows a few hundred rows, and a
    knowledge-mode story's sentences are large. The reader fetches one story.
    """
    return {"stories": database.list_stories(lang=lang, limit=limit)}


@router.get("/api/stories/{story_id}")
def get_one_story(story_id: int):
    """One archived story with all its sentences (#1023). 404 when it's gone."""
    story = database.get_story_detail(story_id)
    if story is None:
        raise HTTPException(404, "story not found")
    story["sentences"] = _add_tokens(story["sentences"], lang=story["lang"])
    return story


@router.get("/api/story/{deck_id}/{category}/history")
def get_history_story(deck_id: int, category: str, lang: str | None = None):
    """Return the most recent story for this deck+category, regardless of date."""
    lang = lang or database.get_deck_lang(deck_id)
    story = database.get_latest_story(deck_id, category, lang=lang)
    if story:
        story["sentences"] = _add_tokens(database.get_story_sentences(story["id"]), lang=lang)
    return story


# ── Top-up for cards the active story does not cover (#1655) ───────────────
# A story only covers the cards due when it was generated. Cards that become
# due later (learning steps, pull-forward, daily top-up) used to fall back to
# their newest sentence from ANY older story — another topic — and the review
# screen waited for that extra request. Now the missing words get a sentence
# in today's style in the background, stored as today's "again" sentence, which
# _attach_again_sentence() already hands to the review card.
_TOPUP_MIN_INTERVAL = 60      # seconds between top-up runs per story
_TOPUP_MAX_CARDS = 40         # per run; the rest follows on the next run
_TOPUP_PER_CARD_MAX = 10      # modes without a batch path: one call per card
_TOPUP_BATCH_MODES = ("story", "qa", "expository")
_topup_last: dict[str, float] = {}
_topup_running: set[str] = set()
_topup_lock = threading.Lock()


def _uncovered_cards(story: dict, cards: list, today: str) -> list:
    covered = {wid for s in story.get("sentences") or [] for wid in (s.get("word_ids") or [])}
    out, seen = [], set()
    for c in cards:
        wid = c.get("word_id")
        if (not wid or wid in covered or wid in seen or c.get("note_type") == "sentence"
                or c.get("category") not in ("listening", "reading", "creating")):
            continue
        seen.add(wid)
        if database.get_again_sentence_for_word(wid, today):
            continue
        out.append(c)
    return out


def _is_patched_fallback(sentence: dict, card: dict, lang: str) -> bool:
    """ai._patch_missing() output: the bare word, not a real sentence."""
    zh = (sentence.get("sentence_zh") or "").strip()
    fallbacks = {(card.get("source_sentence") or "").strip(),
                 languages.fallback_sentence(card["word_zh"], lang).strip()}
    return zh in fallbacks


def _store_topup(card: dict, sentence: dict, today: str, lang: str) -> None:
    database.store_again_sentence(card["deck_id"], card["word_id"], sentence, today)
    try:
        tts.preload(sentence.get("sentence_zh", ""), lang=lang)
    except Exception:
        pass


def _run_topup(key: str, story: dict, deck_id: int, category: str,
               lang: str, today: str) -> None:
    task_id = f"topup:{key}"
    registered = False
    try:
        cards = _get_cards_for_story(deck_id, category, lang=lang)
        missing = _uncovered_cards(story, cards, today)[:_TOPUP_MAX_CARDS]
        if not missing:
            return
        tasks.register(task_id, "sentence", f"Sentences for {len(missing)} new cards")
        registered = True
        gp = story.get("gen_params") or {}
        if isinstance(gp, str):
            try:
                gp = json.loads(gp)
            except (ValueError, TypeError):
                gp = {}
        mode = gp.get("mode") or "story"
        if mode == "briefing":
            return
        logger.info("story  TOP-UP deck=%d cat=%s lang=%s missing=%d mode=%s",
                    deck_id, category, lang, len(missing), mode)
        rest = missing
        if mode in _TOPUP_BATCH_MODES and lang != MULTI_LANG:
            by_id = {c["word_id"]: c for c in missing}
            with database.action_context("Story Top-up Sentences"):
                sentences, _ = ai.generate_story(
                    missing, topic=gp.get("topic"), max_hsk=gp.get("max_hsk", 2),
                    model=_validated_model(gp.get("model")),
                    grammar_focus=gp.get("grammar_focus"),
                    grammar_pct=gp.get("grammar_pct", 75), mode=mode, lang=lang)
            _add_tokens(sentences, lang=lang)
            done = set()
            for s in sentences:
                wids = [w for w in (s.get("word_ids") or []) if w in by_id and w not in done]
                if not wids:
                    continue
                card = by_id[wids[0]]
                if _is_patched_fallback(s, card, lang):
                    continue
                one = dict(s)
                one["word_ids"] = [card["word_id"]]
                _store_topup(card, one, today, lang)
                done.add(card["word_id"])
            rest = [c for c in missing if c["word_id"] not in done]
        for card in rest[:_TOPUP_PER_CARD_MAX]:
            sentence = generate_sentence_for_word(card, gp)
            if sentence:
                _store_topup(card, sentence, today, lang)
    except Exception as e:
        logger.warning("story  TOP-UP failed key=%s: %s", key, e)
    finally:
        if registered:
            tasks.finish(task_id)
        with _topup_lock:
            _topup_running.discard(key)


def _maybe_start_topup(story: dict, deck_id: int, category: str,
                       lang: str, today: str) -> None:
    """Throttled, fire-and-forget. Never blocks the story request."""
    if ai_disabled():
        return
    import time
    key = f"{deck_id}/{category}/{lang}/{story.get('id')}"
    now = time.monotonic()
    with _topup_lock:
        if key in _topup_running or now - _topup_last.get(key, -1e9) < _TOPUP_MIN_INTERVAL:
            return
        _topup_running.add(key)
        _topup_last[key] = now
    threading.Thread(target=_run_topup, args=(key, story, deck_id, category, lang, today),
                     daemon=True).start()


@router.get("/api/sentence-for-word/{word_id}")
def sentence_for_word(word_id: int, card_id: int | None = None):
    """Return the most recent stored sentence containing this word (with translations).

    Fallback for mixed/"All" review when a cross-day card's word is not in the
    currently loaded story, so the card still shows its own correct sentence.
    """
    sentence = database.get_latest_sentence_for_word(word_id)
    today = database.anki_today().isoformat()
    # #1655: a sentence from an older story belongs to another topic. Prefer
    # today's top-up sentence when it exists; never generate here (this request
    # blocks the review screen). The old sentence stays the last resort.
    if card_id is not None and (sentence is None or sentence.get("story_date") != today):
        fresh = database.get_again_sentence_for_word(word_id, today)
        if fresh:
            sentence = fresh
    if sentence is None:
        return {"sentence": None}
    # No deck_id in this endpoint's path — read lang directly off the entry row.
    word = database.get_word(word_id)
    lang = (word or {}).get("lang") or "zh"
    _add_tokens([sentence], lang=lang)
    return {"sentence": sentence}


@router.get("/api/kahneman/chapters")
def kahneman_chapters():
    """Return all chapters from kahneman_chapters.json (without examples to reduce payload)."""
    if not os.path.exists(KAHNEMAN_PATH):
        return {"chapters": [], "available": False}
    with open(KAHNEMAN_PATH, encoding="utf-8") as f:
        data = json.load(f)
    chapters = [
        _attach_part({k: v for k, v in ch.items() if k != "examples_zh"})
        for ch in data.get("chapters", [])
    ]
    return {"chapters": chapters, "available": True}


@router.get("/api/kahneman/chapter/{number}")
def kahneman_chapter(number: int):
    """Return one full chapter (including examples_zh — the book's original quotes)."""
    ch = _load_kahneman_chapter(number)
    if ch is None:
        return {"chapter": None, "available": False}
    return {"chapter": _attach_part(ch), "available": True}


def _load_kahneman_chapter(chapter_id: int) -> dict | None:
    if not os.path.exists(KAHNEMAN_PATH):
        return None
    with open(KAHNEMAN_PATH, encoding="utf-8") as f:
        data = json.load(f)
    for ch in data.get("chapters", []):
        if ch.get("number") == chapter_id:
            return ch
    return None


def _generate_kahneman_story_sentences(
    cards: list, chapter_ids: list[int] | None,
    model: str, progress_key: str | None,
    batch_size: int | None = None,
) -> tuple[list, str]:
    """Distribute cards across selected chapters, call AI once per chapter, merge results."""
    if not os.path.exists(KAHNEMAN_PATH):
        raise RuntimeError("data/kahneman_chapters.json not found. Run python extract_kahneman.py first.")

    with open(KAHNEMAN_PATH, encoding="utf-8") as f:
        all_chapters = json.load(f).get("chapters", [])

    if not all_chapters:
        raise RuntimeError("kahneman_chapters.json is empty.")

    if chapter_ids:
        num_map = {ch["number"]: ch for ch in all_chapters}
        selected = [num_map[cid] for cid in chapter_ids if cid in num_map]
    else:
        selected = random.sample(all_chapters, min(5, len(all_chapters)))

    if not selected:
        raise RuntimeError("No valid chapters selected.")

    # #980: tell the loading screen which chapters this run uses, so it can offer
    # the same "read the material while you wait" buttons knowledge mode has
    # (#929). Reported from here rather than read off the frontend's checkboxes
    # because an empty selection means "random 5" — only this function knows
    # which five.
    ai.set_story_sources(progress_key, [
        {
            "id": ch["number"],
            "kind": "kahneman",
            "title": f"第{ch['number']}章 {ch.get('title_zh') or ''}".strip(),
        }
        for ch in selected
    ])

    n = len(selected)
    # Cap words per AI call: large batches make the model skip words and dilute
    # sentence quality. Extra batches cycle through the selected chapters.
    # batch_size (issue #574): user-chosen override from the setup modal.
    if batch_size and batch_size > 0:
        chunk_size = batch_size
    else:
        chunk_size = min(math.ceil(len(cards) / n), MAX_KAHNEMAN_BATCH)
    chunks = [cards[i:i + chunk_size] for i in range(0, len(cards), chunk_size)]

    all_sentences: list[dict] = []
    prompt_summary = f"kahneman mode — {n} chapters"
    for idx, chunk in enumerate(chunks):
        chapter = selected[idx % n]
        label = f" ({idx + 1}/{len(chunks)})"
        chapter_sentences = ai.generate_kahneman_sentences(
            chunk, chapter, model=model, progress_key=progress_key, attempt_label=label
        )
        all_sentences.extend(chapter_sentences)

    return all_sentences, prompt_summary


def _group_sentences_by_article(sentences: list[dict], articles: list[dict]) -> list[dict]:
    """Regroup chunked news-family sentences topic-by-topic (issue #456).

    Every batch of ai.MAX_NEWS_BATCH words is an independent AI call that
    cycles through ALL articles once, so the concatenated story revisits every
    topic once per batch (production story 1225: article 1 at positions 0, 10,
    20, …). The #454 monotonic-article rule only constrains a single call, not
    the concatenation — this stable sort fixes the whole story: sentences are
    keyed by their article's index in `articles`, so each article becomes one
    contiguous block while batch order is preserved within a block. Sentences
    without a source_url keep their relative order at the end. Batches are
    independent mini-summaries anyway, so regrouping breaks no narrative flow —
    and since the review queue follows sentence positions (#454), reviewing
    becomes topic-by-topic as well."""
    order = {a.get("url"): i for i, a in enumerate(articles) if a.get("url")}
    return sorted(sentences, key=lambda s: order.get(s.get("source_url"), len(articles)))


def _split_text_into_parts(text: str, n: int) -> list[str]:
    """Cut `text` into n contiguous parts of roughly equal length (issue #1029).

    Cuts only at paragraph boundaries; a text with too few paragraphs is cut at
    sentence boundaries instead (both Chinese and Western punctuation — the
    material is a German summary as often as a Chinese transcript). Returns
    FEWER than n parts when the text cannot be cut that many times — the caller
    must check, since silently returning one huge part would put every word of
    a chunk into a single call.
    """
    if n <= 1:
        return [text]
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    sep = "\n\n"
    if len(blocks) < n:
        # Split *after* the delimiter and keep it, so joining with "" gives the
        # original text back, punctuation and spacing included.
        blocks = [b for b in re.split(r"(?<=[。！？!?\n])|(?<=\.\s)", text) if b.strip()]
        sep = ""
    if len(blocks) < n:
        return [text]

    # Cut at the block boundaries closest to the ideal 1/n, 2/n … positions.
    # Growing a part until it passes a running target instead drifts: one part
    # that overshoots by a block pushes the error into every later part.
    cum: list[int] = []
    running = 0
    for b in blocks:
        running += len(b)
        cum.append(running)
    total = running
    cuts: set[int] = set()
    for k in range(1, n):
        ideal = total * k / n
        best = min((i for i in range(len(blocks) - 1) if i not in cuts),
                   key=lambda i: abs(cum[i] - ideal))
        cuts.add(best)

    parts: list[str] = []
    cur: list[str] = []
    for i, block in enumerate(blocks):
        cur.append(block)
        if i in cuts:
            parts.append(sep.join(cur))
            cur = []
    if cur:
        parts.append(sep.join(cur))
    return parts


def _proportional_call_counts(weights: list[int], n: int) -> list[int]:
    """Hand out n AI calls across sources weighted by length (issue #1029).

    Every source with text gets at least one call — a source that got zero
    would be dropped from the story entirely. Only called when n is larger than
    the number of sources, so there are always enough to go round.
    """
    counts = [1 if w > 0 else 0 for w in weights]
    left = n - sum(counts)
    total = sum(w for w in weights if w > 0)
    if left <= 0 or not total:
        return counts
    # Largest remainder, so the leftovers land on the longest sources.
    exact = [(w / total) * left if w > 0 else 0.0 for w in weights]
    for i, e in enumerate(exact):
        counts[i] += int(e)
    left -= sum(int(e) for e in exact)
    for i in sorted(range(len(exact)), key=lambda i: exact[i] - int(exact[i]),
                    reverse=True):
        if left <= 0:
            break
        if weights[i] > 0:
            counts[i] += 1
            left -= 1
    return counts


def _split_material(articles: list[dict], n: int) -> list[list[dict]]:
    """Divide the source material into n contiguous slices (issue #1029).

    Each slice is shaped like `articles` itself, so url/title — and with them
    the card's source line and _group_sentences_by_article's ordering — survive
    unchanged. Returns fewer than n slices when the material cannot be divided
    that far; the caller falls back rather than merging chunks.

    Why this exists: every call used to receive the *whole* source and was told
    to cover every topic in it, so 76 due words produced eight summaries of the
    same newsletter instead of one briefing (#1027 made that mismatch matter).
    """
    if n <= 1 or not articles:
        return [articles]
    texts = [(a.get("text") or "").strip() for a in articles]
    if not any(texts):
        return [articles]

    if n <= len(articles):
        # Fewer calls than sources: keep every source whole and group them,
        # balancing the groups by length. Splitting a source's text here would
        # gain nothing — there is already more material than calls.
        target = sum(len(t) for t in texts) / n
        groups: list[list[dict]] = []
        cur: list[dict] = []
        cur_len = 0
        for i, (article, text) in enumerate(zip(articles, texts)):
            cur.append(article)
            cur_len += len(text)
            left = len(articles) - i - 1
            groups_left = n - len(groups) - 1
            if groups_left > 0 and cur_len >= target and left >= groups_left:
                groups.append(cur)
                cur, cur_len = [], 0
        if cur:
            groups.append(cur)
        return groups

    slices: list[list[dict]] = []
    for article, text, k in zip(articles, texts,
                                _proportional_call_counts([len(t) for t in texts], n)):
        if not k:
            continue
        parts = _split_text_into_parts(text, k)
        for j, part in enumerate(parts):
            label = f"·第{j + 1}/{len(parts)}段" if len(parts) > 1 else ""
            slices.append([{**article, "text": part, "section_label": label}])
    return slices


def _generate_briefing_story_sentences(
    cards: list, articles: list[dict], model: str, progress_key: str | None,
    max_hsk: int = 3, include_context: bool = True,
    batch_size: int | None = None,
) -> tuple[list, str]:
    """Briefing pipeline (issue #399): split cards into batches of
    ai.MAX_NEWS_BATCH, each batch produces its own flowing mini-summary
    (target-word sentences + context sentences attached as context_de). Card
    order = batch order, and within a batch = order of appearance in the summary.

    Callers are paste (#481) and contextsummary (#1011) — both feed it source
    texts they already hold, so `generic=True` (plain content-summary framing
    rather than the news-briefing wording) is now the only framing this
    function uses; the news-briefing wording survives in ai.py solely for
    per-word Again regeneration of historical news/briefing stories.

    Neither caller auto-fetches anything, so the no-articles error below is the
    only guard against an empty run.

    include_context: kept as a parameter (default True) for callers — knowledge
    mode moved to its own lean pipeline (ai.generate_podcast_sentences, issue
    #561) and never calls this one."""
    if not articles:
        raise RuntimeError(
            "This mode requires at least one source text. "
            "Please pick a knowledge item (or paste content) in the setup modal.")

    # batch_size (issue #574): user-chosen words-per-AI-call from the setup modal;
    # empty = the long-standing MAX_NEWS_BATCH default.
    chunk_size = batch_size if batch_size and batch_size > 0 else ai.MAX_NEWS_BATCH
    chunks = [cards[i:i + chunk_size] for i in range(0, len(cards), chunk_size)]

    # #1029: divide the source between the calls instead of handing all of it
    # to each. Since #1027 every call is told to cover every topic of the
    # material it is given, so with the whole source in each one, 76 due words
    # produced eight summaries of the same newsletter rather than one briefing.
    # Material that cannot be cut into as many pieces as there are calls (a
    # short source, or one unbroken paragraph) keeps the old shape: repeating
    # the source is a worse briefing, but merging the chunks to match would
    # risk a single call that overruns the reply budget.
    slices = _split_material(articles, len(chunks))
    if len(slices) != len(chunks):
        logger.info("story  briefing: material not divisible into %d parts — "
                    "every call gets the full source", len(chunks))
        slices = [articles] * len(chunks)

    # Detailed loading-screen progress (issue #407): overall word counter and the
    # source titles being covered, carried through every progress update.
    titles = [a.get("title") or a.get("url") or "" for a in articles]
    titles = [t for t in titles if t][:10]

    all_sentences: list[dict] = []
    prompt_summary = f"briefing pipeline — {len(articles)} source texts"
    words_done = 0
    for idx, (chunk, chunk_articles) in enumerate(zip(chunks, slices)):
        label = f" ({idx + 1}/{len(chunks)})"
        chunk_sentences = ai.generate_briefing_sentences(
            chunk, chunk_articles, model=model, progress_key=progress_key, attempt_label=label,
            max_hsk=max_hsk, generic=True, include_context=include_context,
            progress_extra={
                "words_done": words_done,
                "words_total": len(cards),
                "articles": titles,
            },
        )
        all_sentences.extend(chunk_sentences)
        words_done += len(chunk)

    return _group_sentences_by_article(all_sentences, articles), prompt_summary


@router.get("/api/story/{deck_id}/{category}/count")
def story_count(deck_id: int, category: str, lang: str | None = None):
    """Return sentence count, whether a cached story exists today, and token estimate."""
    today = database.anki_today().isoformat()
    lang = lang or database.get_deck_lang(deck_id)
    has_story = database.get_active_story(today, category, deck_id, lang=lang) is not None
    cards = _get_cards_for_story(deck_id, category, lang=lang)
    with _gen_lock:
        generating = f"{deck_id}/{category}/{lang}" in _generating
    return {
        "count": len(cards),
        "has_story": has_story,
        "generating": generating,
        "estimated_tokens": ai.estimate_story_tokens(len(cards)),
    }


@router.get("/api/story/{deck_id}/{category}/existing")
def story_existing(deck_id: int, category: str, lang: str | None = None):
    """Virtual story from sentences already generated, no AI call (#1723).

    "All" → "Use existing sentences": every due card gets the most recent
    sentence ever generated for its word. Today's sentences are the newest, so
    they win automatically; otherwise an older one is used. Cards without any
    sentence are simply absent (the review shows the bare word). Nothing is
    written — the result is not a stored story and has no id.
    """
    lang = lang or database.get_deck_lang(deck_id)
    cards = _get_cards_for_story(deck_id, category, lang=lang)
    sentences: list[dict] = []
    seen: set[int] = set()
    for c in cards:
        s = database.get_latest_sentence_for_word(c["word_id"])
        if not s or s["id"] in seen:
            continue
        seen.add(s["id"])
        # The word's own language is authoritative; "multi" is never a sentence language.
        s_lang = s.get("lang") or c.get("word_lang") or s.get("story_lang") or lang
        if s_lang == "multi":
            s_lang = c.get("word_lang") or "zh"
        _add_tokens([s], lang=s_lang)
        s["lang"] = s_lang
        s["position"] = len(sentences)
        sentences.append(s)
    logger.info("story  EXISTING deck=%d cat=%s lang=%s cards=%d sentences=%d",
                deck_id, category, lang, len(cards), len(sentences))
    return {"id": None, "existing": True, "topic": "Existing sentences",
            "lang": lang, "sentences": sentences}


@router.get("/api/tts-file")
async def tts_file(text: str, lang: str = "zh"):
    """Return the cached mp3 for text (generating it if needed). Used by the browser Audio API."""
    try:
        path = await tts.get_cached_path(text, lang=lang)
    except tts.NotCachedOffline:
        # Offline with no cached audio — a plain 404 lets the frontend skip
        # this sentence silently instead of showing an error (issue #612).
        raise HTTPException(404, "No cached audio for this text (offline mode)")
    # Content-addressed by (text, lang) — the file at this path never changes,
    # so it's safe to cache aggressively (issue #513).
    return FileResponse(path, media_type="audio/mpeg",
                         headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.post("/api/preload-session/{deck_id}/{category}")
async def preload_session(deck_id: int, category: str, quick: bool = False, lang: str | None = None):
    lang = lang or database.get_deck_lang(deck_id)
    progress_key = f"{deck_id}/{category}/{lang}"
    if quick:
        ids = leaf_ids(deck_id, category, lang=lang) or [deck_id]
        cards = database.get_due_cards_multi(ids, category) if len(ids) > 1 else database.get_due_cards(ids[0], category)
        texts = [c["word_zh"] for c in cards if c.get("word_zh")]
        logger.info("tts  quick preloading %d word audio files", len(texts))
        try:
            if lang == MULTI_LANG:
                # Each word is spoken in its own language (#1378)
                by_lang: dict[str, list[str]] = {}
                for c in cards:
                    if c.get("word_zh"):
                        by_lang.setdefault(c.get("word_lang") or "zh", []).append(c["word_zh"])
                for l, group in by_lang.items():
                    await tts.preload_all_async(group, progress_key=progress_key, lang=l)
            else:
                await tts.preload_all_async(texts, progress_key=progress_key, lang=lang)
        except Exception as e:
            logger.warning("tts  quick preload error: %s", e)
    else:
        today = database.anki_today().isoformat()
        story = database.get_active_story(today, category, deck_id, lang=lang)
        if story:
            sentences = _add_tokens(database.get_story_sentences(story["id"]), lang=lang)
            texts = [s["sentence_zh"] for s in sentences if s.get("sentence_zh")]
            logger.info("tts  preloading %d sentences", len(texts))
            try:
                if lang == MULTI_LANG:
                    # Each sentence is spoken in its own language (#1378)
                    by_lang = {}
                    for s in sentences:
                        if s.get("sentence_zh"):
                            by_lang.setdefault(s.get("lang") or "zh", []).append(s["sentence_zh"])
                    for l, group in by_lang.items():
                        await tts.preload_all_async(group, progress_key=progress_key, lang=l)
                else:
                    await tts.preload_all_async(texts, progress_key=progress_key, lang=lang)
                logger.info("tts  preload done")
            except Exception as e:
                logger.warning("tts  preload error: %s", e)
    tts._preload_progress.pop(progress_key, None)
    return {"ok": True}


@router.get("/api/tts-progress/{deck_id}/{category}")
async def tts_progress(deck_id: int, category: str, lang: str | None = None):
    lang = lang or database.get_deck_lang(deck_id)
    key = f"{deck_id}/{category}/{lang}"
    return tts._preload_progress.get(key, {"done": 0, "total": 0})


@router.post("/api/pregen-today")
async def pregen_today():
    """Morning pregen (issue #458): instead of blindly generating a story for
    every leaf deck (the old behavior — 88 useless mode="story" stories, none
    of which matched what Daniel actually reviews), reproduce the story keys
    (deck_id, category, lang) that were really used on the most recent day with
    real stories (database.get_recent_story_keys), each with its own gen_params
    (mode/topic/grammar/…). `articles` is deliberately dropped — no pregen-able
    mode carries source texts (see _PREGEN_MODES).

    For each key: skip if today's story is already cached, skip if there are no
    due cards today, otherwise generate synchronously and warm the TTS cache.
    A failure on one key is logged and does not stop the remaining keys.
    """
    today = database.anki_today().isoformat()
    if database.ensure_daily_targets(None):
        queue_mgr.invalidate()

    # Master switch (issue #528): when the user has turned morning pre-generation
    # off in the settings, short-circuit before doing any work — the server-side
    # cron still fires POST /api/pregen-today, but nothing is generated and no
    # AI cost is incurred.
    if database.get_app_setting("pregen_enabled", "1") != "1":
        logger.info("pregen-today  DISABLED (pregen_enabled=0, user turned it off)")
        return {"date": today, "disabled": True, "keys": 0, "generated": [],
                "skipped_cached": [], "skipped_no_due": [], "failed": []}

    keys = database.get_recent_story_keys(today)
    # Explicit pregen config (issue #473) takes priority: its gen_params come
    # straight from the settings, never from whatever was regenerated during
    # the day. Heuristic keys (reproduce the user's most recent generations)
    # still fill in anything not configured.
    config = database.get_pregen_config()
    cfg_keys = {(c["deck_id"], c["category"], c["lang"]) for c in config}
    keys = ([{"deck_id": c["deck_id"], "category": c["category"], "lang": c["lang"],
              "gen_params": {"mode": c["mode"], "max_hsk": c["max_hsk"]}}
             for c in config]
            + [k for k in keys
               if (k["deck_id"], k["category"], k["lang"]) not in cfg_keys])
    generated: list[str] = []
    skipped_cached: list[str] = []
    skipped_no_due: list[str] = []
    failed: list[dict] = []

    if ai_disabled():
        logger.info("pregen-today  DISABLED (DISABLE_AI=1), %d candidate keys skipped", len(keys))
        skipped_no_due = [f"{k['deck_id']}/{k['category']}/{k['lang']}" for k in keys]
        return {"date": today, "keys": len(keys), "generated": generated,
                "skipped_cached": skipped_cached, "skipped_no_due": skipped_no_due, "failed": failed}

    for k in keys:
        deck_id, category, lang = k["deck_id"], k["category"], k["lang"]
        label = f"{deck_id}/{category}/{lang}"

        if database.get_active_story(today, category, deck_id, lang=lang):
            logger.info("pregen-today  SKIP-CACHED  %s", label)
            skipped_cached.append(label)
            continue

        cards = _get_cards_for_story(deck_id, category, lang=lang)
        if not cards:
            logger.info("pregen-today  SKIP-NO-DUE  %s", label)
            skipped_no_due.append(label)
            continue

        gp = k["gen_params"] or {}
        mode = gp.get("mode", "story")
        progress_key = f"{deck_id}/{category}/{lang}"
        with _gen_lock:
            already_running = progress_key in _generating
            if not already_running:
                _generating.add(progress_key)
        if already_running:
            logger.info("pregen-today  SKIP-RUNNING  %s (generation already in progress)", label)
            continue
        try:
            chosen_model = _validated_model(gp.get("model"))
            # _generate_and_store blocks for minutes (serial AI calls) — run it
            # off the event loop so the server stays responsive during pregen.
            result = await asyncio.to_thread(
                _generate_and_store,
                deck_id, category, today, cards,
                topic=gp.get("topic"), max_hsk=gp.get("max_hsk", 3), model=chosen_model,
                grammar_focus=gp.get("grammar_focus"), grammar_pct=gp.get("grammar_pct", 75),
                mode=mode, chapter_ids=gp.get("chapter_ids"), articles=None,
                progress_key=progress_key, lang=lang, origin="pregen")
            ai._story_progress.pop(progress_key, None)
            if isinstance(result, dict) and result.get("cancelled"):
                raise RuntimeError("cancelled")
            if isinstance(result, dict) and result.get("error"):
                raise RuntimeError(result.get("reason", "generation failed"))
            n_sentences = len((result or {}).get("sentences", []))
            logger.info("pregen-today  OK  %s mode=%s sentences=%d", label, mode, n_sentences)
            generated.append(label)
        except Exception as e:
            logger.warning("pregen-today  FAIL  %s: %s", label, e)
            failed.append({"key": label, "error": str(e)})
            continue
        finally:
            with _gen_lock:
                _generating.discard(progress_key)

        try:
            await preload_session(deck_id, category, quick=False, lang=lang)
            logger.info("pregen-today  TTS-DONE  %s", label)
        except Exception as e:
            # Story generation already succeeded — a TTS preload failure is only
            # logged, not counted as a failed key.
            logger.warning("pregen-today  TTS-FAIL  %s: %s", label, e)

    logger.info(
        "pregen-today  SUMMARY  date=%s keys=%d generated=%d skipped_cached=%d skipped_no_due=%d failed=%d",
        today, len(keys), len(generated), len(skipped_cached), len(skipped_no_due), len(failed))
    return {"date": today, "keys": len(keys), "generated": generated,
            "skipped_cached": skipped_cached, "skipped_no_due": skipped_no_due, "failed": failed}


# contextsummary/knowledge/book are deliberately absent: picking the source
# material is a one-off act, there is nothing sensible to pre-generate at 06:00
# (issue #1011 removed the news auto-fetch that made "briefing" pregen-able).
_PREGEN_MODES = {"story", "qa", "expository", "kahneman"}
_PREGEN_CATEGORIES = {"listening", "reading", "creating", "unified"}


@router.get("/api/pregen-config")
def get_pregen_config_endpoint():
    """Morning-pregen config rows (issue #473) — what the 06:00 pregen generates
    per (deck, category), independent of the day's ad-hoc regenerations.
    `enabled` (issue #528) is the master switch: when false, pregen-today does
    nothing regardless of these rows."""
    return {"entries": database.get_pregen_config(),
            "enabled": database.get_app_setting("pregen_enabled", "1") == "1"}


@router.put("/api/pregen-enabled")
def put_pregen_enabled(body: dict):
    """Master switch for morning pre-generation (issue #528). body: {"enabled":
    bool}. When off, POST /api/pregen-today short-circuits and generates
    nothing."""
    enabled = bool(body.get("enabled"))
    database.set_app_setting("pregen_enabled", "1" if enabled else "0")
    logger.info("pregen-enabled  set to %s", enabled)
    return {"ok": True, "enabled": enabled}


@router.get("/api/day-cutoff-hour")
def get_day_cutoff_hour_endpoint():
    """The hour (0-23) at which a new Anki day begins (issue #588). Before this
    hour, late-night reviews still count as the previous day and the next day's
    cards stay out of the stack."""
    return {"hour": database.get_day_cutoff_hour()}


@router.put("/api/day-cutoff-hour")
def put_day_cutoff_hour(body: dict):
    """Set the day-boundary hour (issue #588). body: {"hour": int 0-23}.
    Refreshes the in-memory cache so anki_today() picks it up immediately."""
    try:
        hour = int(body.get("hour"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="hour must be an integer")
    if not 0 <= hour <= 23:
        raise HTTPException(status_code=400, detail="hour must be between 0 and 23")
    database.set_app_setting("day_cutoff_hour", str(hour))
    database.refresh_day_cutoff_hour()
    logger.info("day-cutoff-hour  set to %s", hour)
    return {"ok": True, "hour": hour}


@router.put("/api/pregen-config")
def put_pregen_config(body: dict):
    """Replace the config rows for one deck. body: {"deck_id": int,
    "entries": [{"category", "mode", "max_hsk", "lang"?}]} — an empty entries
    list clears the deck's config (every category back to heuristic pregen)."""
    deck_id = body.get("deck_id")
    entries = body.get("entries") or []
    if not deck_id or not database.get_deck(deck_id):
        return {"error": True, "reason": f"unknown deck_id {deck_id!r}"}
    for e in entries:
        if e.get("category") not in _PREGEN_CATEGORIES:
            return {"error": True, "reason": f"invalid category {e.get('category')!r}"}
        if e.get("mode") not in _PREGEN_MODES:
            return {"error": True, "reason": f"invalid mode {e.get('mode')!r}"}
    database.set_pregen_config(deck_id, entries)
    logger.info("pregen-config  deck=%s set to %s", deck_id,
                [(e["category"], e["mode"]) for e in entries])
    return {"ok": True, "entries": database.get_pregen_config()}


@router.post("/api/story/{deck_id}/{category}/cancel")
def cancel_story_generation(deck_id: int, category: str, lang: str | None = None):
    """Abandon an in-flight generation (#828).

    "Continue in background" was the only way off the loading screen, so a run
    started by mistake kept spending AI money and ended in a banner nobody
    wanted. This sets a flag the generation thread checks at every progress
    step; the HTTP request already in flight can't be interrupted, but nothing
    after it runs — no repair round, no translation, no TTS, no story written.

    Returns {"cancelled": false} when nothing was running: the caller asked for
    a state that already holds, and reporting a cancel that never happened
    would be a lie.
    """
    lang = lang or database.get_deck_lang(deck_id)
    key = f"{deck_id}/{category}/{lang}"
    with _gen_lock:
        running = key in _generating
        if running:
            ai.request_cancel(key)
    if not running:
        # Also drop any sticky terminal state so the loading screen isn't
        # re-shown an old error for a run the user just walked away from.
        ai._story_progress.pop(key, None)
        logger.info("story  CANCEL no-op deck=%d cat=%s lang=%s — nothing running",
                    deck_id, category, lang)
        return {"cancelled": False}
    logger.info("story  CANCEL requested deck=%d cat=%s lang=%s", deck_id, category, lang)
    return {"cancelled": True}


@router.get("/api/story-progress/{deck_id}/{category}")
def story_progress_endpoint(deck_id: int, category: str, lang: str | None = None):
    lang = lang or database.get_deck_lang(deck_id)
    key = f"{deck_id}/{category}/{lang}"
    prog = dict(ai._story_progress.get(key, {"phase": "idle", "msg": "", "percent": 0}))
    # #642: the cumulative log lives outside _story_progress (which gets fully
    # overwritten on each update), so merge it in here for the loading screen.
    prog["log"] = ai._story_log.get(key, [])
    # #980: the material this run draws on (kahneman chapters today), for the
    # loading screen's source buttons. Outside _story_progress for the same
    # reason the log is: that dict is overwritten on every update.
    prog["sources"] = ai._story_sources.get(key, [])
    return prog
