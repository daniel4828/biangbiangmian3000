"""
AI story generation — supports Anthropic and OpenAI-compatible providers.

Supported model prefixes:
  claude-*      → Anthropic SDK (ANTHROPIC_API_KEY)
  glm-*         → Zhipu AI (ZHIPU_API_KEY)
  deepseek-*    → DeepSeek (DEEPSEEK_API_KEY)
  qwen-*        → Alibaba Qwen/DashScope (QWEN_API_KEY)
  gpt-*         → OpenAI (OPENAI_API_KEY) — used for news mode (DeepSeek censors news content)
"""

import concurrent.futures
import itertools
import json
import logging
import os
import re
import textwrap
import threading
import time

import anthropic
import openai

import codex_sub
import database
import gapped
import lang_detect
import languages
import zh_annotate

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-6-luna"

# #1582: GPT-Modelle optional über das ChatGPT/Codex-Abo statt der bezahlten API.
GPT_BACKENDS = ("api", "subscription")


def gpt_backend() -> str:
    """'api' (Standard) oder 'subscription'; alles andere/Fehler -> 'api'."""
    try:
        value = database.get_app_setting("gpt_backend", "api")
    except Exception:
        return "api"
    return "subscription" if value == "subscription" else "api"

# briefing mode (issue #444) — env var BRIEFING_MODEL, default gpt-6-luna,
# verified against the OpenAI models API with a fallback chain, cached for
# process lifetime. Older models remain in the chain for accounts that cannot
# access GPT-6 Luna yet.
BRIEFING_MODEL_FALLBACKS = ("gpt-6-luna", "gpt-5.6-luna", "gpt-5-mini")
_briefing_model_cache: str | None = None

# issue #514: if the OpenAI account runs out of quota mid-run (429
# insufficient_quota), briefing/paste/podcast calls have no OpenAI fallback
# model to try (DeepSeek can't be used — it censors news content). Rather
# than fail the whole pregen key, retry once on Claude for these purposes only.
_QUOTA_FALLBACK_MODEL = "claude-sonnet-5"
_QUOTA_FALLBACK_PURPOSES = {"briefing", "briefing_fact_check"}

# Per-session story generation progress: key → {phase, msg, percent, translate_warn?}
_story_progress: dict[str, dict] = {}


class StoryCancelled(Exception):
    """The user pressed Cancel on the generation loading screen (#828)."""


# Progress keys the user asked to abandon. Checked from _set_progress() rather
# than from a handful of explicit checkpoints in routes/story.py: every
# generation mode already reports each phase (retry attempt, translation start,
# per-sentence translation progress) through _set_progress, so hanging the
# check there interrupts all of them at every step for free — and a mode added
# later inherits it without anyone remembering to wire a checkpoint in.
_cancelled_keys: set[str] = set()


def request_cancel(key: str | None) -> None:
    if key:
        _cancelled_keys.add(key)


def clear_cancel(key: str | None) -> None:
    """Must run in the generation thread's finally: a leftover flag would kill
    the next run for the same deck the instant it starts."""
    _cancelled_keys.discard(key)


def is_cancelled(key: str | None) -> bool:
    return bool(key) and key in _cancelled_keys


def raise_if_cancelled(key: str | None) -> None:
    if is_cancelled(key):
        raise StoryCancelled("Story generation cancelled")


def _set_progress(key: str | None, **kwargs) -> None:
    if key:
        raise_if_cancelled(key)
        _story_progress[key] = kwargs


# Source items the current run draws on, per progress key (#929 knowledge,
# #980 kahneman). The loading screen turns these into "read the material while
# you wait" buttons. Kept outside _story_progress because _set_progress
# overwrites that dict wholesale on every update — a list stored there would
# survive exactly one progress tick.
_story_sources: dict[str, list[dict]] = {}


def set_story_sources(key: str | None, sources: list[dict]) -> None:
    if key:
        _story_sources[key] = list(sources)


def reset_story_sources(key: str | None) -> None:
    if key:
        _story_sources.pop(key, None)


# Cumulative log lines per progress key (issue #642). _set_progress overwrites
# the whole dict on every update, so its single `msg` can only ever show the
# current step — never what already happened or where a run got stuck. The
# loading screen renders these lines under the progress bar.
_story_log: dict[str, list[str]] = {}
_STORY_LOG_MAX = 200


def reset_story_log(key: str | None) -> None:
    if key:
        _story_log.pop(key, None)


def log_progress(key: str | None, line: str) -> None:
    """Append one Chinese log line for the loading screen, and mirror it to the
    server log so the same trace is available in journalctl after the fact."""
    logger.info("story-log  %s", line)
    if not key:
        return
    lines = _story_log.setdefault(key, [])
    lines.append(line)
    del lines[:-_STORY_LOG_MAX]


# ---------------------------------------------------------------------------
# Provider routing
# ---------------------------------------------------------------------------

_CLIENT_TIMEOUT = 120.0
_CLIENT_MAX_RETRIES = 1
_client_cache: dict = {}
_client_lock = threading.Lock()


def _cached_client(kind: str, factory, base_url, api_key):
    # id(factory) in the key: a test that patches the SDK class gets a fresh
    # instance, and a cached real client never leaks into it (or vice versa).
    key = (kind, id(factory), base_url, api_key)
    with _client_lock:
        hit = _client_cache.get(key)
        if hit is None:
            kwargs = {"api_key": api_key, "timeout": _CLIENT_TIMEOUT,
                      "max_retries": _CLIENT_MAX_RETRIES}
            if base_url:
                kwargs["base_url"] = base_url
            # keep factory referenced so its id cannot be reused by another object
            hit = (factory, factory(**kwargs))
            _client_cache[key] = hit
        return hit[1]


def _anthropic_client() -> anthropic.Anthropic:
    return _cached_client("anthropic", anthropic.Anthropic, None,
                          os.environ.get("ANTHROPIC_API_KEY"))


def _openai_client(model: str) -> openai.OpenAI:
    if model.startswith("deepseek-"):
        return _cached_client("openai", openai.OpenAI, "https://api.deepseek.com/v1",
                              os.environ["DEEPSEEK_API_KEY"])
    elif model.startswith("glm-"):
        return _cached_client("openai", openai.OpenAI, "https://open.bigmodel.cn/api/paas/v4/",
                              os.environ["ZHIPU_API_KEY"])
    elif model.startswith("qwen-"):
        return _cached_client("openai", openai.OpenAI,
                              "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                              os.environ["QWEN_API_KEY"])
    elif model.startswith("gpt-"):
        return _cached_client("openai", openai.OpenAI, None, os.environ.get("OPENAI_API_KEY"))
    raise ValueError(f"Unknown provider for model: {model}")


# GPT 模型关闭推理时用的最低档 —— 各代名字并不完全兼容：
#   gpt-5 / gpt-5-mini   支持 minimal, low, medium, high   —— 发 'none' 报 400
#   gpt-5.1 / gpt-5.6-*  支持 none, low, medium, high, xhigh —— 5.6 发 'minimal' 报 400
#   gpt-6-luna/sol 支持 none；gpt-6-astra 最低是 low。
# 实测生成故事句子时 low 要烧 403 个推理 token（比 none 贵 6.2 倍、慢一倍），
# 而输出质量看不出差别 —— 这类任务不需要思维链。
_GPT_MIN_EFFORT = {
    "gpt-5": "minimal",
    "gpt-5-mini": "minimal",
    "gpt-5.1": "none",
    "gpt-5.6-luna": "none",
    "gpt-5.6-terra": "none",
    "gpt-5.6-sol": "none",
    "gpt-6-luna": "none",
    "gpt-6-sol": "none",
    "gpt-6-astra": "low",
}
# 表里没有的 gpt 模型走这个值：任何一代都接受，绝不会 400。新模型上线时
# 宁可多花钱，也不能因为猜错档位名而让整条流程静默挂掉。
_GPT_SAFE_EFFORT = "low"

# OpenAI 的 id 可能带日期快照后缀（gpt-5.1-2026-04-14）—— 查表前先剥掉，
# 否则每出一个快照都要往表里加一行。同 database.stats._SNAPSHOT_SUFFIX_RE。
_SNAPSHOT_SUFFIX_RE = re.compile(r"(-\d{4}-\d{2}-\d{2}|-\d{8})$")


def _gpt_reasoning_effort(model: str, thinking: bool) -> str:
    """GPT 模型该发哪个 reasoning_effort。

    thinking=True 时用 "low"（够用且各代通用）；默认的 thinking=False 查
    _GPT_MIN_EFFORT，未知模型回落到 _GPT_SAFE_EFFORT。
    """
    if thinking:
        return _GPT_SAFE_EFFORT
    base = _SNAPSHOT_SUFFIX_RE.sub("", model)
    return _GPT_MIN_EFFORT.get(model) or _GPT_MIN_EFFORT.get(base) or _GPT_SAFE_EFFORT


def _extract_prompt(messages: list) -> str:
    """Join the content of ALL messages (for cost-modal display).

    System messages carry the format guides, so they must show too (issue #579)
    — non-user roles are prefixed with a [role] marker so the reader can tell
    them apart. Truncation to a display-safe length happens in
    database.log_api_call, not here — never trust the caller to have already
    truncated.
    """
    parts = []
    for m in messages:
        content = m.get("content", "")
        role = m.get("role", "user")
        parts.append(content if role == "user" else f"[{role}]\n{content}")
    return "\n\n".join(parts)


def _call_codex(model: str, messages: list, max_tokens: int, purpose: str,
                thinking: bool = False) -> "str | None":
    """GPT über das Codex-Abo (#1582). None = nicht zuständig oder fehlgeschlagen
    -> der Aufrufer nimmt den normalen API-Weg."""
    if not (model.startswith("gpt-") and gpt_backend() == "subscription"):
        return None
    t0 = time.time()
    try:
        text, usage = codex_sub.complete(model, messages, thinking, timeout=150)
    except (codex_sub.CodexError, ValueError) as e:
        logger.warning("[codex:%s] subscription call failed (%s) — falling back to API (purpose=%s)",
                       model, e, purpose)
        return None
    _log_codex_call(model, messages, purpose, usage, text, t0)
    return text


def _log_codex_call(model: str, messages: list, purpose: str, usage: dict,
                    text: str, t0: float) -> None:
    logger.info("[codex:%s] subscription call done in %.1fs — in=%d out=%d purpose=%s",
                model, time.time() - t0, usage.get("input_tokens", 0),
                usage.get("output_tokens", 0), purpose)
    database.log_api_call(
        model=f"codex:{model}",
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        purpose=purpose,
        cached_input_tokens=usage.get("cached_input_tokens", 0),
        prompt=_extract_prompt(messages),
        response=text,
    )


def _call_api(model: str, messages: list, max_tokens: int, purpose: str,
              thinking: bool = False) -> str:
    """Call the appropriate provider, log usage, and return the raw text response.

    thinking: enable the provider's thinking/reasoning mode (default False — disabled).
              deepseek-v4-flash defaults to thinking=on server-side, so we must
              explicitly disable it for tasks that don't need chain-of-thought.
              GLM-4.5+ 同理。GPT 模型自 #724 起也尊重这个参数：False 时发该
              模型支持的最低 reasoning_effort（见 _gpt_reasoning_effort）。
    """
    t0 = time.time()
    prompt_text = _extract_prompt(messages)
    codex_text = _call_codex(model, messages, max_tokens, purpose, thinking)
    if codex_text is not None:
        return codex_text
    if model.startswith("claude-"):
        client = _anthropic_client()
        msg = client.messages.create(model=model, max_tokens=max_tokens, messages=messages)
        elapsed = time.time() - t0
        cached_tokens = getattr(msg.usage, "cache_read_input_tokens", 0) or 0
        logger.info("[%s] API call done in %.1fs — in=%d out=%d cached=%d purpose=%s",
                    model, elapsed, msg.usage.input_tokens, msg.usage.output_tokens, cached_tokens, purpose)
        if getattr(msg, "stop_reason", None) == "max_tokens":
            # #743: caller-side JSON salvage relies on knowing when a reply was
            # cut off — this is the signal, not an exception.
            logger.warning("[%s] response truncated (stop_reason=max_tokens, max_tokens=%d, "
                           "output_tokens=%d, purpose=%s)", model, max_tokens,
                           msg.usage.output_tokens, purpose)
        text = msg.content[0].text.strip()
        database.log_api_call(
            # Log the requested model id, not msg.model (the API returns a dated
            # snapshot name like "claude-sonnet-4-6-20260115" that the pricing
            # table can't match exactly — see database.stats._lookup_pricing).
            model=model,
            input_tokens=msg.usage.input_tokens,
            output_tokens=msg.usage.output_tokens,
            purpose=purpose,
            cached_input_tokens=cached_tokens,
            prompt=prompt_text,
            response=text,
        )
        return text
    else:
        client = _openai_client(model)
        extra: dict = {}
        if model.startswith("deepseek-"):
            extra["extra_body"] = {"thinking": {"type": "enabled" if thinking else "disabled"}}
            logger.debug("[%s] thinking=%s", model, thinking)
        elif model.startswith(("glm-4.5", "glm-4.6", "glm-4.7", "glm-5")):
            # GLM-4.5 起支持 thinking 模式且默认开启 —— 生成句子不需要思维链，
            # 显式关闭以省时省钱（旧 glm-4-flash/air 不认识该参数，故不加）。
            extra["extra_body"] = {"thinking": {"type": "enabled" if thinking else "disabled"}}
            logger.debug("[%s] thinking=%s", model, thinking)
        try:
            if model.startswith("gpt-"):
                # GPT reasoning models (Chat Completions): max_completion_tokens replaces max_tokens
                # and is shared with internal reasoning tokens; custom temperature is not
                # supported. reasoning_effort 由 _gpt_reasoning_effort 按模型决定 ——
                # 与 DeepSeek/GLM 分支一样尊重 thinking 参数（#724）。
                effort = _gpt_reasoning_effort(model, thinking)
                logger.debug("[%s] reasoning_effort=%s (thinking=%s)", model, effort, thinking)
                resp = client.chat.completions.create(
                    model=model, max_completion_tokens=max_tokens, messages=messages,
                    reasoning_effort=effort,
                )
            else:
                resp = client.chat.completions.create(
                    model=model, max_tokens=max_tokens, messages=messages, **extra
                )
        except Exception as e:
            if (purpose in _QUOTA_FALLBACK_PURPOSES and "insufficient_quota" in str(e)
                    and model != _QUOTA_FALLBACK_MODEL):
                logger.warning("[%s] insufficient_quota on purpose=%s — falling back to %s",
                               model, purpose, _QUOTA_FALLBACK_MODEL)
                return _call_api(_QUOTA_FALLBACK_MODEL, messages, max_tokens, purpose, thinking)
            raise
        elapsed = time.time() - t0
        choice = resp.choices[0]
        content = choice.message.content
        reasoning = getattr(choice.message, "reasoning_content", None)
        reasoning_chars = len(reasoning) if reasoning else 0

        # Cache-hit tokens: DeepSeek reports prompt_cache_hit_tokens directly;
        # OpenAI reports prompt_tokens_details.cached_tokens. Use whichever is
        # present (nonzero) for this provider — the other is always 0/absent.
        deepseek_cached = getattr(resp.usage, "prompt_cache_hit_tokens", 0) or 0
        openai_cached = getattr(
            getattr(resp.usage, "prompt_tokens_details", None), "cached_tokens", 0
        ) or 0
        cached_tokens = deepseek_cached or openai_cached

        logger.info("[%s] API call done in %.1fs — in=%d out=%d cached=%d reasoning_chars=%d purpose=%s",
                    model, elapsed,
                    resp.usage.prompt_tokens, resp.usage.completion_tokens,
                    cached_tokens, reasoning_chars, purpose)
        database.log_api_call(
            # Log the requested model id, not resp.model (the API returns a
            # dated snapshot name that the pricing table can't match exactly —
            # see database.stats._lookup_pricing).
            model=model,
            input_tokens=resp.usage.prompt_tokens,
            output_tokens=resp.usage.completion_tokens,
            purpose=purpose,
            cached_input_tokens=cached_tokens,
            prompt=prompt_text,
            response=content,
        )

        if choice.finish_reason == "length":
            if reasoning_chars > 0 and not content:
                logger.warning(
                    "[%s] thinking mode exhausted max_tokens=%d (%d reasoning chars) "
                    "— no content produced. Pass thinking=False or increase max_tokens.",
                    model, max_tokens, reasoning_chars,
                )
            else:
                # #743: this is the signal callers (e.g. generate_podcast_sentences'
                # JSON salvage) rely on to know a reply was cut off mid-content.
                logger.warning("[%s] response truncated (finish_reason=length, max_tokens=%d, "
                               "completion_tokens=%d, content_chars=%d, purpose=%s)",
                               model, max_tokens, resp.usage.completion_tokens,
                               len(content or ""), purpose)

        if not content and not reasoning:
            logger.warning("[%s] empty response — no content and no reasoning (purpose=%s)",
                           model, purpose)

        return (content or "").strip()


def _stream_api(model: str, messages: list, max_tokens: int, purpose: str,
                thinking: bool = False):
    """Streaming sibling of _call_api (#1381): yields text deltas as they arrive.

    Usage/cost is logged exactly like _call_api once the stream is exhausted.
    If the consumer stops early (or the provider raises) nothing is logged —
    only complete answers are accounted. Caller concatenates the deltas.
    """
    if model.startswith("gpt-") and gpt_backend() == "subscription":
        t_codex = time.time()
        usage: dict = {}
        codex_parts: list[str] = []
        try:
            for delta in codex_sub.stream(model, messages, thinking, usage_out=usage):
                codex_parts.append(delta)
                yield delta
        except (codex_sub.CodexError, ValueError) as e:
            if codex_parts:
                raise  # Antwort schon halb ausgeliefert: nicht mit der API zusammenflicken
            logger.warning("[codex:%s] subscription stream failed (%s) — falling back to API (purpose=%s)",
                           model, e, purpose)
        else:
            _log_codex_call(model, messages, purpose, usage, "".join(codex_parts), t_codex)
            return
    t0 = time.time()
    prompt_text = _extract_prompt(messages)
    parts: list[str] = []
    first_token_logged = False

    def _note_first():
        nonlocal first_token_logged
        if not first_token_logged:
            first_token_logged = True
            logger.info("[%s] first token after %.1fs (purpose=%s)",
                        model, time.time() - t0, purpose)

    input_tokens = output_tokens = cached_tokens = 0

    if model.startswith("claude-"):
        client = _anthropic_client()
        with client.messages.stream(model=model, max_tokens=max_tokens,
                                    messages=messages) as stream:
            for delta in stream.text_stream:
                if delta:
                    _note_first()
                    parts.append(delta)
                    yield delta
            final = stream.get_final_message()
        usage = final.usage
        input_tokens = usage.input_tokens
        output_tokens = usage.output_tokens
        cached_tokens = getattr(usage, "cache_read_input_tokens", 0) or 0
        if getattr(final, "stop_reason", None) == "max_tokens":
            logger.warning("[%s] response truncated (stop_reason=max_tokens, max_tokens=%d, "
                           "output_tokens=%d, purpose=%s)", model, max_tokens,
                           output_tokens, purpose)
    else:
        client = _openai_client(model)
        kwargs: dict = {}
        if model.startswith("gpt-"):
            kwargs["max_completion_tokens"] = max_tokens
            kwargs["reasoning_effort"] = _gpt_reasoning_effort(model, thinking)
        else:
            kwargs["max_tokens"] = max_tokens
            if model.startswith(("deepseek-", "glm-4.5", "glm-4.6", "glm-4.7", "glm-5")):
                kwargs["extra_body"] = {"thinking": {"type": "enabled" if thinking else "disabled"}}
        stream = client.chat.completions.create(
            model=model, messages=messages, stream=True,
            stream_options={"include_usage": True}, **kwargs,
        )
        finish_reason = None
        usage = None
        for chunk in stream:
            if getattr(chunk, "usage", None):
                usage = chunk.usage
            if chunk.choices:
                choice = chunk.choices[0]
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason
                content = getattr(choice.delta, "content", None)
                if content:
                    _note_first()
                    parts.append(content)
                    yield content
        if usage is not None:
            input_tokens = usage.prompt_tokens or 0
            output_tokens = usage.completion_tokens or 0
            deepseek_cached = getattr(usage, "prompt_cache_hit_tokens", 0) or 0
            openai_cached = getattr(
                getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
            ) or 0
            cached_tokens = deepseek_cached or openai_cached
        else:
            logger.warning("[%s] stream ended without usage info (purpose=%s)", model, purpose)
        if finish_reason == "length":
            logger.warning("[%s] response truncated (finish_reason=length, max_tokens=%d, "
                           "completion_tokens=%d, content_chars=%d, purpose=%s)",
                           model, max_tokens, output_tokens, sum(len(p) for p in parts), purpose)

    text = "".join(parts).strip()
    logger.info("[%s] API call done in %.1fs — in=%d out=%d cached=%d purpose=%s (stream)",
                model, time.time() - t0, input_tokens, output_tokens, cached_tokens, purpose)
    database.log_api_call(
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        purpose=purpose,
        cached_input_tokens=cached_tokens,
        prompt=prompt_text,
        response=text,
    )


def resolve_briefing_model() -> str:
    """Resolve the OpenAI model id used for briefing mode (issue #444).

    Reads BRIEFING_MODEL (default "gpt-6-luna"), verifies on first use that
    the id actually exists via the OpenAI models API, and falls back through
    GPT-6 Luna → GPT-5.6 Luna → gpt-5-mini if not (or if the id is some other unlisted
    string). The resolved id is cached for the process lifetime — the models
    API is only ever hit once per process. OpenAI only (briefing is OpenAI-only,
    same reasoning as news/paste: DeepSeek censors news content).
    """
    global _briefing_model_cache
    if _briefing_model_cache is not None:
        return _briefing_model_cache

    requested = os.environ.get("BRIEFING_MODEL") or BRIEFING_MODEL_FALLBACKS[0]
    candidates = [requested] + [m for m in BRIEFING_MODEL_FALLBACKS if m != requested]

    try:
        client = openai.OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
        available = {m.id for m in client.models.list().data}
        for candidate in candidates:
            if candidate in available:
                _briefing_model_cache = candidate
                logger.info("briefing model resolved: %s (requested=%s, available=%d models)",
                           candidate, requested, len(available))
                return candidate
        logger.warning("briefing model: none of %s found via OpenAI models API — using last "
                       "resort %s", candidates, BRIEFING_MODEL_FALLBACKS[-1])
        _briefing_model_cache = BRIEFING_MODEL_FALLBACKS[-1]
        return _briefing_model_cache
    except Exception as e:
        logger.warning("briefing model: could not verify via OpenAI models API (%s) — "
                       "falling back to %s", e, BRIEFING_MODEL_FALLBACKS[-1])
        _briefing_model_cache = BRIEFING_MODEL_FALLBACKS[-1]
        return _briefing_model_cache


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Shared 1-6 difficulty value → CEFR label, for non-zh story prompts (issue
# #596). Mirrors importer._CEFR_TO_INT (A1=1 … C2=6).
_CEFR_LEVELS = {1: "A1", 2: "A2", 3: "B1", 4: "B2", 5: "C1", 6: "C2"}

# Pseudo language of the cross-language "🌐 Languages" session (#1378); same
# literal as routes.utils.MULTI_LANG.
MULTI_LANG = "multi"


def _multi_lang_label(lang: str) -> str:
    """Short language name used in the multi-language prompt ("Chinese", "Spanish")."""
    if lang == "zh":
        return "Chinese"
    return languages.get_lang_config(lang)["name_en"]


def _guess_unmatched_lang(is_cjk: bool, parsed: list[dict], cards: list[dict], card_lang) -> str:
    """Language of a multi-story sentence that matched no card: CJK text is
    Chinese; otherwise the language of the nearest earlier matched non-Chinese
    sentence, else of the first non-Chinese card, else Chinese."""
    if is_cjk:
        return "zh"
    for e in reversed(parsed):
        if e.get("word_ids") and e.get("lang") not in (None, "zh"):
            return e["lang"]
    for c in cards:
        l = card_lang(c)
        if l != "zh":
            return l
    return "zh"


def _multi_script_ok(sentence: str, word: str, card_lang: str) -> bool:
    """Strenge Schriftprüfung im 🌐-Modus (#1727): Mischsätze wie
    `Luis cuida su 免疫系统。` dürfen keine Karte der falschen Sprache treffen.
    zh-Karte: der Satz ohne das Zielwort muss selbst noch überwiegend CJK sein.
    Andere Sprachen: der Satz darf gar kein CJK-Zeichen enthalten."""
    if card_lang == "zh":
        remainder = sentence.replace(word, "") if word else sentence
        if not remainder.strip():
            return True
        return zh_annotate.cjk_ratio(remainder) >= 0.2
    return zh_annotate.cjk_ratio(sentence) == 0


# Prompt rule for verb-initial multi-word expressions (#1508).
_EXPR_RULE = (
    "\n- For multi-word expressions that start with a verb (e.g. \"tener prisa\", "
    "\"irle bien a alguien\"): conjugate the verb as the sentence needs, put attached "
    "pronouns (le, se …) in their natural position, and replace placeholders like "
    "alguien/algo with a concrete person or thing — keep the other words of the "
    "expression unchanged"
)

# Prompt rule for structures with gaps (#1674).
_GAP_RULE = (
    "\n- For target items containing \"...\" (e.g. \"tanto ... como\", \"ni ... ni\"): "
    "it is a structure with gaps — write all its parts in this order and fill each gap "
    "with other words (\"tanto ella como yo\"); do not write the dots"
)


def _multi_story_prompt(cards: list[dict], word_list: str, *, mode: str, topic: str | None,
                        max_hsk: int, grammar_first: str, has_slots: bool,
                        tense_cues: bool = False,
                        card_langs: list[str], has_expr: bool = False,
                        has_gap: bool = False) -> str:
    """Prompt for ONE coherent story whose sentences are each written in the
    language of their target word (#1378). Not user-customizable."""
    langs = list(dict.fromkeys(card_langs))
    lang_names = ", ".join(_multi_lang_label(l) for l in langs)
    cefr_cap = _CEFR_LEVELS.get(max_hsk, "B1")

    if mode == "qa":
        task_line = (f"Answer the following question, one sentence at a time, to help a learner review "
                     f"vocabulary in several languages ({lang_names}).\n"
                     f"Question: {topic or 'Describe something interesting.'}")
        style_rule = ("- The sentences together should form a coherent, informative answer to the question above\n"
                      "- Do NOT use fictional characters or narrative story structure")
    elif mode == "expository":
        task_line = (f"Write a short informative text about the following topic, to help a learner review "
                     f"vocabulary in several languages ({lang_names}).\n"
                     f"Topic: {topic or 'an interesting subject'}")
        style_rule = ("- The sentences together should form a coherent, factual explanation of the topic above\n"
                      "- Do NOT use fictional characters or narrative story structure")
    else:
        task_line = (f"Write ONE short, coherent story to help a learner review vocabulary in several "
                     f"languages ({lang_names}).")
        topic_clause = f"- The story should be set around this topic or theme: {topic}\n" if topic else ""
        style_rule = (f"{topic_clause}- The sentences must form a coherent narrative with the same recurring characters "
                      f"across all languages — it is ONE story, not one story per language")

    lang_rules = []
    for l in langs:
        cfg = languages.get_lang_config(l)
        name = _multi_lang_label(l)
        if l == "zh":
            lang_rules.append(
                f"- {name}: target word verbatim; use only HSK 1-{max_hsk} vocabulary for non-target words; "
                f"max {cfg['sentence_limit']} per sentence; proper Chinese punctuation")
        else:
            lang_rules.append(
                f"- {name}: target word in exactly the given form (you may adapt or drop its leading "
                f"article; adjectives MUST agree in gender and number with their noun, e.g. 'Ana estaba cansada'); use only simple CEFR A1-{cefr_cap} vocabulary for non-target words; "
                f"max {cfg['sentence_limit']} per sentence; natural {name} punctuation")
    lang_rules_block = "\n".join(lang_rules)

    slot_rule = (
        "\n- For items marked with →: the sentence MUST contain exactly the quoted "
        "conjugated form (not the infinitive); you may add a subject pronoun or "
        "other words around it"
        + (_TENSE_CONTEXT_RULE if tense_cues else "")
    ) if has_slots else ""
    if has_expr:
        slot_rule += _EXPR_RULE
    if has_gap:
        slot_rule += _GAP_RULE

    return f"""{task_line}

{grammar_first}Target words (each is tagged with the language its sentence must be written in; each must appear verbatim in at least one sentence):
{word_list}

Rules:
- Each target word MUST appear verbatim in at least one sentence
- Write the sentences in the same order as the target word list above
- Write EACH sentence entirely in the language of its target word (the language in brackets) — never mix languages inside one sentence
- For items marked [SENTENCE]: use that exact text as the sentence, unchanged
- Each sentence must contain exactly ONE target word from the list — do not use other target words from the list in that sentence
- Keep each sentence short and simple
{style_rule}
Per-language rules:
{lang_rules_block}{slot_rule}
- NEVER highlight, quote, or mark target words in any way — no "quotes", no 「brackets」, no （parentheses）, no bold, no underline; write them as plain text embedded naturally in the sentence
- NEVER use markdown formatting (**bold**, _italic_, etc.) anywhere in the output — write plain text only
- Do NOT output the language tags in brackets — only the sentences

Return ONLY a numbered list of sentences, no explanation:
1. ...
2. ..."""

# ── 自定义提示词模板（issue #581）──────────────────────────────────────────────
# 每个可自定义模式一份内置模板；database.get_prompt_template(mode) 有自定义行时
# 覆盖内置。渲染用 _render_prompt 做逐记号字符串替换（不是 str.format——模板里
# 的 JSON 示例花括号无需转义）。默认模板的渲染结果与旧的内联 f-string 逐字一致，
# 提示词质量不受重构影响。目前仅覆盖 zh；fr 走原内置路径。
DEFAULT_PROMPT_TEMPLATES: dict[str, str] = {
    "story": """Write a short Mandarin Chinese story to help an HSK 4-5 learner review vocabulary.

{grammar_block}Target words (each must appear verbatim in at least one sentence):
{words}

Rules:
- Each target word MUST appear verbatim in at least one sentence
- Write the sentences in the same order as the target word list above
- For items marked [SENTENCE]: use that exact text as the sentence, unchanged
- Use proper Chinese punctuation — include commas（，）where natural pauses occur
- Use only HSK 1-{max_hsk} vocabulary for non-target words; each sentence must contain exactly ONE target word from the list — do not use other target words from the list in that sentence
- Keep each sentence short and simple
{topic_block}- The sentences must form a coherent narrative with the same recurring characters
- NEVER highlight, quote, or mark target words in any way — no "quotes", no 「brackets」, no （parentheses）, no bold, no underline; write them as plain text embedded naturally in the sentence
- NEVER use markdown formatting (**bold**, _italic_, etc.) anywhere in the output — write plain text only

Return ONLY a numbered list of Chinese sentences, no explanation:
1. ...
2. ...""",
    "qa": """Answer the following question in Mandarin Chinese, one sentence at a time, to help an HSK 4-5 learner review vocabulary.
Question: {topic}

{grammar_block}Target words (each must appear verbatim in at least one sentence):
{words}

Rules:
- Each target word MUST appear verbatim in at least one sentence
- Write the sentences in the same order as the target word list above
- For items marked [SENTENCE]: use that exact text as the sentence, unchanged
- Use proper Chinese punctuation — include commas（，）where natural pauses occur
- Use only HSK 1-{max_hsk} vocabulary for non-target words; each sentence must contain exactly ONE target word from the list — do not use other target words from the list in that sentence
- Keep each sentence short and simple
- The sentences together should form a coherent, informative answer to the question above
- Do NOT use fictional characters or narrative story structure
- NEVER highlight, quote, or mark target words in any way — no "quotes", no 「brackets」, no （parentheses）, no bold, no underline; write them as plain text embedded naturally in the sentence
- NEVER use markdown formatting (**bold**, _italic_, etc.) anywhere in the output — write plain text only

Return ONLY a numbered list of Chinese sentences, no explanation:
1. ...
2. ...""",
    "expository": """Write a short informative text in Mandarin Chinese about the following topic, to help an HSK 4-5 learner review vocabulary.
Topic: {topic}

{grammar_block}Target words (each must appear verbatim in at least one sentence):
{words}

Rules:
- Each target word MUST appear verbatim in at least one sentence
- Write the sentences in the same order as the target word list above
- For items marked [SENTENCE]: use that exact text as the sentence, unchanged
- Use proper Chinese punctuation — include commas（，）where natural pauses occur
- Use only HSK 1-{max_hsk} vocabulary for non-target words; each sentence must contain exactly ONE target word from the list — do not use other target words from the list in that sentence
- Keep each sentence short and simple
- The sentences together should form a coherent, factual explanation of the topic above
- Do NOT use fictional characters or narrative story structure
- NEVER highlight, quote, or mark target words in any way — no "quotes", no 「brackets」, no （parentheses）, no bold, no underline; write them as plain text embedded naturally in the sentence
- NEVER use markdown formatting (**bold**, _italic_, etc.) anywhere in the output — write plain text only

Return ONLY a numbered list of Chinese sentences, no explanation:
1. ...
2. ...""",
    # Renamed from "podcast" to "knowledge" (issue #654) — episodes now cover
    # podcast/video/article sources, not just podcasts. Old mode='podcast'
    # stories still call generate_podcast_sentences below, which now looks up
    # this same "knowledge" template — see database/core.py's one-time
    # prompt_presets rename so Daniel's saved custom template keeps applying.
    # {summary} 现在多数情况下是中文转录全文而非德语摘要（issue #661），
    # 措辞已改成不预设语言，占位符名字本身保留不变（见 generate_podcast_sentences
    # 注释——改名会让已保存的自定义模板失效）。
    # #737：#634 的"每句至少含一个专有名词"太松——三档原则让模型大量降到 B/C 档，
    # 于是句子既不带年份/数字这类硬事实，又反复围着素材开头的同一件事打转。
    #
    # #741：下面这份就是线上实际发出去的提示词。它由 Daniel 自己在界面里调出来的
    # "facts" 版本（事实清单 → 配词、关键词例外、输出前自检、facts_omitted）与 #737
    # 的硬事实/覆盖面规则合并而成，合并后 prompt_presets 里 knowledge 的自定义版本
    # 全部设为 is_active=0——**提示词只保留这一份，改它就走 PR**。
    # 两份并存时 _story_prompt_template() 数据库优先，改了代码线上却零效果（#737 的
    # 教训），而且实际内容不在版本库里、没有 diff 也没有历史。
    # 若哪天又在界面里存了自定义版本，它会重新盖过这里——排查提示词问题先查那张表。
    #
    # #1012：第 17 条要求专有名词写成中文译名（原来第 16 条的"原样保留"让
    # Musk/Britain 这类拉丁拼写直接进了中文句子）。这不只是好看：听力提示的
    # 遮挡（#1006）和生词判定（zh_annotate）都是按词判断的，拉丁拼写在两边
    # 都落不到判定里，于是永远显示、也永远进不了生词表。译成中文之后它就是
    # 一个普通词——没学过就当生词显示，已收藏/已标已知就跟着一起被遮住。
    "knowledge": """任务：下面是一期播客/视频/文章素材的内容。它可能是原始转录全文，也可能是一份内容摘要，
语言可能是中文，也可能是德语。请用简体中文写出一组句子，每句复习一个目标词，
同时复述素材中的一个具体事实。使用者是 HSK 4-5 的学习者。

单集标题：{title}
素材内容：
{summary}
目标词汇：
{words}

一、句子的双重任务
1. 每句必须恰好包含一个目标词，原样出现，不拆开、不改写、不换近义词。
2. 每句必须复述素材中的一个具体事实：谁、是什么、多少、何时、为什么、结果如何。
3. 一个事实只用一次，不要在多句中重复同一个信息；换个说法重复也算同一个事实。
4. 句子总数等于目标词数量。

二、先挑事实，再配词
5. 动笔前先在内部列出素材里的事实清单，条数不少于目标词数量。
6. 【覆盖面】这些事实必须分散在素材的开头、中间和结尾，素材里出现的每一个话题
   都至少覆盖一条。严禁只用开头的内容，也严禁所有句子都挤在同一个话题上。
7. 【硬事实优先】挑事实时优先挑带硬数据的：年份、日期、数量、金额、百分比、
   名次、时长、年龄；其次是带人名、公司名、机构名、地名的。两类都有的最优先。
8. 再为每条事实挑一个最容易自然搭配的目标词。为了容纳目标词，允许换个角度重述
   这条事实（从人物、时间、原因、影响等角度说），但事实本身、数字和名字不能变。
9. 句子按事实在素材里出现的先后顺序输出，让整组句子读起来像一份内容提纲；
   同一话题的句子排在一起，不要来回跳。
10. 如果严格按顺序会逼出生硬的搭配，允许调整事实顺序——
    宁可顺序乱一点，也不要把不搭的词硬塞进某个事实。
11. 句子之间不需要连接词，不需要情节，各自独立成立即可。
12. 严禁空洞句子，例如「内容很有趣」「他说了很多」「这个话题很重要」。
13. 只能使用素材中明确写出的信息，禁止编造、补充背景知识或加入个人评论。

三、难度控制
14. 每句 10 到 30 个汉字，标点不计入。
15. 除目标词和第 16 条的关键词外，只使用 HSK 1-{max_hsk} 的词汇。
16. 【关键词例外】素材中的人名、地名、机构名、数字、年份、金额和核心术语，
    即使超出 HSK 等级也必须保留，这些正是最值得记住的内容。
    绝不许简化成「一个人」「一个地方」「很多」「好几年」这类模糊说法。
    关键词数量不设上限——只要句子读得通，一句里出现三四个数字或名字也很好。
17. 【专有名词写成中文】人名、地名、机构名、公司名一律用通行的简体中文译名
    （Musk→马斯克，Britain→英国，Deutsche Bahn→德国铁路），
    绝不许把外语拼写原样搬进中文句子。
    只有确实没有通行中文译名时才允许保留外语原文。
18. 如果某个事实除了关键词以外还需要难词才能说清楚，
    就换一种更简单的说法，实在不行才放弃这个事实。
19. 只用简体字和中文标点。禁止繁体字、markdown、拼音和括号注释。
20. 不要给目标词加引号、括号或任何标记，直接写进句子里。

四、reasoning_zh 的写法（#931：分两段）
21. 每句都要写 reasoning_zh，分两段：
    先写「事实：」加上该句复述的那条事实，照抄其中的名字和数字
    （用素材原文的语言写这部分）；
    再写「为什么：」加一句中文，说明为什么选这条事实——
    它在整篇素材里的分量、回答了什么问题、和前后内容的关系。
    面向 HSK 4-5 学习者，中文部分用词不要太难。
22. 把事实写出来正是为了自查：任何两句的「事实：」都不许相同。

五、输出前自检（内部进行，不要输出）
- 句子数是否等于目标词数？
- 每个目标词是否恰好出现一次？
- 是否有句子不含具体事实？
- 是否有两句复述了同一个事实？
- 这些事实是否分散在素材的各个部分、覆盖了各个话题，而不是全挤在开头？
- 是否有句子把素材给出的数字或名字丢掉、写成了模糊说法？
- 除关键词外，是否有超出 HSK {max_hsk} 的词？

{extra_hint}

仅返回如下 JSON 数组，不加任何其他文字（reasoning_zh 在前，sentence_zh 在后）：
[
  {"reasoning_zh": "事实：… 为什么：…", "sentence_zh": "含目标词的句子", "target_word": "词汇"}
]

如果确实有事实因为第 17 条被放弃，最多列 2 条，写在数组最后一个元素里，
加一个 "facts_omitted" 字段（事实原文 + 放弃原因），不要因此改变数组长度：
[
  ...,
  {"reasoning_zh": "...", "sentence_zh": "...", "target_word": "...",
   "facts_omitted": [{"fact_de": "...", "reason": "..."}]}
]""",
}

# 编辑器界面展示给用户的可用记号（routes/story.py 的 GET 接口返回）。
PROMPT_TEMPLATE_VARIABLES: dict[str, list[str]] = {
    "story": ["words", "max_hsk", "grammar_block", "topic_block"],
    "qa": ["words", "max_hsk", "grammar_block", "topic"],
    "expository": ["words", "max_hsk", "grammar_block", "topic"],
    "knowledge": ["words", "summary", "title", "max_hsk", "extra_hint"],
}


def _render_prompt(template: str, variables: dict[str, str]) -> str:
    for k, v in variables.items():
        template = template.replace("{" + k + "}", v)
    return template


def _story_prompt_template(mode: str) -> str:
    """自定义模板（DB）优先，否则内置默认。查询失败一律回退默认——
    提示词渲染绝不能因为模板表出问题而阻断生成。"""
    try:
        return database.get_prompt_template(mode) or DEFAULT_PROMPT_TEMPLATES[mode]
    except Exception as e:
        logger.warning("prompt template lookup failed for %s: %s", mode, e)
        return DEFAULT_PROMPT_TEMPLATES[mode]


def generate_story(cards: list[dict], topic: str | None = None, max_hsk: int = 2,
                   model: str = DEFAULT_MODEL,
                   progress_key: str | None = None,
                   grammar_focus: str | None = None,
                   grammar_pct: int = 75,
                   mode: str = "story",
                   lang: str = "zh",
                   *, _allow_topup: bool = True) -> tuple[list[dict], str]:
    """
    Generate sentences (in `lang`) covering all target vocab words.

    cards:         list of dicts with keys word_id, word_zh, pinyin, definition, pos
    topic:         optional theme/question/topic to guide the content
    max_hsk:       maximum HSK level for non-target background vocabulary (1-6, zh only)
    model:         model ID to use for generation
    grammar_focus: optional grammar pattern to encourage (e.g. "把字句", zh only)
    grammar_pct:   approximate percentage of sentences that should use the grammar (0-100)
    mode:          "story" | "qa" | "expository"
    lang:          "zh" | "fr" — determines prompt language, level system, and matching rules
    Returns: (sentences, prompt_text)
      sentences: list of {word_ids: [int, ...], sentence_zh, sentence_en, sentence_de, sentence_fr}.
                 Multiple cards may share one sentence. Each card's word_id appears in exactly one sentence.
      prompt_text: the full prompt string sent to the AI.
    Returns ([], "") immediately if cards is empty (no API call made).
    """
    if not cards:
        return [], ""

    word_id_set = {c["word_id"] for c in cards}

    # Multi-language session (#1378): one story, each sentence written in the
    # language of its target word. Everywhere below a card's language is
    # `_card_lang(card)`, which is just `lang` for the single-language modes.
    multi = lang == MULTI_LANG

    def _card_lang(card: dict) -> str:
        return (card.get("word_lang") or "zh") if multi else lang

    def _is_sentence(word_zh: str, l: str | None = None) -> bool:
        l = l or lang
        if l != "zh" and word_zh.endswith('.'):
            return True
        return word_zh.endswith(('。', '！', '？', '!', '?'))

    # French articles to strip from the target word before matching it inside a
    # generated sentence — the AI may adapt/drop the article to fit the sentence.
    _FR_ARTICLE_PREFIXES = ("le ", "la ", "les ", "un ", "une ", "des ", "du ", "de la ", "de l'", "l'")

    def _word_in_sentence(word_zh: str, sentence_zh: str, l: str | None = None) -> bool:
        l = l or lang
        if l != "zh":
            if gapped.is_gapped(word_zh):
                return gapped.matches(sentence_zh, word_zh, l)
            w = word_zh.casefold()
            s = sentence_zh.casefold()
            for prefix in _FR_ARTICLE_PREFIXES:
                if w.startswith(prefix):
                    w = w[len(prefix):]
                    break
            # Word-boundary match so short words don't match inside longer ones
            # (e.g. "art" inside "partir"); tolerate a plural suffix.
            return re.search(rf"(?<!\w){re.escape(w)}(?:s|es)?(?!\w)", s) is not None
        if '...' in word_zh or '…' in word_zh:
            chars = [c for c in word_zh if c not in '.…']
            return all(c in sentence_zh for c in chars)
        return word_zh in sentence_zh

    # Verb slot rotation (#1295, non-zh with verb_slots config only): verb cards get
    # a (tense, person) slot and the sentence must use exactly that conjugated form.
    # {} for languages without a grammar (zh), so their prompts stay byte-identical.
    slots: dict[int, dict] = {}
    if lang != "zh":
        import verb_slots
        if multi:
            # Per non-Chinese language present, rotate that language's slots
            # over its own cards (Spanish drills count toward the es history).
            for l in dict.fromkeys(_card_lang(c) for c in cards):
                if l != "zh" and verb_slots.config(l):
                    slots.update(verb_slots.assign_slots(
                        [c for c in cards if _card_lang(c) == l], l))
        else:
            slots = verb_slots.assign_slots(cards, lang) if verb_slots.config(lang) else {}

    cue_langs = {l for l in {_card_lang(c) for c in cards if c["word_id"] in slots}
                 if _tense_cues_active(l)}
    tense_cues = bool(cue_langs)

    def _slot_form_in_sentence(form: str, sentence: str) -> bool:
        # The AI may write a typographic apostrophe (m’appelle)
        form, sentence = form.replace("’", "'"), sentence.replace("’", "'")
        return re.search(rf"(?<!\w){re.escape(form)}(?!\w)", sentence, re.IGNORECASE) is not None

    # Surface forms per non-zh card, computed once (no DB query per sentence).
    # Covers conjugated multi-word expressions like "tener prisa" (#1508).
    card_forms: dict[int, list[str]] = {}
    for c in cards:
        c_l = _card_lang(c)
        if c_l != "zh":
            card_forms[c["word_id"]] = database.surface_forms(c["word_id"], c["word_zh"], c_l)

    import expressions
    has_expr = any(expressions.expression_forms(c["word_zh"], _card_lang(c))
                   for c in cards if _card_lang(c) != "zh")
    has_gap = any(gapped.is_gapped(c["word_zh"])
                  for c in cards if _card_lang(c) != "zh")

    word_list_lines = []
    for i, c in enumerate(cards):
        slot = slots.get(c["word_id"])
        # "[Chinese] " / "[Spanish] " language tag in front of each item (multi only)
        tag = f"[{_multi_lang_label(_card_lang(c))}] " if multi else ""
        if slot:
            c_lang = _card_lang(c)
            ctx = verb_slots.tense_context(slot["slot"], c_lang) if c_lang in cue_langs else ""
            word_list_lines.append(
                f"{i + 1}. {tag}{c['word_zh']} → write exactly \"{slot['form']}\" "
                f"({verb_slots.describe(slot['slot'], c_lang)})"
                + (f" — context: {ctx}" if ctx else ""))
        elif _is_sentence(c['word_zh'], _card_lang(c)):
            word_list_lines.append(f"{i + 1}. {tag}[SENTENCE] {c['word_zh']}")
        else:
            word_list_lines.append(f"{i + 1}. {tag}{c['word_zh']}")
    word_list = "\n".join(word_list_lines)

    if grammar_focus:
        n_sentences = max(1, round(len(cards) * grammar_pct / 100))
        grammar_first = (
            f"GRAMMAR FOCUS: Use the pattern 「{grammar_focus}」 in roughly "
            f"{n_sentences} of the sentences (about {grammar_pct}%).\n\n"
        )
    else:
        grammar_first = ""

    if lang == "zh":
        # zh 提示词内容与多语言管线之前完全一致，只是搬进了 DEFAULT_PROMPT_TEMPLATES
        # （issue #581）——用户可按模式在 DB 里覆盖模板，动态部分用记号替换。
        variables = {
            "grammar_block": grammar_first,
            "words": word_list,
            "max_hsk": str(max_hsk),
        }
        if mode == "qa":
            variables["topic"] = topic or "Describe something interesting."
        elif mode == "expository":
            variables["topic"] = topic or "an interesting subject"
        else:
            variables["topic_block"] = (
                f"- The story should be set around this topic or theme: {topic}\n" if topic else ""
            )
        tpl_mode = mode if mode in ("qa", "expository") else "story"
        prompt = _render_prompt(_story_prompt_template(tpl_mode), variables)
    elif multi:
        prompt = _multi_story_prompt(
            cards, word_list, mode=mode, topic=topic, max_hsk=max_hsk,
            grammar_first=grammar_first, has_slots=bool(slots), tense_cues=tense_cues, has_expr=has_expr,
            has_gap=has_gap, card_langs=[_card_lang(c) for c in cards])
    else:
        cfg = languages.get_lang_config(lang)
        lang_name = cfg["name_en"]
        learner = cfg["learner_level"]
        # Background-vocabulary cap follows the setup-modal slider (issue #596):
        # the shared 1-6 value maps to CEFR A1…C2 instead of HSK levels.
        cefr_cap = _CEFR_LEVELS.get(max_hsk, "B1")
        background_vocab = f"CEFR A1-{cefr_cap}"

        if mode == "qa":
            task_line = f"Answer the following question in {lang_name}, one sentence at a time, to help a {learner} learner review vocabulary.\nQuestion: {topic or 'Describe something interesting.'}"
            style_rule = "- The sentences together should form a coherent, informative answer to the question above\n- Do NOT use fictional characters or narrative story structure"
        elif mode == "expository":
            task_line = f"Write a short informative text in {lang_name} about the following topic, to help a {learner} learner review vocabulary.\nTopic: {topic or 'an interesting subject'}"
            style_rule = "- The sentences together should form a coherent, factual explanation of the topic above\n- Do NOT use fictional characters or narrative story structure"
        else:
            task_line = f"Write a short {lang_name} story to help a {learner} learner review vocabulary."
            topic_clause = f"- The story should be set around this topic or theme: {topic}\n" if topic else ""
            style_rule = f"{topic_clause}- The sentences must form a coherent narrative with the same recurring characters"

        slot_rule = (
            "\n- For items marked with →: the sentence MUST contain exactly the quoted "
            "conjugated form (not the infinitive); you may add a subject pronoun or "
            "other words around it"
            + (_TENSE_CONTEXT_RULE if tense_cues else "")
        ) if slots else ""
        expr_rule = (_EXPR_RULE if has_expr else "") + (_GAP_RULE if has_gap else "")
        prompt = f"""{task_line}

{grammar_first}Target words (each must appear verbatim in at least one sentence):
{word_list}

Rules:
- Each target word MUST appear verbatim in at least one sentence
- Write the sentences in the same order as the target word list above
- For items marked [SENTENCE]: use that exact text as the sentence, unchanged
- Use natural {lang_name} punctuation
- Use only simple {background_vocab} level vocabulary for non-target words; each sentence must contain exactly ONE target word from the list — do not use other target words from the list in that sentence
- Keep each sentence short and simple (max {cfg["sentence_limit"]})
{style_rule}
- Each target word must appear in exactly the given form; you may adapt or drop its leading article (le/la/les/un/une) to fit the sentence. Exception: adjectives and participles used as adjectives MUST agree in gender and number with the noun they describe (e.g. "Ana estaba cansada", not "cansado") — never write an agreement error just to keep the given form{slot_rule}{expr_rule}
- NEVER highlight, quote, or mark target words in any way — no "quotes", no 「brackets」, no （parentheses）, no bold, no underline; write them as plain text embedded naturally in the sentence
- NEVER use markdown formatting (**bold**, _italic_, etc.) anywhere in the output — write plain text only

Return ONLY a numbered list of {lang_name} sentences, no explanation:
1. ...
2. ..."""

    max_tokens = 8192

    logger.info("[%s] generate_story: %d 张卡片 mode=%s", model, len(cards), mode)
    logger.debug("Prompt:\n%s", prompt)

    card_by_id = {c["word_id"]: c for c in cards}
    t_start = time.time()
    missing_hint = ""
    best_partial: tuple | None = None  # (sentences, missing_word_ids) with fewest missing
    for attempt in range(2):
        retry_label = f" (retry {attempt}/{1})" if attempt > 0 else ""
        _set_progress(progress_key, phase="request", attempt=attempt + 1,
                      msg=f"Sending request to AI…{retry_label}", percent=max(5, 10 - attempt * 4))
        raw = _call_api(model, [{"role": "user", "content": prompt + missing_hint}], max_tokens,
                        purpose="story")

        logger.debug("Raw response attempt=%d (%d chars):\n%s", attempt + 1, len(raw), raw)

        # Parse numbered list: extract lines like "1. 句子"
        sentences_zh = []
        for line in raw.splitlines():
            m = re.match(r'^\d+\.\s+(.+)', line.strip())
            if m:
                sentences_zh.append(m.group(1).strip())

        if not sentences_zh:
            if not raw:
                logger.error("generate_story: attempt %d — empty response from API "
                             "(model=%s, max_tokens=%d). "
                             "If this is a reasoning model, it may have exhausted its token budget on thinking.",
                             attempt + 1, model, max_tokens)
            else:
                logger.error("generate_story: attempt %d — no numbered sentences found "
                             "(response was %d chars):\n%.500s…",
                             attempt + 1, len(raw), raw)
            continue

        # Match target words to sentences by string search
        seen_ids: set[int] = set()
        parsed = []
        for s_zh in sentences_zh:
            word_ids = []
            entry = {"word_ids": word_ids, "sentence_zh": s_zh, "tokens": []}
            s_is_cjk = multi and zh_annotate.cjk_ratio(s_zh) >= 0.2
            for card in cards:
                wid = card["word_id"]
                if wid in seen_ids:
                    continue
                c_lang = _card_lang(card)
                # Multi: a Chinese card only matches a CJK sentence, every other
                # card only a Latin-script one.
                if multi and (c_lang == "zh") != s_is_cjk:
                    continue
                # #1727: Mischsätze (Latein + chinesisches Zielwort und umgekehrt)
                # treffen keine Karte; die Schrift außerhalb des Zielworts zählt.
                if multi and not _multi_script_ok(s_zh, card["word_zh"], c_lang):
                    continue
                slot = slots.get(wid)
                if slot and _slot_form_in_sentence(slot["form"], s_zh):
                    entry["verb_slot"] = slot["slot"]
                    entry["grammar_hint"] = slot["label"]
                elif slot:
                    # Wrong form: still accept the card (don't lose the sentence)
                    # but attach no slot/tag — it would lie about what is drilled.
                    if not (_word_in_sentence(card["word_zh"], s_zh, c_lang) or any(
                            _slot_form_in_sentence(f, s_zh)
                            for f in card_forms.get(wid, ()))):
                        continue
                elif not (_word_in_sentence(card["word_zh"], s_zh, c_lang) or any(
                        _slot_form_in_sentence(f, s_zh)
                        for f in card_forms.get(wid, ()))):
                    # Conjugated forms of multi-word expressions count too (#1508).
                    continue
                word_ids.append(wid)
                seen_ids.add(wid)
                if multi:
                    entry["lang"] = c_lang
                break  # one target word per sentence
            if multi and "lang" not in entry:
                entry["lang"] = _guess_unmatched_lang(s_is_cjk, parsed, cards, _card_lang)
            parsed.append(entry)

        missing_ids = [wid for wid in word_id_set if wid not in seen_ids]
        if missing_ids:
            missing_words = [card_by_id[wid]["word_zh"] for wid in missing_ids if wid in card_by_id]
            logger.warning("generate_story: attempt %d — words missing: %s", attempt + 1, missing_words)
            # Slotted verbs: the retry hint names the required conjugated form (#1295).
            hint_words = [
                f"{card_by_id[wid]['word_zh']} (as \"{slots[wid]['form']}\")" if wid in slots
                else card_by_id[wid]["word_zh"]
                for wid in missing_ids if wid in card_by_id]
            _set_progress(progress_key, phase="warning", attempt=attempt + 1,
                          msg=f"⚠ Attempt {attempt + 1}: missing {missing_words} — retrying",
                          percent=0)
            missing_ratio = len(missing_ids) / len(cards)
            if best_partial is None or len(missing_ids) < len(best_partial[1]):
                best_partial = (parsed, missing_ids)
            if missing_ratio < 0.05:
                _patch_missing(parsed, missing_ids, card_by_id, lang=lang)
                _set_progress(progress_key, phase="translating",
                              msg="Translating sentences…", percent=88)
                _translate_story_sentences(parsed, progress_key=progress_key, lang=lang)
                _set_progress(progress_key, phase="ai_done",
                              msg=f"✓ {len(parsed)} sentences (attempt {attempt + 1})", percent=93)
                return parsed, prompt
            missing_hint = (
                f"\n\nIMPORTANT: Your previous attempt was missing these words "
                f"— each MUST appear verbatim in a sentence: {', '.join(hint_words)}"
            )
            continue

        logger.info("generate_story: success — %d sentences covering %d words (attempt %d) in %.1fs",
                    len(parsed), len(cards), attempt + 1, time.time() - t_start)
        _set_progress(progress_key, phase="translating",
                      msg="Translating sentences…", percent=88)
        _translate_story_sentences(parsed, progress_key=progress_key, lang=lang)
        logger.info("generate_story: DONE — %.1fs total", time.time() - t_start)
        _set_progress(progress_key, phase="ai_done",
                      msg=f"✓ {len(parsed)} sentences (attempt {attempt + 1})", percent=93)
        return parsed, prompt

    if best_partial is None:
        raise RuntimeError(
            "Story generation failed after 2 attempts (no usable sentences returned). "
            "Please try again or switch to a different model."
        )

    parsed, missing_ids = best_partial
    topup_sentences: list[dict] = []
    still_missing = list(missing_ids)
    if _allow_topup and 1 <= len(missing_ids) <= 20:
        missing_set = set(missing_ids)
        missing_cards = [c for c in cards if c["word_id"] in missing_set]
        logger.info("generate_story: top-up call for %d missing word(s)", len(missing_cards))
        try:
            topup_sentences, _ = generate_story(
                missing_cards, topic=topic, max_hsk=max_hsk, model=model,
                progress_key=progress_key, grammar_focus=grammar_focus,
                grammar_pct=grammar_pct, mode=mode, lang=lang, _allow_topup=False)
            covered = {w for s in topup_sentences for w in s["word_ids"]}
            still_missing = [w for w in missing_ids if w not in covered]
        except StoryCancelled:
            raise
        except Exception as e:
            logger.warning("generate_story: top-up call failed — %s", e)
            topup_sentences = []
    _patch_missing(parsed, still_missing, card_by_id, lang=lang)
    _set_progress(progress_key, phase="translating",
                  msg="Translating sentences…", percent=88)
    # translate before appending the top-up sentences: those are already translated
    _translate_story_sentences(parsed, progress_key=progress_key, lang=lang)
    parsed.extend(topup_sentences)
    _set_progress(progress_key, phase="ai_done",
                  msg=f"✓ {len(parsed)} sentences (patched)", percent=93)
    return parsed, prompt


def _patch_missing(sentences: list[dict], missing_word_ids: list[int],
                   card_by_id: dict[int, dict], lang: str = "zh") -> None:
    """Append fallback sentences for words the AI failed to include."""
    for wid in missing_word_ids:
        card = card_by_id.get(wid)
        if not card:
            continue
        # Multi (#1378): each card falls back in its own language
        card_lang = (card.get("word_lang") or "zh") if lang == MULTI_LANG else lang
        fallback_zh = (card.get("source_sentence")
                       or languages.fallback_sentence(card["word_zh"], card_lang))
        patched = {"word_ids": [wid], "sentence_zh": fallback_zh,
                   "sentence_en": "", "sentence_de": "", "sentence_fr": ""}
        if lang == MULTI_LANG:
            patched["lang"] = card_lang
        sentences.append(patched)


# ---------------------------------------------------------------------------
# Tense signal words (#1481)
#
# Google Translate keeps the meaning but loses the tense: German has no
# Indefinido/Imperfecto split and uses Perfekt and Präteritum almost
# interchangeably, so translating the German back picked the wrong tense.
# Slotted sentences are therefore (1) generated with a context that makes the
# tense the only natural choice and (2) translated by a cheap LLM that keeps
# that context visible in German. Everything else stays on Google Translate.
# ---------------------------------------------------------------------------

_TENSE_CONTEXT_RULE = (
    "\n- For items marked with →: the sentence must also make that tense the ONLY "
    "natural choice — build in the context named after \"context:\" (a time "
    "expression, signal word or trigger), so a learner who reads the sentence "
    "translated into German can tell which tense to use"
)


def _tense_cues_active(lang: str = "es") -> bool:
    try:
        import conj_patterns
        return conj_patterns.tense_cues_active(lang)
    except Exception:
        return False


def _tense_rules_de(slots: list[str], lang: str = "es") -> str:
    """One line per tense that occurs in `slots`: how German shows it."""
    import verb_slots
    lines = []
    for tense in dict.fromkeys((sl or "").partition(":")[0] for sl in slots):
        cue = verb_slots.tense_cue_de(tense, lang)
        if cue:
            lines.append(f"- {verb_slots.describe(tense + ':', lang).rstrip(', ')}: {cue}")
    return "\n".join(lines)


def translate_tense_sentences(items: list[dict], model: str = DEFAULT_MODEL) -> list[dict | None]:
    """German translations that keep the original tense recognisable (#1481).

    `items` = [{"sentence": "Ayer fui al cine.", "slot": "ind_pret:1s",
    "lang_name": "Spanish", "lang": "es"}, …], all of one language. Returns one entry per item:
    {"de": German sentence, "why": short German note on why this tense (#1485,
    may be "")}, or None where the reply had nothing usable. Never raises
    (all None on any failure — the caller keeps Google's translation)."""
    if not items:
        return []
    out: list[dict | None] = [None] * len(items)
    try:
        import verb_slots
        lang = items[0].get("lang") or "es"
        lines = "\n".join(
            f'{i + 1}. [{verb_slots.describe(it["slot"], lang)}] {it["sentence"]}'
            for i, it in enumerate(items))
        lang_name = items[0].get("lang_name") or "Spanish"
        prompt = (
            f"Translate each numbered {lang_name} sentence into natural German for a "
            f"learner who will translate the German back into {lang_name} and must "
            "then pick the SAME tense as the original. The tense of each sentence is "
            "given in [brackets].\n\n"
            "German does not distinguish these tenses by verb form alone (Perfekt and "
            "Präteritum are used almost interchangeably), so the tense must be "
            "unmistakable from the German wording:\n"
            f"{_tense_rules_de([it['slot'] for it in items], lang)}\n\n"
            "Rules:\n"
            "- Translate every time expression and signal word of the original.\n"
            "- If the original has no such marker, add a short, natural one in German "
            "(e.g. 'gestern', 'früher immer', 'heute schon') rather than leave the "
            "tense ambiguous.\n"
            "- Keep the meaning, person and number; stay short and natural.\n"
            "- Never name the tense in \"de\", never use brackets, quotes or notes there.\n"
            f"- \"why\": 1–2 short German sentences for the learner explaining why the "
            f"{lang_name} sentence uses this tense — name the signal word or context "
            "(e.g. „ayer“ → abgeschlossener Zeitpunkt in der Vergangenheit) and how the "
            "German translation shows it. May use **bold** for the signal words.\n"
            "Reply with ONLY a JSON array, no markdown fences, no explanation:\n"
            '[{"index": 1, "de": "…", "why": "…"}, …]\n\n'
            f"Sentences:\n{lines}"
        )
        raw = _call_api(model, [{"role": "user", "content": prompt}],
                        200 + 260 * len(items), purpose="tense_translate")
        start, end = raw.find("["), raw.rfind("]") + 1
        data = json.loads(raw[start:end]) if start != -1 and end != 0 else None
        if not isinstance(data, list):
            logger.warning("translate_tense_sentences: reply is no JSON array: %.200s", raw)
            return out
        for row in data:
            if not isinstance(row, dict):
                continue
            idx, de, why = row.get("index"), row.get("de"), row.get("why")
            if (isinstance(idx, bool) or not isinstance(idx, int)
                    or not 1 <= idx <= len(items) or out[idx - 1] is not None
                    or not isinstance(de, str) or not de.strip()):
                continue
            out[idx - 1] = {"de": de.strip(),
                            "why": why.strip() if isinstance(why, str) else ""}
        return out
    except StoryCancelled:
        raise
    except Exception as e:
        logger.warning("translate_tense_sentences failed — %s", e)
        return [None] * len(items)


_TENSE_BATCH_SIZE = 8
_TENSE_MAX_WORKERS = 4


def _compute_tense_translations(sentences: list[dict], progress_key: str | None = None,
                                lang: str = "zh") -> "tuple[list[dict], list[dict | None]]":
    """LLM part of the tense translation: returns (todo sentences, one result or
    None per sentence). Does not touch `sentences`. ([], []) when nothing to do."""
    def lang_of(s: dict) -> str:
        return s.get("lang") or (lang if lang != MULTI_LANG else "es")

    active = {l: _tense_cues_active(l) for l in
              {lang_of(s) for s in sentences if s.get("verb_slot")}}
    # Sorted by language: every batch below holds one language only.
    todo = sorted((s for s in sentences if s.get("verb_slot") and s.get("sentence_zh")
                   and active[lang_of(s)]), key=lang_of)
    if not todo:
        return [], []
    _set_progress(progress_key, phase="translating",
                  msg=f"Translating tenses… ({len(todo)})", percent=92)
    items = [{"sentence": s["sentence_zh"], "slot": s["verb_slot"],
              "lang": lang_of(s),
              "lang_name": languages.get_lang_config(lang_of(s))["name_en"]}
             for s in todo]
    batches = []
    for _, group in itertools.groupby(items, key=lambda it: it["lang"]):
        group = list(group)
        batches += [group[i:i + _TENSE_BATCH_SIZE]
                    for i in range(0, len(group), _TENSE_BATCH_SIZE)]
    if len(batches) == 1:
        return todo, translate_tense_sentences(batches[0])
    results: list[dict | None] = []
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(_TENSE_MAX_WORKERS, len(batches))) as pool:
        futures = [pool.submit(translate_tense_sentences, b) for b in batches]
        for f in futures:  # submission order = item order
            results.extend(f.result())
    return todo, results


def _apply_tense_translations(todo: list[dict], results: list[dict | None]) -> None:
    done = 0
    for s, res in zip(todo, results):
        if res:
            s["sentence_de"] = res["de"]
            if res["why"]:
                s["tense_reason"] = res["why"]
            done += 1
    if todo:
        logger.info("tense translation: %d/%d sentences", done, len(todo))


def _retranslate_tense_sentences(sentences: list[dict], progress_key: str | None = None,
                                 lang: str = "zh") -> None:
    """Replace Google's German of every slotted sentence (verb_slot set) by an
    LLM translation that keeps the tense (#1481). In place; a sentence whose
    LLM translation fails keeps Google's. No-op when the setting is off."""
    try:
        todo, results = _compute_tense_translations(sentences, progress_key, lang)
        _apply_tense_translations(todo, results)
    except StoryCancelled:
        raise
    except Exception as e:
        logger.warning("_retranslate_tense_sentences skipped — %s", e)


def _translate_story_sentences(parsed: list[dict], progress_key: str | None = None,
                               lang: str = "zh") -> None:
    """Google translation and the tense LLM translation run concurrently; the
    tense German is applied afterwards so it still overwrites Google's."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_compute_tense_translations, parsed, progress_key, lang)
        try:
            _fill_translations(parsed, progress_key=progress_key, lang=lang)
        except BaseException:
            fut.cancel()
            raise
        try:
            todo, results = fut.result()
        except StoryCancelled:
            raise
        except Exception as e:
            logger.warning("_retranslate_tense_sentences skipped — %s", e)
            return
    _apply_tense_translations(todo, results)


def regenerate_entry_fields(
    word: dict,
    characters: list[dict],
    fields: list[str],
    model: str = DEFAULT_MODEL,
) -> dict:
    """
    Regenerate specified fields for a vocabulary entry using SKILL.md format.

    fields: subset of ["notes", "examples", "etymology", "compounds"]
    Returns a dict with a subset of:
      notes:      str  (German prose)
      examples:   list[{zh, pinyin, english, de}]
      characters: list[{char, etymology?, compounds?}]
    """
    if not fields:
        return {}

    note_type = word.get("note_type", "vocabulary")
    word_zh   = word.get("word_zh", "")
    trad      = word.get("traditional", "")
    pinyin_   = word.get("pinyin", "")
    eng       = word.get("definition", "")
    de        = word.get("definition_de", "")
    hsk       = word.get("hsk_level", "")
    register  = word.get("register", "")

    want_notes    = "notes" in fields
    want_examples = "examples" in fields
    want_etym     = "etymology" in fields
    want_comp     = "compounds" in fields
    want_meanings = "other_meanings" in fields
    want_chars    = want_etym or want_comp or want_meanings
    want_def      = any(f in fields for f in ("definition", "definition_zh", "definition_de", "definition_fr", "pos"))

    # --- Entry header ---
    trad_line = f" / traditional: {trad}" if trad and trad != word_zh else ""
    entry_block = (
        f"type: {note_type}\n"
        f"simplified: {word_zh}{trad_line}\n"
        f"pinyin: {pinyin_}\n"
        f"english: {eng}\n"
        f"german: {de}\n"
        f"hsk: {hsk}\n"
        f"register: {register}"
    )

    # --- Character list (only when needed) ---
    char_block = ""
    if want_chars and characters:
        lines = [
            f"  - {c['char']} (pinyin: {c.get('pinyin', '')}, HSK {c.get('hsk_level', '?')})"
            for c in characters
        ]
        char_block = "\nCharacters:\n" + "\n".join(lines)

    # --- Per-field instructions ---
    sections: list[str] = []

    if want_def:
        def_lines = ["Generate concise one-line definitions. Keep each under 10 words."]
        if "pos" in fields:
            def_lines.append('- pos: part of speech abbreviation (e.g. "v.", "n.", "adj.", "adv.", "expr.", "pron.", "conj.")')
        if "definition" in fields:
            def_lines.append('- definition: English definition (e.g. "to study; to learn")')
        if "definition_zh" in fields:
            def_lines.append('- definition_zh: Chinese definition (e.g. "学习；研究")')
        if "definition_de" in fields:
            def_lines.append('- definition_de: German definition (e.g. "studieren; lernen")')
        if "definition_fr" in fields:
            def_lines.append('- definition_fr: French definition (e.g. "étudier; apprendre")')
        sections.append("DEFINITION FIELDS:\n" + "\n".join(def_lines))

    if want_notes:
        if note_type == "sentence":
            sections.append(
                "NOTES: Write a German explanation for this sentence (2-3 paragraphs).\n"
                "Include: breakdown of key vocabulary + grammar; list key components as "
                "「- 词语 (pinyin) — meaning」; explain grammar structures used."
            )
        else:
            sections.append(
                "NOTES: Write German usage notes (2-4 paragraphs). Include:\n"
                "- Opening sentence on what the word means and how it's used\n"
                "- **Häufige Ausdrücke:** with 3-5 collocations (「- 词语 (pinyin) — German meaning」)\n"
                "- **Wichtiger Unterschied:** comparing with a similar word (if applicable)\n"
                "- **Kulturelle Anmerkung:** (if relevant)"
            )

    if want_examples:
        sections.append(
            "EXAMPLES: Generate 3-4 example sentences. Each must use the target word verbatim.\n"
            "Each example: {\"zh\": \"<sentence>\", \"pinyin\": \"<full pinyin>\", "
            "\"english\": \"<translation>\", \"de\": \"<German translation>\"}"
        )

    if want_chars:
        n_chars = len(characters)
        char_field_lines = []
        if want_meanings:
            char_field_lines.append(
                "  - other_meanings: array of 2-4 short German strings giving the core meaning(s) of this single character "
                "(e.g. [\"tragen\", \"mitnehmen\", \"begleiten\"]). REQUIRED — do not omit."
            )
        if want_etym:
            char_field_lines.append(
                "  - etymology: 2-4 sentences German PROSE (NO bullet points) on components, "
                "historical origin, meaning evolution"
            )
        if want_comp:
            char_field_lines.append(
                "  - compounds: 3-5 common compound words using this character. "
                "Each: {\"simplified\": \"词\", \"pinyin\": \"...\", \"meaning\": \"German (NO colons)\"}"
            )
        sections.append(
            f"CHARACTER DATA: Return EXACTLY {n_chars} object(s) in the \"characters\" array — "
            f"one per character listed above. Do NOT skip any character.\n"
            + "\n".join(char_field_lines)
        )

    # --- JSON template ---
    json_keys = []
    if "pos" in fields:
        json_keys.append('  "pos": "v."')
    if "definition" in fields:
        json_keys.append('  "definition": "<English>"')
    if "definition_zh" in fields:
        json_keys.append('  "definition_zh": "<中文>"')
    if "definition_de" in fields:
        json_keys.append('  "definition_de": "<Deutsch>"')
    if "definition_fr" in fields:
        json_keys.append('  "definition_fr": "<français>"')
    if want_notes:
        json_keys.append('  "notes": "<German prose>"')
    if want_examples:
        json_keys.append('  "examples": [{"zh": "...", "pinyin": "...", "english": "...", "de": "..."}]')
    if want_chars:
        char_obj_keys = '"char": "X"'
        if want_meanings:
            char_obj_keys += ', "other_meanings": ["...", "..."]'
        if want_etym:
            char_obj_keys += ', "etymology": "..."'
        if want_comp:
            char_obj_keys += ', "compounds": [{"simplified": "...", "pinyin": "...", "meaning": "..."}]'
        # Show one example object per actual character so the AI knows the expected array length
        char_example = "{" + char_obj_keys + "}"
        char_array = ", ".join([char_example] * max(len(characters), 1))
        json_keys.append(f'  "characters": [{char_array}]')

    json_template = "{\n" + ",\n".join(json_keys) + "\n}"

    prompt = (
        f"You are a Chinese dictionary expert generating SRS flashcard content.\n\n"
        f"Entry:\n{entry_block}{char_block}\n\n"
        f"Generate ONLY the fields listed. All German text must be in German.\n\n"
        + "\n\n".join(sections)
        + f"\n\nReturn ONLY valid JSON with exactly these top-level keys:\n{json_template}"
    )

    logger.info("[%s] regenerate_entry_fields: %s fields=%s", model, word_zh, fields)
    raw = _call_api(model, [{"role": "user", "content": prompt}], max_tokens=2400,
                    purpose=f"regen:{word_zh}")

    json_match = re.search(r'\{.*\}', raw, re.DOTALL)
    if json_match:
        raw = json_match.group(0)

    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError) as e:
        logger.error("regenerate_entry_fields: JSON parse error for %s: %s", word_zh, e)
        return {}


def generate_entry_etymology(word: dict, model: str = DEFAULT_MODEL) -> str:
    """Regenerate the entry-level etymology of a Romance-language word (#906).

    Deliberately NOT part of regenerate_entry_fields(): that one is a Chinese
    dictionary prompt whose "etymology" means *per character*, and it answers
    in JSON so it can carry a whole characters[] array. Here there is exactly
    one prose block to produce, so the model answers in plain text.

    Raises ValueError when the model returns nothing usable — an empty
    Etymology block written over a good one would be worse than an error.
    """
    lang = word.get("lang") or "zh"
    cfg = languages.get_lang_config(lang)
    headword = word.get("word_zh", "")
    gloss = word.get("definition_de") or word.get("definition") or ""

    extra = (
        "ALWAYS add one sentence comparing it with the French equivalent "
        "(the learner speaks French): name the French word in *asterisks* "
        "and say whether it shares the source (*noche* ~ frz. *nuit*, beide "
        "< lat. *nox*) or comes from a different root (*hablar* < lat. "
        "*fabulari*, aber frz. *parler* < *parabolare*). "
    ) if lang == "es" else ""

    prompt = (
        f"You are an etymologist writing for a German-speaking learner of "
        f"{cfg['name_en']} ({cfg['learner_level']}).\n\n"
        f"Word: {headword}\n"
        f"Meaning: {gloss}\n"
        f"Part of speech: {word.get('pos') or '—'}\n\n"
        "Write the word's origin as GERMAN PROSE — 2-4 sentences, no bullet "
        "points, no heading, no markdown fences. Cover the source word "
        "(Latin, Greek, Frankish, Arabic, …) with its original meaning, the "
        "path into the modern language, how the meaning shifted, and any "
        "German or English cognate the learner already knows. " + extra +
        "Mark foreign "
        "source words with *asterisks*. If the origin is genuinely disputed "
        "or unknown, say that in one sentence — never invent one.\n\n"
        "Return ONLY the prose."
    )

    logger.info("[%s] generate_entry_etymology: %s (%s)", model, headword, lang)
    raw = _call_api(model, [{"role": "user", "content": prompt}], max_tokens=600,
                    purpose=f"etymology:{headword}")
    text = (raw or "").strip()
    # Strip an accidental markdown fence, and the heading the prompt forbids.
    text = re.sub(r'^```[a-z]*\n?|```$', '', text).strip()
    text = re.sub(r'^\*\*(Étymologie|Etimología|Etymologie|Etymology)\s*:?\*\*\s*', '', text)
    if not text:
        raise ValueError(f"AI returned no etymology for {headword!r}")
    return text


# ---------------------------------------------------------------------------
# Full dictionary entry as YAML (issue #627) — the in-app twin of the de-zh-bot
# skill. The output goes straight into importer.import_yaml_content(), so it
# must follow docs/yaml-format.md exactly; every field below has a consumer in
# importer._entry_to_word / _process_characters / _process_word_relations.
# ---------------------------------------------------------------------------

_ENTRY_YAML_EXAMPLE = """- type: word
  date: "03/27"
  simplified: 生态
  traditional: 生態
  pinyin: shēngtài
  english: ecology / ecosystem / (figurative) environment
  german: Ökologie / Ökosystem / (übertragen) Umfeld
  definition_zh: 生物与环境相互作用形成的系统；引申指互相关联的整体
  pos: noun
  hsk: "5"
  register: formal_written
  measure_word:
    - simplified: 种
      pinyin: zhǒng
      meaning: Art oder Typ (für Ökosysteme)
  note: |
    Ein Substantiv, das im wissenschaftlichen Sinne "Ökologie" und im weiteren
    Sinne "Ökosystem" bedeutet. Ursprünglich aus der Biologie, hat es sich auf
    vernetzte Systeme in Wirtschaft und Gesellschaft ausgeweitet.

    **Häufige Ausdrücke:**
    - 生态环境 (shēngtài huánjìng) — ökologische Umwelt
    - 生态系统 (shēngtài xìtǒng) — Ökosystem
  examples:
    - zh: 保护生态环境是我们每个人的责任。
      pinyin: Bǎohù shēngtài huánjìng shì wǒmen měi gè rén de zérèn.
      english: Protecting the ecological environment is everyone's responsibility.
      de: Die ökologische Umwelt zu schützen ist die Verantwortung eines jeden.
    - zh: 阿里巴巴构建了一个庞大的商业生态系统。
      pinyin: Ālǐbābā gòujiànle yī gè pángdà de shāngyè shēngtài xìtǒng.
      english: Alibaba has built a vast business ecosystem.
      de: Alibaba hat ein riesiges Geschäftsökosystem aufgebaut.
  synonyms:
    - simplified: 环境
      pinyin: huánjìng
      meaning: Umwelt, Umgebung
  word_analyses:
    - char_only: 生
      pinyin: shēng
      hsk: "1"
    - type: word
      simplified: 态
      traditional: 態
      pinyin: tài
      english: state, condition, form
      hsk: "4"
      characters:
        - char: 态
          simplified: 态
          traditional: 態
          pinyin: tài
          hsk: "4"
          detailed_analysis: true
          meaning_in_context: Zustand, Beschaffenheit
          compounds:
            - simplified: 状态
              pinyin: zhuàngtài
              meaning: Zustand, Verfassung
            - simplified: 态度
              pinyin: tàidù
              meaning: Haltung, Einstellung
          etymology: |
            Phonosemantische Verbindung. Die traditionelle Form 態 besteht aus
            dem Radikal 心 (Herz) und der phonetischen Komponente 能 (néng,
            "Fähigkeit"). Das Herzradikal weist auf einen geistigen Zustand hin.
"""

_ENTRY_YAML_PROMPT = """You are a Chinese dictionary expert producing an SRS flashcard entry for a
German-speaking learner (HSK 4-5). Generate a complete YAML entry for: {word}

Return ONLY the YAML — a single list item starting with "- type:". No markdown
fences, no commentary before or after.

TYPE — pick exactly one:
  word        a single word or compound (most common)
  chengyu     a four-character idiom
  expression  a fixed multi-word phrase or colloquial expression
  sentence    a full sentence (ends with 。？！)

REQUIRED FIELDS (all types): type, simplified, pinyin, english, german,
definition_zh, pos, hsk, date: "{today}".
  - traditional: only when it differs from simplified
  - register: one of spoken_colloquial, spoken_neutral, neutral, formal_written,
    literary, slang
  - hsk: a quoted single digit "1"-"6" (use the closest level for non-HSK words)
  - definition_zh: the meaning in simple Chinese (HSK 1-4 vocabulary)
  - pos: noun, verb, adjective, adverb, conjunction, measure word, …

LANGUAGE RULES — these fields MUST be German:
  note, explanations, etymology, meaning_in_context, compounds[].meaning,
  measure_word[].meaning, synonyms[].meaning, antonyms[].meaning, examples[].de
  examples[].english is English; simplified/pinyin are Chinese/pinyin.

CONTENT:
  - note (word/chengyu/expression) or explanations (sentence): German prose
    block scalar (|) explaining usage, common collocations, nuance
  - examples: 2-4 sentences, EACH with all four keys zh, pinyin, english, de
  - measure_word: only for nouns
  - synonyms / antonyms: include when they add real value (always for chengyu)
  - word_analyses: for word/chengyu/expression cover every component character:
      * HSK 1-2 characters → `char_only:` + pinyin + hsk
      * HSK 3+ characters → `type: word` block with a nested `characters:` list
        whose entry has detailed_analysis: true, meaning_in_context, 2-4
        compounds and a prose `etymology:` block scalar (no bullet points)
    For `sentence`, cover the 2-4 most important vocabulary items instead.

YAML SAFETY — the output is parsed by a strict loader:
  - Never use double quotes for meaning/english/german fields. If a colon is
    unavoidable inside an inline string, wrap it in single quotes; better yet,
    rephrase to avoid the colon.
  - note / explanations / etymology use block scalars (|) — colons are safe there.
  - Indent consistently with two spaces; no tab characters.

EXAMPLE of the expected shape (for 生态):

{example}
"""


# ---------------------------------------------------------------------------
# The French twin (issue #726) — same contract, different format: the entry is
# the French half of docs/yaml-format.md ("法语格式"), ported from the de-fr-bot
# skill. importer._normalize_fr_entry maps word/level/examples[].fr onto the
# internal keys, so everything downstream stays shared with Chinese.
# ---------------------------------------------------------------------------

_ENTRY_YAML_EXAMPLE_FR = """- type: word
  date: "07/21"
  word: parler
  pos: verbe
  english: to speak, to talk
  german: sprechen, reden
  level: "A1"
  register: neutral
  note: |
    Regelmäßiges Verb auf -er. Grundverb für „sprechen" — mit Sprache direkt
    danach (parler français), mit „de" für „über etwas sprechen" (parler de qc),
    mit „à" für den Gesprächspartner (parler à qn).

    **Häufige Ausdrücke:**
    - parler couramment — fließend sprechen
    - entendre parler de — von etwas hören
  etymology: |
    Vom kirchenlateinischen *parabolare* („in Gleichnissen reden"), abgeleitet
    von griech. *parabolé* („Vergleich, Gleichnis"). Dasselbe Wort steckt in
    dt. „Parabel" und in span. *hablar*. Das nüchterne lateinische *loqui*
    („sprechen") wurde dabei vollständig verdrängt — ein hübsches Beispiel
    dafür, wie ein bildhafter Ausdruck das Normalwort ersetzt.
  examples:
    - fr: Je parle un peu français.
      english: I speak a little French.
      german: Ich spreche ein wenig Französisch.
    - fr: Nous avons parlé de toi hier.
      english: We talked about you yesterday.
      german: Wir haben gestern über dich gesprochen.
  synonyms:
    - word: discuter
      meaning: diskutieren, sich unterhalten
  antonyms:
    - word: se taire
      meaning: schweigen
  conjugations:
    présent:
      je: parle
      tu: parles
      il/elle: parle
      nous: parlons
      vous: parlez
      ils/elles: parlent
    passé composé:
      je: ai parlé
      tu: as parlé
      il/elle: a parlé
      nous: avons parlé
      vous: avez parlé
      ils/elles: ont parlé
    imparfait:
      je: parlais
      tu: parlais
      il/elle: parlait
      nous: parlions
      vous: parliez
      ils/elles: parlaient
    futur simple:
      je: parlerai
      tu: parleras
      il/elle: parlera
      nous: parlerons
      vous: parlerez
      ils/elles: parleront
    conditionnel présent:
      je: parlerais
      tu: parlerais
      il/elle: parlerait
      nous: parlerions
      vous: parleriez
      ils/elles: parleraient
    subjonctif présent:
      que je: parle
      que tu: parles
      qu'il/elle: parle
      que nous: parlions
      que vous: parliez
      qu'ils/elles: parlent
    impératif:
      tu: parle
      nous: parlons
      vous: parlez
    participe présent: parlant
    participe passé: parlé (avoir)

- type: word
  date: "07/21"
  word: le chat
  pos: nom (m)
  english: cat
  german: die Katze, der Kater
  level: "A1"
  register: neutral
  gender: m
  note: |
    Männliches Substantiv. Für weibliche Katzen sagt man "la chatte".
  etymology: |
    Vom spätlateinischen *cattus*, das erst in der Kaiserzeit das ältere
    *feles* verdrängte und wohl aus einer afrikanischen Sprache stammt.
    Dieselbe Wurzel liegt dt. „Katze" und engl. *cat* zugrunde.
  examples:
    - fr: Le chat dort sur le canapé.
      english: The cat is sleeping on the couch.
      german: Die Katze schläft auf dem Sofa.
  forms:
    nombre:
      pluriel: chats

- type: word
  date: "07/21"
  word: vert
  pos: adjectif
  english: green
  german: grün
  level: "A1"
  register: neutral
  note: |
    Regelmäßiges Adjektiv, stimmt in Genus und Numerus mit dem Substantiv überein.
  etymology: |
    Vom lateinischen *viridis* („grün, frisch"), zur Wurzel *virere*
    („grünen, kräftig sein"). Verwandt sind engl. *verdant* und ital. *verde*;
    im Deutschen gibt es keine direkte Entsprechung.
  examples:
    - fr: Le pull vert est à moi.
      english: The green sweater is mine.
      german: Der grüne Pullover gehört mir.
  forms:
    genre:
      féminin: verte
      féminin pluriel: vertes
    nombre:
      pluriel: verts
"""

_ENTRY_YAML_PROMPT_FR = """You are a French dictionary expert producing an SRS flashcard entry for a
German-speaking learner (CEFR B1, everyday spoken French). Generate a complete
YAML entry for: {word}

Return ONLY the YAML — a single list item starting with "- type:". No markdown
fences, no commentary before or after.

TYPE — pick exactly one:
  word        a single word (verb, noun, adjective, adverb)
  expression  a multi-word phrase acting as a unit (idiom, collocation)
  sentence    a full sentence

The headword key is named after the type: `word:`, `expression:` or `sentence:`.
There is no `simplified` field and no Chinese in the output.

DICTIONARY FORM — the headword is ALWAYS the lemma, never the form that was
typed in. Daniel picks words out of texts, so the input is often inflected
(mangeons, réduites, chats, plus belle). Normalise it:
  - verb   -> the infinitive (mangeons -> manger, a réduit -> réduire)
  - noun   -> the singular, with its article in `pos` (chats -> chat)
  - adjective -> the masculine singular (réduites -> réduit, belle -> beau)
  - everything else (adverb, preposition …) -> its invariable citation form
The inflected form the learner typed is not lost: name it in one short German
sentence inside `note` ("Eingegeben war die 1. Person Plural Präsens
*mangeons*.") — and it must also appear in `conjugations`/`forms`, which are
required anyway. Two exceptions, where the typed form IS the entry: a
lexicalised form with a meaning of its own (a participle used as a noun or
adjective), and anything of type `expression` or `sentence`.

GAPPED STRUCTURES — correlative constructions whose parts are separated by other
words (ne ... pas, ni ... ni, non seulement ... mais aussi) are type `expression`;
write the headword with " ... " (three dots, spaces around) marking each gap:
`ne ... pas`. Keep the input's parts; do not fill the gaps in the headword.
Examples must show the gaps filled ("Je ne mange pas de viande.").

REQUIRED FIELDS: type, the headword key, english, german, level, date: "{today}".
  - pos: French part of speech — verbe, nom (m), nom (f), adjectif, adverbe,
    locution … NOUNS ALWAYS CARRY THEIR GENDER. Omit pos for `sentence`.
  - level: a quoted CEFR string "A1"…"C2"
  - register: one of spoken_colloquial, spoken_neutral, neutral, formal_written,
    literary, slang
  - english / german: concise glosses; separate distinct meanings with " / "
  - gender: REQUIRED FOR EVERY NOUN, omitted for everything else. One of
    m, f, mf (structurally both, e.g. some nouns for people). This is the
    entry's OWN grammatical gender, separate from any inflected forms below.
  - forms: REQUIRED FOR EVERY NOUN AND ADJECTIVE, omitted for verbs/sentences.
    A mapping {{dimension: {{slot: form}}}} of inflected surface forms — nouns
    need "nombre: {{pluriel: <plural form>}}"; adjectives need BOTH
    "genre: {{féminin: <feminine>, féminin pluriel: <feminine plural>}}" AND
    "nombre: {{pluriel: <masculine plural>}}". Only include forms that
    genuinely differ from the headword (an invariable adjective like "rose"
    still needs its plural "roses" if that changes).

LANGUAGE RULES — these fields MUST be German:
  note, explanations, etymology, synonyms[].meaning, antonyms[].meaning,
  examples[].german — every sentence of them, start to finish. Never switch
  into the target language mid-text; quote target-language words in
  *asterisks* or «guillemets» inside the German prose.
  examples[].english is English; the headword and examples[].fr are French.

CONTENT:
  - note (word/expression): German prose block scalar (|) covering usage,
    common collocations and false-friend warnings. Do NOT put etymology here —
    it has its own field (below).
  - etymology: REQUIRED FOR EVERY word/expression, omitted for `sentence`.
    German prose block scalar (|), 2-4 sentences, NO bullet points and NO
    "**Étymologie:**" heading (the UI already labels the block). Cover: the
    Latin/Greek/Frankish/Arabic … source word with its original meaning, the
    path into French, how the meaning shifted, and — this is the part that
    makes a word stick — related German or English cognates the learner
    already knows (travailler < lat. *tripalium* — daher auch engl.
    *travel*). Mark foreign source words with *asterisks*. If the origin is
    genuinely unclear, say so in one sentence instead of inventing one.
  - examples: 2-4 sentences, EACH with all three keys fr, english, german
  - synonyms / antonyms: {{word, meaning}} items; include when they add real value
  - conjugations: REQUIRED FOR EVERY VERB, omitted for everything else.
    All of: présent, passé composé, imparfait, futur simple,
    conditionnel présent, subjonctif présent, impératif, participe présent,
    participe passé. Person keys are exactly je, tu, il/elle, nous, vous,
    ils/elles (subjonctif: que je, que tu, qu'il/elle, que nous, que vous,
    qu'ils/elles; impératif: only tu, nous, vous). The person key stays `je`
    even where elision would give `j'…`, and the form is what follows the
    pronoun (ai parlé, irai). passé composé includes the auxiliary; participe
    passé names it in parentheses — parlé (avoir), allé (être). Pronominal
    verbs keep the reflexive pronoun in the form (me lève). Never guess
    irregular forms.
  - sentence type: use `explanations` (German block scalar) instead of note,
    add `source_de` with the German original, and optionally
    similar_sentences: [{{fr, german}}].

YAML SAFETY — the output is parsed by a strict loader:
  - Never use double quotes for meaning/english/german fields. If a colon is
    unavoidable inside an inline string, wrap it in single quotes; better yet,
    rephrase to avoid the colon.
  - A French apostrophe inside a single-quoted string must be doubled
    ('l''école'). Prefer leaving such values unquoted.
  - note / explanations use block scalars (|) — colons are safe there.
  - Indent consistently with two spaces; no tab characters.

EXAMPLES of the expected shape (a verb with conjugations, a noun with
gender+forms, an adjective with forms):

{example}
"""


# ---------------------------------------------------------------------------
# The Spanish twin (issue #805) — same Romance-family contract as French
# (docs/yaml-format.md "西班牙语格式"), just different vocabulary: gender,
# forms (plural/feminine), and a fuller conjugation table (Spanish distinguishes
# more tenses in everyday speech than the French set already covers).
# importer._normalize_romance_entry(entry, "es") maps word/level/examples[].es
# onto the internal keys the same way it does for French.
# ---------------------------------------------------------------------------

_ENTRY_YAML_EXAMPLE_ES = """- type: word
  date: "07/21"
  word: hablar
  pos: verbo
  english: to speak, to talk
  german: sprechen, reden
  level: "A1"
  register: neutral
  note: |
    Regelmäßiges Verb auf -ar. Grundverb für „sprechen" — mit Sprache direkt
    danach (hablar español), mit „de" für „über etwas sprechen" (hablar de algo),
    mit „con" für den Gesprächspartner (hablar con alguien).
  etymology: |
    Vom lateinischen *fabulari* („erzählen, plaudern"), zu *fabula*
    („Erzählung") — dieselbe Wurzel wie dt. „Fabel". Das klassische *loqui*
    („sprechen") ging unter, das umgangssprachliche Wort setzte sich durch.
    Franz. *parler* ging denselben Weg, nur über *parabolare*.
  examples:
    - es: Hablo un poco de español.
      english: I speak a little Spanish.
      german: Ich spreche ein wenig Spanisch.
    - es: Hablamos de ti ayer.
      english: We talked about you yesterday.
      german: Wir haben gestern über dich gesprochen.
  synonyms:
    - word: charlar
      meaning: plaudern, sich unterhalten
  antonyms:
    - word: callarse
      meaning: schweigen
  conjugations:
    presente:
      yo: hablo
      tú: hablas
      él/ella: habla
      nosotros: hablamos
      vosotros: habláis
      ellos/ellas: hablan
    pretérito perfecto:
      yo: he hablado
      tú: has hablado
      él/ella: ha hablado
      nosotros: hemos hablado
      vosotros: habéis hablado
      ellos/ellas: han hablado
    pretérito indefinido:
      yo: hablé
      tú: hablaste
      él/ella: habló
      nosotros: hablamos
      vosotros: hablasteis
      ellos/ellas: hablaron
    imperfecto:
      yo: hablaba
      tú: hablabas
      él/ella: hablaba
      nosotros: hablábamos
      vosotros: hablabais
      ellos/ellas: hablaban
    futuro:
      yo: hablaré
      tú: hablarás
      él/ella: hablará
      nosotros: hablaremos
      vosotros: hablaréis
      ellos/ellas: hablarán
    condicional:
      yo: hablaría
      tú: hablarías
      él/ella: hablaría
      nosotros: hablaríamos
      vosotros: hablaríais
      ellos/ellas: hablarían
    presente de subjuntivo:
      yo: hable
      tú: hables
      él/ella: hable
      nosotros: hablemos
      vosotros: habléis
      ellos/ellas: hablen
    participio: hablado
    gerundio: hablando

- type: word
  date: "07/21"
  word: el gato
  pos: sustantivo (m)
  english: cat
  german: die Katze, der Kater
  level: "A1"
  register: neutral
  gender: m
  note: |
    Männliches Substantiv. Für weibliche Katzen sagt man "la gata".
  etymology: |
    Vom spätlateinischen *cattus*, das erst in der Kaiserzeit das ältere
    *feles* verdrängte. Dieselbe Wurzel liegt dt. „Katze", engl. *cat* und
    franz. *chat* zugrunde.
  examples:
    - es: El gato duerme en el sofá.
      english: The cat is sleeping on the couch.
      german: Die Katze schläft auf dem Sofa.
  forms:
    numero:
      plural: gatos

- type: word
  date: "07/21"
  word: verde
  pos: adjetivo
  english: green
  german: grün
  level: "A1"
  register: neutral
  note: |
    Regelmäßiges Adjektiv. Endet auf -e, deshalb gleiche Form für Maskulin
    und Femininum — nur die Pluralform ändert sich.
  etymology: |
    Vom lateinischen *viridis* („grün, frisch"), zur Wurzel *virere*
    („grünen, kräftig sein"). Verwandt sind engl. *verdant* und franz. *vert*.
  examples:
    - es: El jersey verde es mío.
      english: The green sweater is mine.
      german: Der grüne Pullover gehört mir.
  forms:
    numero:
      plural: verdes
"""

_ENTRY_YAML_PROMPT_ES = """You are a Spanish dictionary expert producing an SRS flashcard entry for a
German-speaking learner (CEFR A2, everyday spoken Spanish). Generate a complete
YAML entry for: {word}

Return ONLY the YAML — a single list item starting with "- type:". No markdown
fences, no commentary before or after.

TYPE — pick exactly one:
  word        a single word (verb, noun, adjective, adverb)
  expression  a multi-word phrase acting as a unit (idiom, collocation)
  sentence    a full sentence

The headword key is named after the type: `word:`, `expression:` or `sentence:`.
There is no `simplified` field and no Chinese in the output.

DICTIONARY FORM — the headword is ALWAYS the lemma, never the form that was
typed in. Daniel picks words out of texts, so the input is often inflected
(hablamos, reducidas, gatos, más bella). Normalise it:
  - verb   -> the infinitive (hablamos -> hablar, ha reducido -> reducir)
  - noun   -> the singular, with its article in `pos` (gatos -> el gato)
  - adjective -> the masculine singular (reducidas -> reducido)
  - everything else (adverb, preposition …) -> its invariable citation form
The inflected form the learner typed is not lost: name it in one short German
sentence inside `note` ("Eingegeben war die 1. Person Plural Präsens
*hablamos*.") — and it must also appear in `conjugations`/`forms`, which are
required anyway. Two exceptions, where the typed form IS the entry: a
lexicalised form with a meaning of its own (a participle used as a noun or
adjective), and anything of type `expression` or `sentence`.

GAPPED STRUCTURES — correlative constructions whose parts are separated by other
words (tanto ... como, ni ... ni, no solo ... sino también) are type `expression`;
write the headword with " ... " (three dots, spaces around) marking each gap:
`tanto ... como`. Keep the input's parts; do not fill the gaps in the headword.
Examples must show the gaps filled ("Tanto ella como yo vamos.").

REQUIRED FIELDS: type, the headword key, english, german, level, date: "{today}".
  - pos: Spanish part of speech — verbo, sustantivo (m), sustantivo (f),
    adjetivo, adverbio, locución … NOUNS ALWAYS CARRY THEIR GENDER. Omit pos
    for `sentence`.
  - level: a quoted CEFR string "A1"…"C2"
  - register: one of spoken_colloquial, spoken_neutral, neutral, formal_written,
    literary, slang
  - english / german: concise glosses; separate distinct meanings with " / "
  - gender: REQUIRED FOR EVERY NOUN, omitted for everything else. One of
    m, f, mf (structurally both, e.g. some nouns for people). This is the
    entry's OWN grammatical gender, separate from any inflected forms below.
  - forms: REQUIRED FOR EVERY NOUN AND ADJECTIVE, omitted for verbs/sentences.
    A mapping {{dimension: {{slot: form}}}} of inflected surface forms — nouns
    need "numero: {{plural: <plural form>}}"; adjectives need "numero:
    {{plural: <plural form>}}" and, when the adjective actually varies by
    gender (most -o/-a adjectives do, -e ones usually don't), also "genero:
    {{femenino: <feminine>, femenino plural: <feminine plural>}}". Only include
    forms that genuinely differ from the headword.

LANGUAGE RULES — these fields MUST be German:
  note, explanations, etymology, synonyms[].meaning, antonyms[].meaning,
  examples[].german — every sentence of them, start to finish. Never switch
  into the target language mid-text; quote target-language words in
  *asterisks* or «guillemets» inside the German prose.
  examples[].english is English; the headword and examples[].es are Spanish.

CONTENT:
  - note (word/expression): German prose block scalar (|) covering usage,
    common collocations and false-friend warnings. Do NOT put etymology here —
    it has its own field (below).
  - etymology: REQUIRED FOR EVERY word/expression, omitted for `sentence`.
    German prose block scalar (|), 2-4 sentences, NO bullet points and NO
    "**Etimología:**" heading (the UI already labels the block). Cover: the
    Latin/Greek/Arabic/Gothic … source word with its original meaning, the
    path into Spanish, how the meaning shifted, and — this is the part that
    makes a word stick — related German or English cognates the learner
    already knows (*ojalá* < arab. *inšāʾ Allāh*). ALWAYS add one sentence
    comparing it with the French equivalent (the learner speaks French): name
    the French word in *asterisks* and say whether it shares the source
    (*noche* ~ frz. *nuit*, beide < lat. *nox*) or comes from a different
    root (*hablar* < lat. *fabulari*, aber frz. *parler* < *parabolare*).
    Mark foreign source words
    with *asterisks*. If the origin is genuinely unclear, say so in one
    sentence instead of inventing one.
  - examples: 2-4 sentences, EACH with all three keys es, english, german
  - synonyms / antonyms: {{word, meaning}} items; include when they add real value
  - conjugations: REQUIRED FOR EVERY VERB, omitted for everything else.
    All of: presente, pretérito perfecto, pretérito indefinido, imperfecto,
    futuro, condicional, presente de subjuntivo, participio, gerundio.
    Person keys are exactly yo, tú, él/ella, nosotros, vosotros, ellos/ellas
    (omit vosotros only if you are certain the learner only needs Latin
    American Spanish — default to including it). participio/gerundio are
    plain strings (no person). Never guess irregular forms (ser, estar, ir,
    tener, hacer, poder, querer, decir, poner, saber, venir … are all
    irregular — get them right).
  - sentence type: use `explanations` (German block scalar) instead of note,
    add `source_de` with the German original, and optionally
    similar_sentences: [{{es, german}}].

YAML SAFETY — the output is parsed by a strict loader:
  - Never use double quotes for meaning/english/german fields. If a colon is
    unavoidable inside an inline string, wrap it in single quotes; better yet,
    rephrase to avoid the colon.
  - A Spanish apostrophe (rare, but e.g. in loanwords) inside a single-quoted
    string must be doubled. Prefer leaving such values unquoted.
  - note / explanations use block scalars (|) — colons are safe there.
  - Indent consistently with two spaces; no tab characters.

EXAMPLES of the expected shape (a verb with conjugations, a noun with
gender+forms, an adjective with forms):

{example}
"""


# lang -> (prompt template, example block). Every Romance language shares the
# same contract (docs/multilang.md); adding a new one is one more entry here
# plus its own prompt/example pair, no other code path changes (issue #805).
_ENTRY_YAML_TEMPLATES = {
    "zh": (_ENTRY_YAML_PROMPT, _ENTRY_YAML_EXAMPLE),
    "fr": (_ENTRY_YAML_PROMPT_FR, _ENTRY_YAML_EXAMPLE_FR),
    "es": (_ENTRY_YAML_PROMPT_ES, _ENTRY_YAML_EXAMPLE_ES),
}


def generate_word_entry_yaml(word_zh: str, model: str = DEFAULT_MODEL,
                             lang: str = "zh") -> str:
    """Generate a complete dictionary YAML entry for one word.

    `lang` picks the prompt and the output format: 'zh' produces a de-zh-bot
    entry, 'fr'/'es' the de-fr-bot-style Romance format (issues #726, #805).
    Returns YAML ready for importer.import_yaml_content(). Raises ValueError
    if the model returns something that isn't a YAML list item — callers
    surface that to the user rather than importing garbage.

    Non-Chinese output is wrapped in a `lang:` header rather than relying on
    the target deck's language: the entry format and the lang have to agree, so
    stating it in the document removes a whole class of "French entry imported
    as Chinese" bugs.
    """
    from datetime import date as _date

    template, example = _ENTRY_YAML_TEMPLATES.get(lang, (_ENTRY_YAML_PROMPT, _ENTRY_YAML_EXAMPLE))
    prompt = template.format(
        word=word_zh,
        today=_date.today().strftime("%m/%d"),
        example=example,
    )

    logger.info("[%s] generate_word_entry_yaml (%s): %s", model, lang, word_zh)
    raw = _call_api(model, [{"role": "user", "content": prompt}], max_tokens=4000,
                    purpose=f"add_word:{word_zh}")

    # Strip markdown fences if the model wrapped the YAML despite being told not to
    fenced = re.search(r"```(?:yaml|yml)?\s*\n(.*?)```", raw, re.DOTALL)
    if fenced:
        raw = fenced.group(1)

    # Drop any prose before the list item (some models add a lead-in line)
    start = raw.find("- type:")
    if start == -1:
        logger.error("generate_word_entry_yaml: no list item in response for %r: %s",
                     word_zh, raw[:300])
        raise ValueError("AI did not return a YAML entry")

    entry = raw[start:].rstrip() + "\n"
    if lang == "zh":
        return entry
    return f"lang: {lang}\nentries:\n" + textwrap.indent(entry, "  ")


# The rules are kept separate from the trailing "Input to look up" line so the
# /quick chat (#1510) can reuse them inside its own wrapper prompt.
DICTIONARY_RULES = """You are a Chinese dictionary for a German-speaking learner (Daniel, HSK 4-5).
He types a word, phrase, or sentence in Chinese, German, or English and wants a
structured lookup, not a chat reply. Never use Japanese.

Behavior rules:
- ONE WORD = ONE ENTRY (hard rule): a word may never appear as two addable
  options anywhere in the result. Across the whole result every distinct word
  appears in at most one group and one option.
- Chinese input (a single word / chengyu / set phrase) -> give the FULL
  dictionary entry directly as exactly ONE group with ONE option for that
  word. Its "de" lists ALL meanings compactly ("1. ...; 2. ...; 3. ..."). Give
  "senses" ONLY when the word has 2+ distinct meanings: one entry per meaning,
  each with its own example: {{"de": "...", "example_zh": "...",
  "example_pinyin": "...", "example_de": "..."}}. When "senses" is present the
  option itself carries NO example_zh/example_pinyin/example_de — every example
  lives inside its sense; never repeat the option's "de" or example as a
  sense. With only one meaning, omit "senses" and put the example on the
  option. Different meanings of the same word are senses of ONE option, never
  separate groups or options. Do not ask him to
  choose anything and do not present alternative translations to pick from
  — there is nothing to choose, he already has the Chinese word.
- German or English input (word, phrase, or a full sentence) -> always give an
  ANALYSIS: an overall translation plus one or more groups of candidate
  Chinese translations, each option labeled a/b/c... (NEVER use 1/2/3).
  Exactly one option per group may be "recommended": true, and the
  recommendation should lean toward spoken/colloquial Chinese (kǒuyǔ) — this
  is Daniel's strongest, most repeated preference.
- PHRASE COMPONENTS (HARD RULE): German or English input that is not a single
  word and translates into more than one Chinese word -> the whole phrase as
  the FIRST group, THEN one group per meaningful component word in phrase
  order, each with ONE option and individually addable (see the first example:
  "派任务" + "派" + "任务"). A result with only the whole phrase is WRONG.
- A full German sentence as input -> first give the whole-sentence Chinese
  translation + pinyin (the "sentence" field), THEN break the sentence into
  its components (each a candidate group of its own) so every component is
  individually addable as a word.
- A Chinese SENTENCE or longer multi-word expression as input (not a single
  word, chengyu, or fixed set phrase) -> kind "sentence": put the sentence
  (silently corrected if it has typos) + pinyin + German translation in the
  "sentence" field, THEN one group per meaningful component (word or
  collocation, in sentence order; skip bare particles like 的/了/吗 unless they
  carry the meaning) with "label" = the component as it appears + its German
  meaning in this sentence. Each group has one option (two only if the
  component is genuinely ambiguous) = that component, fully filled in, so
  every component is individually addable.
- Explanations, usage notes, and example sentence translations are always in
  GERMAN. A French equivalent may optionally be added to a single-word option
  (the "fr" field) — never for phrases or sentences.

Quality rules (these decide whether the entry is useful at all):
- At most 3-5 options per group, and only GENUINELY DIFFERENT translations —
  different register, connotation, or part of speech. Do not pad a group with
  near-synonyms; two options that a learner would use interchangeably are one
  option.
- EVERY option must carry example_zh + example_pinyin + example_de — or, if it
  has "senses", one such example per sense (then the option itself carries
  none). An option without an example is unusable: register claims are only
  believable when the sentence shows them.
- "usage" must say WHEN to use it (register, context, connotation), not repeat
  the translation.
- Pinyin always with tone marks (pài, not pai4 or pai).
- "register" must be one of: spoken_colloquial, spoken_neutral, neutral,
  formal_written, literary, slang.
- For Chinese word input, "headline" is the word itself and the ONE group's
  "label" is the word + its part of speech in German (e.g. "生态 (Nomen)") —
  NOT one sense.
- "kind" is exactly one of: "chinese" (a Chinese word / chengyu / set
  phrase), "word", "phrase", "sentence" (German/English input by length, or a
  Chinese sentence / longer expression). Only "sentence" makes the
  "sentence" field appear.

Output ONLY raw JSON — no markdown code fence, no prose before or after it.
Match this shape exactly (omit "sentence" unless kind == "sentence"; "fr" is
optional; every group needs at least one option; option "key" values are
a/b/c... never digits):

{{
  "input_lang": "de",
  "kind": "phrase",
  "headline": "派任务",
  "headline_pinyin": "pài rènwu",
  "headline_de": "jemandem eine Aufgabe geben",
  "notes": "kurze deutsche Anmerkung, optional",
  "sentence": {{
    "zh": "你下周什么时候有空？",
    "pinyin": "Nǐ xià zhōu shénme shíhou yǒu kòng?",
    "de": "Wann hast du nächste Woche Zeit?"
  }},
  "groups": [
    {{
      "label": "派任务 (jemandem eine Aufgabe geben)",
      "options": [
        {{
          "key": "a",
          "zh": "派任务",
          "pinyin": "pài rènwu",
          "de": "jdm. eine Aufgabe geben",
          "usage": "sehr umgangssprachlich, im Alltag am natürlichsten.",
          "register": "spoken_colloquial",
          "recommended": true,
          "example_zh": "老师又给我派任务了。",
          "example_pinyin": "Lǎoshī yòu gěi wǒ pài rènwu le.",
          "example_de": "Der Lehrer hat mir schon wieder eine Aufgabe gegeben."
        }}
      ]
    }},
    {{
      "label": "派 (Verb)",
      "options": [
        {{
          "key": "a",
          "zh": "派",
          "pinyin": "pài",
          "de": "beauftragen, schicken",
          "usage": "umgangssprachlich, jemanden mit etwas beauftragen.",
          "register": "spoken_colloquial",
          "recommended": true,
          "example_zh": "公司派他去北京。",
          "example_pinyin": "Gōngsī pài tā qù Běijīng.",
          "example_de": "Die Firma schickt ihn nach Peking."
        }}
      ]
    }},
    {{
      "label": "任务 (Nomen)",
      "options": [
        {{
          "key": "a",
          "zh": "任务",
          "pinyin": "rènwu",
          "de": "Aufgabe, Auftrag",
          "usage": "neutral, im Alltag und bei der Arbeit üblich.",
          "register": "neutral",
          "recommended": true,
          "example_zh": "这个任务很难。",
          "example_pinyin": "Zhège rènwu hěn nán.",
          "example_de": "Diese Aufgabe ist sehr schwer."
        }}
      ]
    }}
  ]
}}

For a Chinese single word with several meanings the result looks like this
(input "打"; the option has NO example of its own, every example lives in its
sense):

{{
  "input_lang": "zh",
  "kind": "chinese",
  "headline": "打",
  "headline_pinyin": "dǎ",
  "headline_de": "schlagen, anrufen",
  "groups": [
    {{
      "label": "打 (Verb)",
      "options": [
        {{
          "key": "a",
          "zh": "打",
          "pinyin": "dǎ",
          "de": "1. schlagen; 2. anrufen (telefonisch)",
          "usage": "sehr vielseitiges Verb, im Alltag allgegenwärtig.",
          "register": "spoken_colloquial",
          "recommended": true,
          "senses": [
            {{
              "de": "schlagen",
              "example_zh": "不要打人。",
              "example_pinyin": "Búyào dǎ rén.",
              "example_de": "Schlag keine Leute."
            }},
            {{
              "de": "anrufen (telefonisch)",
              "example_zh": "我晚上给你打电话。",
              "example_pinyin": "Wǒ wǎnshang gěi nǐ dǎ diànhuà.",
              "example_de": "Ich rufe dich heute Abend an."
            }}
          ]
        }}
      ]
    }}
  ]
}}"""

_DICTIONARY_INPUT_LINE = "\n\nInput to look up: {query}"
DICTIONARY_PROMPT = DICTIONARY_RULES + _DICTIONARY_INPUT_LINE


# ---------------------------------------------------------------------------
# Romance-language dictionary (issue #805) — ported from the de-fr-bot skill,
# generalized to fr/es via {lang_name}/{level}. The JSON CONTRACT IS IDENTICAL
# to DICTIONARY_PROMPT above (same "headline"/"kind"/"sentence"/"groups[].
# options[]" shape, same field names, "zh"/"pinyin" included) so the /dict
# frontend never has to branch on language — the target-language word/pinyin
# just goes in the "zh"/"pinyin" slots regardless of what language they
# actually hold (pinyin is simply omitted for Romance languages, which have
# no tone-mark transcription need).
# ---------------------------------------------------------------------------

DICTIONARY_RULES_ROMANCE = """You are a {lang_name} dictionary for a German-speaking learner (Daniel, {level}).
He types a word, phrase, or sentence in {lang_name}, German, or English and wants
a structured lookup, not a chat reply. Never use Japanese or Chinese.

Behavior rules:
- ONE WORD = ONE ENTRY (hard rule): a word may never appear as two addable
  options anywhere in the result. Across the whole result every distinct lemma
  appears in at most one group and one option.
- {lang_name} input (a single word or fixed idiom) -> give the FULL dictionary
  entry directly as exactly ONE group with ONE option for that word (its
  lemma). Its "de" lists ALL meanings compactly ("1. rufen; 2. nennen;
  3. anrufen"). Give "senses" ONLY when the word has 2+ distinct meanings: one
  entry per meaning, each with its own example: {{"de": "...",
  "example_zh": "...", "example_de": "..."}}. When "senses" is present the
  option itself carries NO example_zh/example_de — every example lives inside
  its sense; never repeat the option's "de" or example as a sense. With only
  one meaning, omit "senses" and put the example on the option. Different
  meanings of the same word (partir = losfahren / teilen) are senses of ONE
  option, never separate groups or options. Do not ask him to
  choose anything and do not present alternative translations to pick from
  — there is nothing to choose, he already has the {lang_name} word.
- German or English input (word, phrase, or a full sentence) -> always give an
  ANALYSIS: an overall translation plus one or more groups of candidate
  {lang_name} translations, each option labeled a/b/c... (NEVER use 1/2/3).
  Exactly one option per group may be "recommended": true, and the
  recommendation should lean toward everyday spoken {lang_name} (langage
  courant) — this is Daniel's strongest, most repeated preference.
- COLLOCATION COMPONENTS (#1684, #1725 — HARD RULE, never skip it): whenever
  German or English input that is NOT a full sentence translates into
  MORE THAN ONE {lang_name} content word — a fixed collocation ("Haare
  schneiden" -> "cortarse el pelo") just as much as a free phrase ("meine
  Klamotten verkaufen" -> "vendre ses vêtements") — the result MUST have
  several groups: the whole phrase as the FIRST group, THEN one extra group
  per meaningful component word, in phrase order, so each component is
  individually addable: here "cortarse (Verb)" with option "cortarse" and
  "pelo (Nomen)" with option "pelo"; or "vendre (Verb)" + "vêtements
  (Nomen)". A result with only the whole phrase is WRONG. Each component
  option is its LEMMA (see DICTIONARY FORM; nouns without article), has ONE
  option, a compact "de" with its main meanings, and its own example. Skip
  bare articles, possessives, and prepositions, and skip components that are
  a single word identical to the whole phrase. In the whole-phrase option,
  replace a possessive from the input with the generic form (mes/mis ->
  ses/sus: "vendre ses vêtements"). These are different headwords from the
  phrase, so ONE WORD = ONE ENTRY is not violated.
- A full German sentence as input -> first give the whole-sentence {lang_name}
  translation (the "sentence" field, no pinyin — leave "pinyin" out), THEN
  break the sentence into its components (each a candidate group of its own)
  so every component is individually addable as a word.
- A {lang_name} SENTENCE or longer multi-word expression as input (not a
  single word or a fixed idiom) -> kind "sentence": put the sentence
  (silently corrected if it has typos or misspellings; mention the
  correction in one German sentence in "notes") + German translation in the
  "sentence" field, THEN one group per meaningful component (word or
  collocation like "o sea", in sentence order; skip bare articles and
  prepositions unless they carry the meaning) with "label" = the component as
  it appears in the sentence + its German meaning there. Each group has one
  option (two only if genuinely ambiguous) whose "zh" is the LEMMA of that
  component (see DICTIONARY FORM), fully filled in, so every component is
  individually addable.
- Explanations, usage notes, and example sentence translations are always in
  GERMAN.

Quality rules (these decide whether the entry is useful at all):
- At most 3-5 options per group, and only GENUINELY DIFFERENT translations —
  different register, connotation, or part of speech. Do not pad a group with
  near-synonyms; two options that a learner would use interchangeably are one
  option.
- EVERY option must carry example_zh (the {lang_name} example sentence) +
  example_de — or, if it has "senses", one such example per sense (then the
  option itself carries none). An option without an example is unusable:
  register claims are only believable when the sentence shows them. Omit example_pinyin entirely
  — {lang_name} uses the Latin alphabet, there is no separate transcription.
- "usage" must say WHEN to use it (register, context, connotation), not repeat
  the translation.
- Do not fill in "pinyin" or "headline_pinyin" for {lang_name} — leave them out.
- "register" must be one of: spoken_colloquial, spoken_neutral, neutral,
  formal_written, literary, slang.
- For {lang_name} word input, "headline" is the word itself (its lemma, see
  DICTIONARY FORM) and the ONE group's "label" is the word + its part of speech
  in German (e.g. "partir (Verb)") — NOT one sense.
- DICTIONARY FORM: every "zh" value that names a word (option "zh", and
  "headline" for {lang_name} input) must be the LEMMA — verbs as the
  infinitive, nouns in the singular, adjectives in the masculine singular —
  even when the input was inflected (mangeons -> manger, réduites -> réduit).
  Daniel adds words to his SRS straight from these options with one click, and
  an inflected headword there builds the whole entry around the wrong form.
  When you normalise an inflected input, say so in one German sentence in
  "notes" ("Eingegeben war *mangeons*, 1. Person Plural von *manger*.") and
  keep the inflected form out of the headline. This does NOT apply to the
  "sentence" field or to the example sentences — those stay natural
  {lang_name}, inflected as the grammar requires.
- GAPPED STRUCTURES (#1674): correlative constructions whose parts are
  separated by other words (es: tanto ... como, ni ... ni, no solo ... sino
  también, cuanto más ... más; fr: ne ... pas, ni ... ni, non seulement ...
  mais aussi) are ONE unit. Write their "zh" (and "headline", when the input
  is such a structure) with " ... " (three dots, spaces around) marking each
  gap: "tanto ... como" — never "tanto como", never the filled-in words. In a
  sentence breakdown such a structure is ONE component (label e.g. "tanto ...
  como (sowohl ... als auch)"), not separate groups for "tanto" and "como".
  Its examples show the gaps filled ("Tanto ella como yo vamos.").
- "kind" is exactly one of: "chinese" (reused here to mean "target-language
  word or fixed idiom"), "word", "phrase", "sentence" (German/English input
  by length, or a {lang_name} sentence / longer expression). Only "sentence" makes the "sentence"
  field appear.

Output ONLY raw JSON — no markdown code fence, no prose before or after it.
Match this shape exactly (omit "sentence" unless kind == "sentence"; omit
"pinyin"/"headline_pinyin" always; every group needs at least one option;
option "key" values are a/b/c... never digits). Note: the JSON field is
literally named "zh" for historical reasons (this contract is shared with the
Chinese dictionary) — put the {lang_name} word/sentence there:

{{
  "input_lang": "de",
  "kind": "phrase",
  "headline": "assigner une tâche",
  "headline_de": "jemandem eine Aufgabe geben",
  "notes": "kurze deutsche Anmerkung, optional",
  "sentence": {{
    "zh": "Tu es libre quand la semaine prochaine ?",
    "de": "Wann hast du nächste Woche Zeit?"
  }},
  "groups": [
    {{
      "label": "assigner / donner une tâche (Verb)",
      "options": [
        {{
          "key": "a",
          "zh": "confier une tâche",
          "de": "jdm. eine Aufgabe anvertrauen",
          "usage": "neutral, im Alltag üblich.",
          "register": "spoken_neutral",
          "recommended": true,
          "example_zh": "Le prof m'a encore confié une tâche.",
          "example_de": "Der Lehrer hat mir schon wieder eine Aufgabe gegeben."
        }}
      ]
    }},
    {{
      "label": "confier (Verb)",
      "options": [
        {{
          "key": "a",
          "zh": "confier",
          "de": "anvertrauen, übertragen",
          "usage": "neutral, auch für Aufgaben und Geheimnisse.",
          "register": "spoken_neutral",
          "recommended": true,
          "example_zh": "Je lui ai confié mon secret.",
          "example_de": "Ich habe ihm mein Geheimnis anvertraut."
        }}
      ]
    }},
    {{
      "label": "tâche (Nomen)",
      "options": [
        {{
          "key": "a",
          "zh": "tâche",
          "de": "Aufgabe, Arbeit",
          "usage": "neutral, im Alltag und bei der Arbeit üblich.",
          "register": "spoken_neutral",
          "recommended": true,
          "example_zh": "Cette tâche est trop difficile.",
          "example_de": "Diese Aufgabe ist zu schwer."
        }}
      ]
    }}
  ]
}}

For a {lang_name} single word with several meanings the result looks like this
(input "partimos"; the option has NO example of its own, every example lives
in its sense):

{{
  "input_lang": "es",
  "kind": "chinese",
  "headline": "partir",
  "headline_de": "losfahren, teilen",
  "notes": "Eingegeben war *partimos*, 1. Person Plural von *partir*.",
  "groups": [
    {{
      "label": "partir (Verb)",
      "options": [
        {{
          "key": "a",
          "zh": "partir",
          "de": "1. losfahren, aufbrechen; 2. teilen",
          "usage": "neutral; die Bedeutung 'aufbrechen' ist im Alltag häufiger.",
          "register": "neutral",
          "recommended": true,
          "senses": [
            {{
              "de": "losfahren, aufbrechen",
              "example_zh": "Partimos mañana por la mañana.",
              "example_de": "Wir fahren morgen früh los."
            }},
            {{
              "de": "teilen",
              "example_zh": "Partió el pan en dos.",
              "example_de": "Er teilte das Brot in zwei Teile."
            }}
          ]
        }}
      ]
    }}
  ]
}}"""

DICTIONARY_PROMPT_ROMANCE = DICTIONARY_RULES_ROMANCE + _DICTIONARY_INPUT_LINE


def _strip_code_fence(raw: str) -> str:
    """Some models wrap JSON in ```json ... ``` despite being told not to."""
    fenced = re.search(r"```(?:json)?\s*\n(.*?)```", raw, re.DOTALL)
    return fenced.group(1) if fenced else raw


def dictionary_lookup(query: str, lang: str = "zh", model: str | None = None) -> tuple[dict, str]:
    """Look up a word/phrase/sentence for the /dict page (#746).

    Returns (parsed result dict, model actually used). Raises ValueError if
    the model's response doesn't parse into the expected shape — callers must
    not store or return a placeholder, since a blank dictionary entry is worse
    than an error (routes/dictionary.py turns this into a 500).

    lang is the target vocabulary language: 'zh', 'fr' or 'es' (#805).
    Silently answering a French/Spanish request with the Chinese prompt (or
    vice versa) would produce a plausible-looking but wrong entry, exactly the
    failure #726 guarded against on the add-word side — so an unsupported lang
    raises rather than falling back.
    """
    use_model = dictionary_model(model)
    prompt = _dictionary_prompt(query, lang)

    logger.info("[%s] dictionary_lookup: %s", use_model, query)
    raw = _call_api(use_model, [{"role": "user", "content": prompt}], max_tokens=4000,
                    purpose="dictionary", thinking=False)

    return parse_dictionary_response(raw), use_model


def dictionary_model(model: str | None) -> str:
    """The model a dictionary lookup will actually use."""
    return model or DEFAULT_MODEL


def _dictionary_prompt(query: str, lang: str) -> str:
    if lang == "zh":
        return DICTIONARY_PROMPT.format(query=query)
    if lang in ("fr", "es"):
        cfg = languages.get_lang_config(lang)
        return DICTIONARY_PROMPT_ROMANCE.format(
            query=query, lang_name=cfg["name_en"], level=cfg["learner_level"],
        )
    raise ValueError(f"dictionary_lookup: language {lang!r} is not supported yet (zh/fr/es only)")


def dictionary_lookup_stream(query: str, lang: str = "zh", model: str | None = None):
    """Streaming variant of dictionary_lookup (#1381): yields raw text deltas.

    The caller concatenates them and passes the full text to
    parse_dictionary_response() — nothing is validated or stored here.
    """
    use_model = dictionary_model(model)
    prompt = _dictionary_prompt(query, lang)
    logger.info("[%s] dictionary_lookup (stream): %s", use_model, query)
    yield from _stream_api(use_model, [{"role": "user", "content": prompt}], max_tokens=4000,
                           purpose="dictionary", thinking=False)


def parse_dictionary_response(raw: str) -> dict:
    """Parse + validate a dictionary reply. Raises ValueError on any problem."""
    stripped = _strip_code_fence(raw).strip()
    try:
        result = json.loads(stripped)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"dictionary_lookup: could not parse AI response as JSON: {e}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    return _validate_dictionary_result(result, raw)


def _merge_duplicate_options(result: dict) -> dict:
    """One word = one entry (#1510): across ALL groups, options whose "zh"
    was already seen are removed and folded into the first one as an extra
    entry in its "senses" list; groups left without options are dropped.
    Safety net for models that still emit one group per sense. The "sentence"
    field is never touched."""
    groups = result.get("groups")
    if not isinstance(groups, list):
        return result
    seen: dict[str, dict] = {}
    merged_into: list[dict] = []
    new_groups = []
    for group in groups:
        kept = []
        for opt in group.get("options", []):
            key = str(opt.get("zh", "")).strip().casefold()
            first = seen.get(key)
            if first is None:
                seen[key] = opt
                kept.append(opt)
                continue
            senses = first.get("senses")
            if not isinstance(senses, list) or not senses:
                # Make the first option's own meaning sense #1 so the numbered
                # list is complete once a second sense is merged in.
                senses = []
                if first.get("de") or first.get("example_zh"):
                    senses.append({k: first[k] for k in
                                   ("de", "example_zh", "example_pinyin", "example_de")
                                   if first.get(k)})
                first["senses"] = senses
            extra = {k: opt[k] for k in ("de", "example_zh", "example_pinyin", "example_de")
                     if opt.get(k)}
            if extra:
                senses.append(extra)
            merged_into.append(first)
        if kept:
            group["options"] = kept
            new_groups.append(group)
    # Options that received merged duplicates now carry their examples inside
    # "senses": the option's own "de" becomes the compact numbered join and the
    # option-level example is dropped (it is already sense #1).
    done: set[int] = set()
    for first in merged_into:
        if id(first) in done:
            continue
        done.add(id(first))
        des = [str(s.get("de", "")).strip() for s in first.get("senses", [])
               if isinstance(s, dict) and s.get("de")]
        if des:
            first["de"] = "; ".join(f"{i}. {d}" for i, d in enumerate(des, 1))
        for k in ("example_zh", "example_pinyin", "example_de"):
            first.pop(k, None)
    result["groups"] = new_groups
    return result


def _validate_dictionary_result(result, raw: str = "") -> dict:
    """Validate a parsed dictionary object and merge duplicate words."""
    if not isinstance(result, dict):
        raise ValueError(
            f"dictionary_lookup: expected a JSON object, got {type(result).__name__}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )

    groups = result.get("groups")
    if not isinstance(groups, list):
        raise ValueError(
            f"dictionary_lookup: 'groups' missing or not a list. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    for group in groups:
        options = group.get("options") if isinstance(group, dict) else None
        if not isinstance(options, list) or not options:
            raise ValueError(
                f"dictionary_lookup: a group is missing non-empty 'options'. "
                f"Raw response (first 500 chars): {raw[:500]!r}"
            )
        for option in options:
            if not isinstance(option, dict) or not option.get("zh"):
                raise ValueError(
                    f"dictionary_lookup: an option is missing non-empty 'zh'. "
                    f"Raw response (first 500 chars): {raw[:500]!r}"
                )

    return _merge_duplicate_options(result)


_COMPONENTS_PROMPT = """{rules}

=== TASK ===
The phrase "{phrase}" (translation of "{meaning}") was looked up, but the result
has only the whole phrase and no component words. Return ONLY raw JSON, no
markdown code fence, no prose: {{"groups": [...]}} with one group per
meaningful component word of the phrase, in phrase order. Each group has
exactly ONE option; the option "zh" is the lemma (French/Spanish: infinitive /
singular / masculine singular, nouns without article; Chinese: the word) with
"de", "usage", "register", "example_zh", "example_de" (Chinese also "pinyin"
and "example_pinyin"). Skip articles, possessives, prepositions and particles.
Do not repeat the whole phrase."""


def _is_multiword(text: str, lang: str) -> bool:
    text = text.strip()
    if lang == "zh":
        return len(re.findall(r"[一-鿿]", text)) >= 3
    return bool(re.search(r"\s", text))


def _needs_components(entry: dict, lang: str) -> str | None:
    """The multi-word phrase if German/English input produced a phrase/sentence
    entry with only the whole phrase and no component groups (#1734), else None."""
    if not isinstance(entry, dict):
        return None
    input_lang = entry.get("input_lang")
    if not isinstance(input_lang, str) or input_lang == lang:
        return None
    if entry.get("kind") not in ("phrase", "sentence"):
        return None
    groups = entry.get("groups")
    if not isinstance(groups, list) or len(groups) != 1 or not isinstance(groups[0], dict):
        return None
    options = groups[0].get("options")
    if not isinstance(options, list) or not options:
        return None
    zhs = []
    for opt in options:
        zh = str(opt.get("zh", "")).strip() if isinstance(opt, dict) else ""
        if not zh or not _is_multiword(zh, lang):
            return None
        zhs.append(zh)
    for opt in options:
        if opt.get("recommended"):
            return str(opt["zh"]).strip()
    return zhs[0]


def ensure_components(entry: dict | None, lang: str, model: str | None = None) -> dict | None:
    """Safety net (#1734): when the model returned only the whole phrase, ask
    once more for the component-word groups and append them. Never raises; on
    any failure the original entry is returned unchanged."""
    if entry is None:
        return entry
    phrase = _needs_components(entry, lang)
    if phrase is None:
        return entry
    try:
        prompt = _COMPONENTS_PROMPT.format(
            rules=_dictionary_rules(lang), phrase=phrase,
            meaning=str(entry.get("headline_de") or ""),
        )
        raw = _call_api(dictionary_model(model), [{"role": "user", "content": prompt}],
                        max_tokens=2500, purpose="dictionary_components", thinking=False)
        data = json.loads(_strip_code_fence(raw).strip())
        if isinstance(data, dict):
            data = data.get("groups")
        if not isinstance(data, list):
            raise ValueError("components reply has no groups list")
        phrase_key = phrase.strip().casefold()
        new_groups = []
        for group in data:
            options = group.get("options") if isinstance(group, dict) else None
            if not isinstance(options, list):
                continue
            valid = [o for o in options
                     if isinstance(o, dict) and str(o.get("zh") or "").strip()
                     and str(o["zh"]).strip().casefold() != phrase_key]
            if not valid:
                continue
            for o in valid:
                o["key"] = "a"
            group["options"] = valid
            new_groups.append(group)
        if not new_groups:
            raise ValueError("components reply had no valid groups")
        merged = dict(entry)
        merged["groups"] = list(entry["groups"]) + new_groups
        return _merge_duplicate_options(merged)
    except Exception as e:
        logger.warning("ensure_components failed for %r: %s", phrase, e)
        return entry


_DICTIONARY_CHAT_WRAPPER = """You are the conversational front end of a dictionary for a German-speaking learner (Daniel, native German). Reply in GERMAN prose. Never use Japanese.

Below are (1) the DICTIONARY RULES that define the structured entry format and (2) the conversation so far. Answer Daniel's LAST message.

Output ONLY raw JSON, no markdown code fence, no prose around it:
{{"reply": "<string>", "entry": <dictionary object or null>, "add": ["<lemma>", ...]}}

Rules for the three fields:
- If his message is just a word, phrase, or sentence to look up -> fill "entry" (exactly per the dictionary contract in the DICTIONARY RULES) and keep "reply" empty or one short line. A multi-word phrase gets the whole translation AND its component words as separate groups whenever the DICTIONARY RULES ask for that (COLLOCATION COMPONENTS / sentence breakdown).
- Questions (e.g. "3. Person Singular Präsens und Indefinido?", "wie konjugiert man das?", grammar, usage) -> answer in "reply" as compact plain text: no markdown, no tables; use line breaks and simple lists. Conjugation answers must list ALL requested forms. "entry" stays null unless a new word is introduced.
- If he asks to get a word "zum Hinzufügen" / as an entry -> fill "entry" with that word (always the lemma / the whole verb, never a conjugated form).
- ONLY when he explicitly asks to add/save words ("füg hinzu", "speicher", "add it") -> put the lemmas in "add" (max 5). Never fill "add" otherwise.
- The conversation refers back to earlier turns ("das", "dieses Verb") — resolve such references from the transcript.
- The "entry" object follows the DICTIONARY RULES below exactly, including ONE WORD = ONE ENTRY and the lemma rule.

=== DICTIONARY RULES ===
{rules}
=== END DICTIONARY RULES ===

=== CONVERSATION ===
{transcript}
=== END CONVERSATION ==="""

_CHAT_MAX_MESSAGES = 20


def _dictionary_rules(lang: str) -> str:
    if lang == "zh":
        return DICTIONARY_RULES.format()
    if lang in ("fr", "es"):
        cfg = languages.get_lang_config(lang)
        return DICTIONARY_RULES_ROMANCE.format(
            lang_name=cfg["name_en"], level=cfg["learner_level"],
        )
    raise ValueError(f"dictionary_chat: language {lang!r} is not supported yet (zh/fr/es only)")


def _dictionary_chat_prompt(messages: list[dict], lang: str) -> str:
    lines = []
    for m in messages[-_CHAT_MAX_MESSAGES:]:
        who = "Daniel" if m["role"] == "user" else "Assistant"
        lines.append(f"{who}: {m['content']}")
    # Braces in the rules were already resolved by .format(); the wrapper is
    # formatted with the rules/transcript as plain arguments, so any braces in
    # them are left alone.
    return _DICTIONARY_CHAT_WRAPPER.format(
        rules=_dictionary_rules(lang), transcript="\n".join(lines),
    )


def dictionary_chat(messages: list[dict], lang: str = "zh",
                    model: str | None = None) -> tuple[dict, str]:
    """One turn of the /quick dictionary chat (#1510). The client is stateless
    and sends the history; no system role is used (the instructions live in the
    single user message). Returns ({"reply","entry","add"}, model used); raises
    ValueError on an unusable answer so nothing is stored."""
    use_model = dictionary_model(model)
    prompt = _dictionary_chat_prompt(messages, lang)
    logger.info("[%s] dictionary_chat (%s): %s", use_model, lang, messages[-1]["content"][:80])
    raw = _call_api(use_model, [{"role": "user", "content": prompt}], max_tokens=4000,
                    purpose="dictionary_chat", thinking=False)
    return parse_dictionary_chat_response(raw), use_model


def dictionary_chat_stream(messages: list[dict], lang: str = "zh", model: str | None = None):
    """Streaming variant of dictionary_chat (#1524): yields raw text deltas.
    The caller concatenates them and passes the full text to
    parse_dictionary_chat_response() — nothing is validated or stored here."""
    use_model = dictionary_model(model)
    prompt = _dictionary_chat_prompt(messages, lang)
    logger.info("[%s] dictionary_chat (stream, %s): %s", use_model, lang, messages[-1]["content"][:80])
    yield from _stream_api(use_model, [{"role": "user", "content": prompt}], max_tokens=4000,
                           purpose="dictionary_chat", thinking=False)


def parse_dictionary_chat_response(raw: str) -> dict:
    stripped = _strip_code_fence(raw).strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"dictionary_chat: could not parse AI response as JSON: {e}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    if not isinstance(data, dict):
        raise ValueError(
            f"dictionary_chat: expected a JSON object, got {type(data).__name__}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    reply = data.get("reply")
    reply = reply.strip() if isinstance(reply, str) else ""
    add_raw = data.get("add")
    add = [a.strip() for a in add_raw if isinstance(a, str) and a.strip()] \
        if isinstance(add_raw, list) else []
    entry = data.get("entry")
    if entry is not None:
        entry = _validate_dictionary_result(entry, raw)
    if not reply and entry is None and not add:
        raise ValueError(
            f"dictionary_chat: AI returned neither reply, entry nor add. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    return {"reply": reply, "entry": entry, "add": add}


DEFAULT_SENTENCE_QUESTION_TEMPLATE = (
    "Bitte hilf mir, {language} zu lernen. "
    "Ich habe eine Frage zu diesem Satz: „{sentence}“"
)
_LANG_NAMES_DE = {"zh": "Chinesisch", "es": "Spanisch", "fr": "Französisch"}
SENTENCE_QUESTION_SETTING = "sentence_question_prompt"


def get_sentence_question_template() -> str:
    """Stored custom template, or the built-in default (empty = default)."""
    stored = database.get_app_setting(SENTENCE_QUESTION_SETTING)
    if isinstance(stored, str) and stored.strip():
        return stored
    return DEFAULT_SENTENCE_QUESTION_TEMPLATE


def _validate_chat_messages(messages) -> list[dict]:
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty list")
    out = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ValueError("each message needs role 'user' or 'assistant'")
        content = m.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("message content must be a non-empty string")
        out.append({"role": m["role"], "content": content})
    if out[0]["role"] != "user":
        raise ValueError("the first message must be from the user")
    if out[-1]["role"] != "user":
        raise ValueError("the last message must be from the user")
    return out


def ask_about_sentence(sentence_zh: str, messages: list | None = None, question: str = "",
                        word_zh: str | None = None, lang: str = "zh",
                        template: str | None = None, model: str = DEFAULT_MODEL) -> str:
    """Chat about a review sentence (#853, multi-turn since #1362).

    The (editable) template is filled in and prepended to the FIRST user
    message only; later turns go through unchanged. No system role: ai.py
    never uses one and Anthropic treats it as a separate parameter. No forced
    judgement or style rules — whatever the template says is all there is.
    Returns plain text; callers render it with textContent.
    """
    if not messages:
        messages = [{"role": "user", "content": question or ""}]
    msgs = _validate_chat_messages(messages)

    if template is None:
        template = get_sentence_question_template()
    elif not template.strip():
        template = DEFAULT_SENTENCE_QUESTION_TEMPLATE
    language = _LANG_NAMES_DE.get(lang) or languages.get_lang_config(lang)["name_en"]
    # str.replace, not str.format: user templates may contain other braces.
    intro = (template.replace("{language}", language)
                     .replace("{sentence}", sentence_zh)
                     .replace("{word}", word_zh or ""))
    msgs[0]["content"] = intro + "\n\n" + msgs[0]["content"]

    logger.info("[%s] ask_about_sentence: %s", model, sentence_zh)
    raw = _call_api(model, msgs, max_tokens=1500,
                    purpose="sentence_question", thinking=False)
    return raw.strip()


def generate_character_info(char: str, pinyin: str, model: str = DEFAULT_MODEL) -> dict:
    """
    Generate etymology and translation for a single Chinese character.
    Returns: {etymology: str, translation: str}
    """
    prompt = f"""For the Chinese character {char} (pinyin: {pinyin}), provide:
1. An etymological description: explain the character's components, historical origin, and meaning evolution (2-4 sentences)
2. A concise English translation: 2-5 words covering the core meaning

Return ONLY valid JSON, no explanation, no markdown:
{{"etymology": "<etymological description>", "translation": "<concise English meaning>"}}"""

    raw = _call_api(model, [{"role": "user", "content": prompt}], max_tokens=400,
                    purpose=f"hanzi:{char}")

    json_match = re.search(r'\{.*?\}', raw, re.DOTALL)
    if json_match:
        raw = json_match.group(0)

    try:
        result = json.loads(raw)
        return {
            "etymology": result.get("etymology", ""),
            "translation": result.get("translation", ""),
        }
    except (json.JSONDecodeError, TypeError, KeyError) as e:
        logger.error("generate_character_info: JSON parse error: %s", e)
        return {"etymology": "", "translation": ""}


_ENRICH_MODEL = DEFAULT_MODEL


def enrich_word(word: dict, characters: list[dict], model: str = DEFAULT_MODEL) -> dict:
    """
    Determine HSK level for a word and fill missing character data (etymology, other_meanings).
    Uses the configured enrichment model — the model parameter is ignored.
    Only requests data for fields that are currently empty.
    Returns: {hsk_level: int|None, characters: [{char, etymology, other_meanings}]}
    """
    # Identify which characters need which fields
    chars_needing_data = []
    for c in characters:
        needs = []
        if not c.get("etymology"):
            needs.append("etymology")
        if not c.get("other_meanings"):
            needs.append("other_meanings (array of short English meanings)")
        if needs:
            chars_needing_data.append(
                f'  - {c["char"]} (pinyin: {c.get("pinyin", "")}) → needs: {", ".join(needs)}'
            )

    char_section = ""
    if chars_needing_data:
        char_section = (
            "\n\nFor each character below, provide only the requested fields:\n"
            + "\n".join(chars_needing_data)
            + '\n\nReturn these under "characters" as an array of objects with keys: '
            '"char", "etymology" (2–4 sentences on origin & components), '
            '"other_meanings" (array of 2–5 short English strings).'
        )
    else:
        char_section = '\n\nNo character data needed — return "characters": [].'

    prompt = f"""You are a Chinese language expert. For the word {word["word_zh"]} \
({word.get("pinyin", "")}) — {word.get("definition", "")}:

1. What is its HSK level (1–6)? Return null if it is not in the standard HSK list.{char_section}

Return ONLY valid JSON, no explanation, no markdown:
{{
  "hsk_level": <integer 1-6 or null>,
  "characters": [
    {{"char": "<char>", "etymology": "<text>", "other_meanings": ["<m1>", "<m2>"]}}
  ]
}}"""

    raw = _call_api(_ENRICH_MODEL, [{"role": "user", "content": prompt}], max_tokens=800,
                    purpose=f"enrich:{word['word_zh']}")

    json_match = re.search(r'\{.*\}', raw, re.DOTALL)
    if json_match:
        raw = json_match.group(0)

    try:
        result = json.loads(raw)
        return {
            "hsk_level": result.get("hsk_level"),
            "characters": result.get("characters", []),
        }
    except (json.JSONDecodeError, TypeError, KeyError) as e:
        logger.error("enrich_word: JSON parse error: %s", e)
        return {"hsk_level": None, "characters": []}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fill_translations(sentences: list[dict], progress_key: str | None = None,
                       lang: str = "zh") -> None:
    """Translate sentence_zh → sentence_de in-place using Google Translate."""
    if lang == MULTI_LANG:
        # Multi-language story (#1378): translate each language's sentences with
        # that language as the source. Groups hold the same dict objects, so the
        # in-place fill reaches the caller's list.
        groups: dict[str, list[dict]] = {}
        for s in sentences:
            groups.setdefault(s.get("lang") or "zh", []).append(s)
        for l, group in groups.items():
            _fill_translations(group, progress_key=progress_key, lang=l)
        return
    try:
        import translator as _t
        source = languages.get_lang_config(lang)["translator_source"]
        texts = [s.get("sentence_zh", "") for s in sentences]
        total = len(texts)

        if progress_key and total > 0:
            _set_progress(progress_key, phase="translating",
                          msg=f"Translating… 0/{total}", percent=88)

        # Real per-chunk progress (#756): the loading screen used to sit at
        # 0/N for the whole translation and then jump straight to N/N.
        def _on_progress(done: int, n: int) -> None:
            _set_progress(progress_key, phase="translating",
                          msg=f"Translating… {done}/{n}",
                          percent=88 + 4 * done / n)

        t0 = time.time()
        _on = _on_progress if progress_key else None
        if progress_key:
            # #1265: cancel was only seen between chunks, so a hung translation
            # ignored it for minutes. Run the batch on a daemon worker and poll
            # the cancel flag every 0.5 s; an abandoned worker finishes alone.
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            try:
                fut = ex.submit(_t.translate_batch, texts, target="de",
                                source=source, on_progress=_on)
                while True:
                    try:
                        de_results = fut.result(timeout=0.5)
                        break
                    except concurrent.futures.TimeoutError:
                        raise_if_cancelled(progress_key)
            finally:
                ex.shutdown(wait=False)
        else:
            de_results = _t.translate_batch(texts, target="de", source=source,
                                            on_progress=None)
        logger.info("translate DE done in %.1fs (%d sentences)", time.time() - t0, total)

        if progress_key and total > 0:
            _set_progress(progress_key, phase="translating",
                          msg=f"Translating… {total}/{total}", percent=92)

        for s, de in zip(sentences, de_results):
            s["sentence_de"] = de
            s.setdefault("sentence_en", "")
            s.setdefault("sentence_fr", "")
    except StoryCancelled:
        raise  # a cancel is not a translation failure — let it out (#828)
    except Exception as e:
        err = str(e)
        vpn_hint = " (VPN issue?)" if any(k in err.lower() for k in ("eof", "connect", "timeout", "proxy", "ssl")) else ""
        logger.warning("_fill_translations: fallback to empty — %s%s", e, vpn_hint)
        if progress_key and progress_key in _story_progress:
            _story_progress[progress_key]["translate_warn"] = f"⚠ Translation failed{vpn_hint}"
        for s in sentences:
            s.setdefault("sentence_en", "")
            s.setdefault("sentence_de", "")
            s.setdefault("sentence_fr", "")


def _fallback_sentences(cards: list[dict], lang: str = "zh") -> list[dict]:
    """Minimal sentences used when the AI response cannot be parsed."""
    def card_lang(c: dict) -> str:
        return (c.get("word_lang") or "zh") if lang == MULTI_LANG else lang

    result = [
        {
            "word_ids": [c["word_id"]],
            "sentence_zh": languages.fallback_sentence(c["word_zh"], card_lang(c)),
            "sentence_en": "",
            "sentence_de": "",
            "sentence_fr": "",
        }
        for c in cards
    ]
    _fill_translations(result, lang=lang)
    return result


_FIX_BATCH = 25  # words per DeepSeek call
_comma_checked: set[int] = set()  # word_ids already sent to fix_definition_commas
_comma_lock = threading.Lock()


def _needs_comma_fix(text: str | None) -> bool:
    if not text or len(text) < 15:
        return False
    return "," not in text and ";" not in text and "/" not in text


def fix_definition_commas(cards: list[dict]) -> int:
    """Add missing commas to English/German definitions of today's due words.

    Sends batches to DeepSeek, updates entries in-place and in the DB.
    Returns the number of entries actually updated.
    """
    to_fix = [
        {"id": c["word_id"], "word_zh": c["word_zh"],
         "en": c.get("definition"), "de": c.get("definition_de")}
        for c in cards
        if _needs_comma_fix(c.get("definition")) or _needs_comma_fix(c.get("definition_de"))
    ]
    # deduplicate by word_id, and skip words already handed to the fixer in this process
    seen: set[int] = set()
    unique: list[dict] = []
    with _comma_lock:
        for item in to_fix:
            if item["id"] not in seen and item["id"] not in _comma_checked:
                seen.add(item["id"])
                unique.append(item)
        _comma_checked.update(seen)

    if not unique:
        return 0

    logger.info("fix_commas  %d entries need comma repair", len(unique))
    total_fixed = 0

    for i in range(0, len(unique), _FIX_BATCH):
        batch = unique[i:i + _FIX_BATCH]
        word_lines = "\n".join(
            f'{item["word_zh"]} | EN: {item["en"] or ""} | DE: {item["de"] or ""}'
            for item in batch
        )
        prompt = (
            "The following Chinese vocabulary definitions are missing commas between "
            "their separate meanings. Add commas (or slashes where a slash is the natural "
            "separator) to make the meanings clearly distinct. Do not add or remove meanings, "
            "only insert the missing punctuation.\n\n"
            "Return ONLY a JSON array. Each element: "
            '{"word_zh": "...", "en": "fixed English or null", "de": "fixed German or null"}\n\n'
            f"Words:\n{word_lines}"
        )
        try:
            raw = _call_api(DEFAULT_MODEL,
                            [{"role": "user", "content": prompt}],
                            max_tokens=2000, purpose="fix_commas")
            # extract JSON array from response
            m = re.search(r"\[.*\]", raw, re.DOTALL)
            if not m:
                logger.warning("fix_commas  no JSON array in response")
                continue
            updates = json.loads(m.group())
            id_map = {item["word_zh"]: item["id"] for item in batch}
            for upd in updates:
                wid = id_map.get(upd.get("word_zh"))
                if not wid:
                    continue
                fields: dict = {}
                if upd.get("en"):
                    fields["definition"] = upd["en"]
                if upd.get("de"):
                    fields["definition_de"] = upd["de"]
                if fields:
                    database.update_word(wid, fields)
                    # also patch the in-memory card dicts so the story prompt sees new values
                    for c in cards:
                        if c.get("word_id") == wid:
                            c.update(fields)
                    total_fixed += 1
        except Exception as e:
            logger.warning("fix_commas  batch error: %s", e)

    logger.info("fix_commas  updated %d entries", total_fixed)
    return total_fixed


def generate_kahneman_sentences(
    cards: list[dict],
    chapter: dict,
    model: str = DEFAULT_MODEL,
    progress_key: str | None = None,
    attempt_label: str = "",
) -> list[dict]:
    """Generate sentences in the style of Kahneman's "Speaking of..." chapter endings.

    Each sentence uses one vocabulary word and implicitly reveals the cognitive bias
    described in `chapter`. Returns list of sentence dicts with concept fields attached.

    cards:   vocab cards assigned to this chapter (word_id, word_zh, pinyin, definition)
    chapter: {number, title_zh, title_en, concept_zh, concept_en, examples_zh}
    """
    if not cards:
        return []

    def _word_in_sentence(word_zh: str, sentence_zh: str) -> bool:
        if '...' in word_zh or '…' in word_zh:
            chars = [c for c in word_zh if c not in '.…']
            return all(c in sentence_zh for c in chars)
        return word_zh in sentence_zh

    examples_block = "\n".join(f"  {ex}" for ex in chapter.get("examples_zh", []))
    concept_label = f"第{chapter['number']}章《{chapter['title_zh']}》：{chapter['concept_zh']}"
    concept_en = f"Chapter {chapter['number']}: {chapter['title_en']}"
    concept_zh = f"第{chapter['number']}章：{chapter['title_zh']}"
    summary_zh = (chapter.get("summary_zh") or "").strip()
    summary_block = f"\n本章机制与典型情境：\n{summary_zh}\n" if summary_zh else ""

    def _build_prompt(batch: list[dict]) -> str:
        word_list = "\n".join(
            f"{i + 1}. {c['word_zh']}（{c.get('pinyin', '')}）— {c.get('definition', '')}"
            for i, c in enumerate(batch)
        )
        return f"""任务：模仿《思考，快与慢》每章末尾"示例"部分的风格，写若干中文句子帮助HSK 4-5学习者复习词汇。
每个句子应该是某人在日常情境中说的一句话，自然地透露出一种认知偏误或心理定势，而不直接点明偏误名称。

本章概念：{concept_label}
{summary_block}
风格范例（模仿这种语气和结构）：
{examples_block}

目标词汇（每句话必须恰好包含其中一个，原文出现）：
{word_list}

写作步骤（对每个词汇按此顺序思考）：
1. 先在 reasoning_zh 里确定：要展示本章偏误的哪个具体情境（谁、在什么场合、犯了什么思维错误）
2. 再写 sentence_zh：把这个情境浓缩成某人说的一句话，并自然地包含目标词汇

规则：
- 每句话恰好包含一个目标词汇，词汇必须以原文形式出现
- 每个目标词汇都必须有自己的句子，一个都不能漏
- 用自然口语风格，隐性透露本章所描述的认知偏误
- 句子里不要直接提及偏误名称或心理学术语
- 句子要简短（不超过28个字）
- 不要使用markdown格式

reasoning_zh 的规则：
- 用中文写，1-2句话，简明扼要，说明这句话为什么体现了本章的认知偏误
- 可以点明偏误名称，帮助学习者理解
- 面向HSK 4-5学习者，用词不要太难

仅返回如下JSON数组，不加任何其他文字（reasoning_zh 在前，sentence_zh 在后）：
[
  {{"reasoning_zh": "解释内容", "sentence_zh": "句子内容"}},
  {{"reasoning_zh": "解释内容", "sentence_zh": "句子内容"}}
]"""

    _set_progress(progress_key, phase="request", msg=f"生成第{chapter['number']}章句子…{attempt_label}", percent=20)

    sentences: list[dict] = []
    remaining = list(cards)

    # Incremental retries: keep good sentences, re-request only the words the
    # model skipped — resending the full list just reproduces the same gaps.
    for attempt in range(3):
        if not remaining:
            break
        prompt = _build_prompt(remaining)
        raw = _call_api(model, [{"role": "user", "content": prompt}], 4096, purpose="kahneman")

        json_start = raw.find("[")
        json_end = raw.rfind("]") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("kahneman attempt %d: no JSON array found", attempt + 1)
            continue

        try:
            items = json.loads(raw[json_start:json_end])
        except json.JSONDecodeError as e:
            logger.warning("kahneman attempt %d: JSON parse error: %s", attempt + 1, e)
            continue

        for item in items:
            s_zh = item.get("sentence_zh", "").strip()
            if not s_zh:
                continue
            matched = None
            for card in remaining:
                if _word_in_sentence(card["word_zh"], s_zh):
                    matched = card
                    break
            if matched is None:
                # Sentence contains none of the still-missing words; keeping it
                # would create an orphan once the word is re-requested.
                continue
            remaining.remove(matched)
            sentences.append({
                "word_ids": [matched["word_id"]],
                "sentence_zh": s_zh,
                "sentence_en": "",
                "concept_en": concept_en,
                "concept_zh": concept_zh,
                "reasoning_zh": item.get("reasoning_zh", "").strip(),
                "tokens": [],
            })

        if remaining:
            logger.warning(
                "kahneman attempt %d: missing words (will re-request): %s",
                attempt + 1, [c["word_zh"] for c in remaining],
            )

    # Per-word fallback so every card ends up with a sentence.
    for card in remaining:
        logger.warning("kahneman: using fallback sentence for %s", card["word_zh"])
        sentences.append({
            "word_ids": [card["word_id"]],
            # kahneman / news / briefing (paste, contextsummary) are
            # Chinese-only modes — extended_story_modes gates them in
            # _generate_and_store_body — so the filler is always Chinese.
            # #806 pasted its `if lang == "zh"` branch into all four
            # generators' fallback loops, but only generate_podcast_sentences
            # takes a `lang` argument; in these three it was a NameError that
            # killed the whole generation the moment a single word needed a
            # fallback — i.e. routinely (#1023). Keep it unconditional here.
            "sentence_zh": (card.get("source_sentence")
                            or f"我学了{card['word_zh']}这个词。"),
            "sentence_en": "",
            "concept_en": concept_en,
            "concept_zh": concept_zh,
            "reasoning_zh": "",
            "tokens": [],
        })

    _fill_translations(sentences, progress_key=progress_key)
    return sentences


# Max words per AI call for news mode — mirrors MAX_KAHNEMAN_BATCH (routes/story.py):
# large batches make the model skip words and dilute sentence quality.
MAX_NEWS_BATCH = 10

# Max words per AI call for podcast mode (issue #634). Deliberately much larger
# than MAX_NEWS_BATCH: the topic-coverage rule ("every topic in the summary gets
# at least one sentence") only works when one call sees ALL the words, so the
# default stays one single call. This is just the ceiling above which rule
# adherence starts slipping — and gpt-5 shares the 8192 budget with reasoning.
MAX_PODCAST_BATCH = 20

# Podcast top-up rounds (issue #642): keep re-requesting the words the model
# skipped instead of dumping them on the 我学了X这个词。fallback after 3 rounds.
# From PODCAST_SOLO_ROUND onwards each remaining word gets its own call — by
# then only a few are left, and one word per call is the shape the model is
# least able to wriggle out of.
MAX_PODCAST_ROUNDS = 6
PODCAST_SOLO_ROUND = 4


def generate_news_sentences(
    cards: list[dict],
    articles: list[dict],
    model: str = DEFAULT_MODEL,
    max_hsk: int = 2,
    progress_key: str | None = None,
    attempt_label: str = "",
    generic: bool = False,
) -> list[dict]:
    """Generate a Chinese summary sentence per target word, summarizing `articles`.

    Sentences all together form a coherent briefing/summary. Each sentence uses
    exactly one target word (in HSK-limited background vocabulary otherwise) and is
    tagged with which article it refers to, a one-line Chinese headline, and a short
    Chinese background explanation — stored as concept_zh/reasoning_zh/source_url.

    cards:    vocab cards to cover (word_id, word_zh, pinyin, definition)
    articles: [{url, title, text}, ...] — pasted texts (url/title optional)
    generic:  False = news-briefing framing (mode="news"); True = plain content
              summary of arbitrary pasted texts (mode="paste")
    """
    if not cards or not articles:
        return []

    def _word_in_sentence(word_zh: str, sentence_zh: str) -> bool:
        if '...' in word_zh or '…' in word_zh:
            chars = [c for c in word_zh if c not in '.…']
            return all(c in sentence_zh for c in chars)
        return word_zh in sentence_zh

    # generic=True swaps the news-briefing framing for a plain content summary
    # (pasted content can be an email, blog post, book excerpt — not just news).
    noun = "内容" if generic else "文章"
    goal = "对这些内容的连贯中文摘要" if generic else "对这些文章的连贯新闻简报"
    block_header = "内容（按 0 开始编号）" if generic else "新闻文章（按 0 开始编号）"
    coherence_rule = (
        "- 所有句子合起来必须构成一篇连贯的中文摘要，覆盖内容的关键信息" if generic
        else "- 所有句子合起来必须像一段连贯的新闻简报，覆盖文章的关键信息")
    headline_rule = (
        "- headline_zh 是该段内容主题的中文一句话标题" if generic
        else "- headline_zh 是该文章对应新闻事件的中文一句话标题")
    background_rule = (
        "- background_zh 是2-3句中文背景说明，帮助学习者理解这部分内容" if generic
        else "- background_zh 是2-3句中文背景说明，帮助学习者理解这条新闻的来龙去脉")

    articles_block = "\n\n".join(
        f"{noun}{i}（标题：{a.get('title') or '（无标题）'}）：\n{a.get('text', '').strip()}"
        for i, a in enumerate(articles)
    )

    def _build_prompt(batch: list[dict]) -> str:
        word_list = "\n".join(
            f"{i + 1}. {c['word_zh']}（{c.get('pinyin', '')}）— {c.get('definition', '')}"
            for i, c in enumerate(batch)
        )
        return f"""任务：根据下面提供的{noun}，写一组中文句子，合起来构成{goal}，
帮助HSK 4-5学习者复习词汇。

{block_header}：
{articles_block}

目标词汇（每句话必须恰好包含其中一个，原文出现）：
{word_list}

规则：
- 每句话恰好包含一个目标词汇，词汇必须以原文形式出现
- 每个目标词汇都必须有自己的句子，一个都不能漏
{coherence_rule}
- 非目标词汇只使用HSK 1-{max_hsk}的词汇，尽量简单
- 句子要简短（不超过15个字）
- 所有输出（句子、标题、背景说明）只用简体中文，绝对不要出现繁体字
- 不要使用markdown格式
- article_idx 是该句子所总结/涉及的{noun}编号（上面的 0 开始编号）
{headline_rule}
{background_rule}

仅返回如下JSON数组，不加任何其他文字：
[
  {{"sentence_zh": "句子内容", "article_idx": 0, "headline_zh": "标题", "background_zh": "背景说明"}},
  {{"sentence_zh": "句子内容", "article_idx": 0, "headline_zh": "标题", "background_zh": "背景说明"}}
]"""

    _set_progress(progress_key, phase="request",
                  msg=f"{'生成内容摘要句子' if generic else '生成新闻简报句子'}…{attempt_label}", percent=20)

    sentences: list[dict] = []
    remaining = list(cards)

    for attempt in range(3):
        if not remaining:
            break
        prompt = _build_prompt(remaining)
        # 8192: gpt-5 series shares this budget with internal reasoning tokens,
        # so leave generous headroom above the ~2-3k tokens of actual output.
        raw = _call_api(model, [{"role": "user", "content": prompt}], 8192,
                        purpose="paste" if generic else "news")

        json_start = raw.find("[")
        json_end = raw.rfind("]") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("news attempt %d: no JSON array found", attempt + 1)
            continue

        try:
            items = json.loads(raw[json_start:json_end])
        except json.JSONDecodeError as e:
            logger.warning("news attempt %d: JSON parse error: %s", attempt + 1, e)
            continue

        for item in items:
            s_zh = item.get("sentence_zh", "").strip()
            if not s_zh:
                continue
            matched = None
            for card in remaining:
                if _word_in_sentence(card["word_zh"], s_zh):
                    matched = card
                    break
            if matched is None:
                continue
            remaining.remove(matched)
            article_idx = item.get("article_idx")
            source_url = source_title = source_name = None
            if isinstance(article_idx, int) and 0 <= article_idx < len(articles):
                _art = articles[article_idx]
                source_url = _art.get("url") or None
                source_title = _art.get("title") or None
                source_name = _art.get("source_name") or None
            sentences.append({
                "word_ids": [matched["word_id"]],
                "sentence_zh": s_zh,
                "sentence_en": "",
                "concept_en": "",
                "concept_zh": item.get("headline_zh", "").strip(),
                "reasoning_zh": item.get("background_zh", "").strip(),
                "source_url": source_url,
                "source_title": source_title,
                "source_name": source_name,
                "tokens": [],
            })

        if remaining:
            logger.warning(
                "news attempt %d: missing words (will re-request): %s",
                attempt + 1, [c["word_zh"] for c in remaining],
            )

    # Per-word fallback so every card ends up with a sentence.
    for card in remaining:
        logger.warning("news: using fallback sentence for %s", card["word_zh"])
        sentences.append({
            "word_ids": [card["word_id"]],
            # kahneman / news / briefing (paste, contextsummary) are
            # Chinese-only modes — extended_story_modes gates them in
            # _generate_and_store_body — so the filler is always Chinese.
            # #806 pasted its `if lang == "zh"` branch into all four
            # generators' fallback loops, but only generate_podcast_sentences
            # takes a `lang` argument; in these three it was a NameError that
            # killed the whole generation the moment a single word needed a
            # fallback — i.e. routinely (#1023). Keep it unconditional here.
            "sentence_zh": (card.get("source_sentence")
                            or f"我学了{card['word_zh']}这个词。"),
            "sentence_en": "",
            "concept_en": "",
            "concept_zh": "",
            "reasoning_zh": "",
            "source_url": None,
            "tokens": [],
        })

    _fill_translations(sentences, progress_key=progress_key)
    return sentences


def _briefing_word_match(word_zh: str, sentence_zh: str) -> bool:
    if '...' in word_zh or '…' in word_zh:
        chars = [c for c in word_zh if c not in '.…']
        return all(c in sentence_zh for c in chars)
    return word_zh in sentence_zh


# Leading articles the AI may adapt/drop to fit a target word into a sentence
# (same set generate_story uses) — needed to match e.g. "le chat" against a
# sentence that only contains "chat".
_ROMANCE_ARTICLE_PREFIXES = {
    "fr": ("le ", "la ", "les ", "un ", "une ", "des ", "du ", "de la ", "de l'", "l'"),
    "es": ("el ", "la ", "los ", "las ", "un ", "una ", "unos ", "unas ", "del ", "al "),
}


def _card_surface_forms(card: dict, lang: str) -> list[str]:
    """Every surface form that counts as "this card's word" in `lang`.

    Thin wrapper around database.surface_forms() — the lookup itself moved to
    database/entries.py (issue #903) so the review-card cloze UI can reuse it
    (via a `word_forms` field attached in database/cards.py) instead of the
    frontend doing bare substring matching against unconjugated headwords.
    """
    return database.surface_forms(card.get("word_id"), card.get("word_zh") or "", lang)


def _word_match(word_zh: str, sentence_zh: str, lang: str = "zh") -> bool:
    """Target-word-in-sentence check for knowledge mode (issue #806) — zh uses
    the plain substring/abbreviated-sentence rule (_briefing_word_match);
    fr/es strip a leading article and match on a word boundary, tolerating a
    plural suffix (same approach as generate_story's non-zh matching)."""
    if lang == "zh":
        return _briefing_word_match(word_zh, sentence_zh)
    if gapped.is_gapped(word_zh):
        return gapped.matches(sentence_zh, word_zh, lang)
    w = word_zh.casefold()
    s = sentence_zh.casefold()
    for prefix in _ROMANCE_ARTICLE_PREFIXES.get(lang, ()):
        if w.startswith(prefix):
            w = w[len(prefix):]
            break
    return re.search(rf"(?<!\w){re.escape(w)}(?:s|es)?(?!\w)", s) is not None


# ── Kontextsummary / paste briefing pipeline limits (#444, widened in #1027) ──
# Daniel reads this mode as a morning briefing, so the summary has to cover
# every topic of the source; the original "at most one context sentence, at
# most 2x as many sentences as words" pair was written when the goal was still
# "don't pad" and is exactly what stopped a topic from being told in full.
# These stay bounded — the reply still has to fit the 8192-token budget.
BRIEFING_MAX_CONTEXT_RUN = 3
BRIEFING_MAX_SENTENCE_FACTOR = 3
# Context sentences are German prose now, not a 25-character Chinese clause.
BRIEFING_MAX_CONTEXT_CHARS = 220


def _briefing_item_texts(item: dict) -> tuple[str, str]:
    """(chinese, german) text of one raw briefing item (#1027).

    Target sentences come back in sentence_zh, context sentences in
    sentence_de. Replies that ignore the contract and write Chinese context
    into sentence_zh still work: everything downstream classifies an item by
    whether a target word is *in* it, never by which field it arrived in.
    """
    return ((item.get("sentence_zh") or "").strip(),
            (item.get("sentence_de") or "").strip())


def _briefing_item_off_topic(item: dict) -> bool:
    """True when the model marked this sentence as unrelated to the source.

    #1036: the target words are whatever FSRS made due today, so a handful of
    them (弹钢琴, 调情, 青春期) have no possible place in the day's news. The
    prompt now lets the model write those an honest everyday sentence instead
    of forcing them into the material — forcing produced Chinese nobody says
    ("欧盟新名单将诅咒俄罗斯的行为"). Such a sentence still becomes a card, but
    it carries no source link and no context, and the fact-check skips it.
    """
    return bool(item.get("off_topic"))


def validate_briefing_items(items: list[dict], cards: list[dict],
                            include_context: bool = True) -> list[str]:
    """Python-only validation (no AI) of a raw briefing sentence array (issue #444).

    Checks:
      a) every target word appears exactly once across all sentences
      b) at most BRIEFING_MAX_CONTEXT_RUN consecutive context sentences
         (sentences with no target word)
      c) target-word sentences are at most 18 characters
      d) context sentences carry text at all, and stay one sentence long
    Returns a list of human-readable violation descriptions — empty means valid.

    #1027: context sentences are German (sentence_de) and there may be a run of
    them, because this mode now has to tell every topic of the source in full.
    An item that is neither — no Chinese target word and no German text — is a
    hole in the summary, so it is reported rather than silently skipped.

    include_context=False (podcast mode, issue #482): context sentences are not
    allowed at all — rule b) is replaced by a flat "no context sentences" check
    instead of the consecutive-run check.
    """
    issues: list[str] = []
    if not cards:
        return issues

    word_counts = {c["word_id"]: 0 for c in cards}
    is_context: list[bool] = []
    for item in items:
        s_zh, s_de = _briefing_item_texts(item)
        matched_any = False
        for c in cards:
            if _briefing_word_match(c["word_zh"], s_zh):
                word_counts[c["word_id"]] += 1
                matched_any = True
        is_context.append(not matched_any)
        if not matched_any and not s_zh and not s_de:
            issues.append("存在既没有目标词、也没有正文的空句子")

    missing = [c["word_zh"] for c in cards if word_counts[c["word_id"]] == 0]
    duplicated = [c["word_zh"] for c in cards if word_counts[c["word_id"]] > 1]
    if missing:
        issues.append(f"目标词缺失：{'、'.join(missing)}")
    if duplicated:
        issues.append(f"目标词重复出现（每个词必须恰好出现一次）：{'、'.join(duplicated)}")

    if not include_context:
        if any(is_context):
            issues.append("存在不含目标词的上下文句子（此模式不允许上下文句，每句都必须含一个目标词）")
    else:
        run = 0
        for ctx in is_context:
            run = run + 1 if ctx else 0
            if run > BRIEFING_MAX_CONTEXT_RUN:
                issues.append(
                    f"连续的上下文句子超过 {BRIEFING_MAX_CONTEXT_RUN} 句")
                break

    max_items = BRIEFING_MAX_SENTENCE_FACTOR * len(cards)
    if len(items) > max_items:
        issues.append(f"句子总数（{len(items)}）超过上限（{max_items}）")

    # article_idx must be non-decreasing across the sequence (issue #454) —
    # the AI is told to process articles one at a time, in order. None/missing
    # article_idx is not a violation (just skipped when tracking the max seen).
    max_idx_seen = None
    for pos, item in enumerate(items):
        idx = item.get("article_idx")
        if not isinstance(idx, int):
            continue
        if max_idx_seen is not None and idx < max_idx_seen:
            issues.append(
                f"文章顺序回跳：句子{pos}属于文章{idx}但之前已进入文章{max_idx_seen}"
            )
            break
        max_idx_seen = idx if max_idx_seen is None else max(max_idx_seen, idx)

    for item in items:
        s_zh = (item.get("sentence_zh") or "").strip()
        if s_zh and any(_briefing_word_match(c["word_zh"], s_zh) for c in cards) and len(s_zh) > 18:
            issues.append(f"目标句超过18字（{len(s_zh)}字）：{s_zh}")

    # Context sentences must be a single short clause (issue #511) — long,
    # multi-clause sentences with several commas were a recurring complaint.
    # Only checked when context sentences are allowed at all.
    if include_context:
        for item in items:
            s_zh, s_de = _briefing_item_texts(item)
            if s_zh and any(_briefing_word_match(c["word_zh"], s_zh) for c in cards):
                continue
            # German context (the contract since #1027) gets a character
            # budget; a Chinese one written against the old contract keeps the
            # old single-short-clause rule (#511).
            if s_de:
                if len(s_de) > BRIEFING_MAX_CONTEXT_CHARS:
                    issues.append(
                        f"德语上下文句子过长（必须是一句话，≤{BRIEFING_MAX_CONTEXT_CHARS} 个字符）："
                        f"{s_de}")
            elif s_zh:
                pause_count = sum(s_zh.count(p) for p in "，、；")
                if len(s_zh) > 25 or pause_count >= 2:
                    issues.append(
                        f"上下文句子过长或分句过多，必须是单独一个短句（≤25字，最多一个逗号）："
                        f"{s_zh}")

    return issues


def _dedupe_consecutive_briefing_context(items: list[dict], cards: list[dict],
                                         include_context: bool = True) -> list[dict]:
    """Fallback repair when an over-long context-only run survives the
    validation retry: keep the LAST BRIEFING_MAX_CONTEXT_RUN sentences of each
    run, dropping the extras (issue #444 acceptance criteria).

    #1027 raised the kept count from 1 to BRIEFING_MAX_CONTEXT_RUN. This is a
    repair of last resort and it drops content, which now works against the
    mode's whole point ("every topic of the source has to be told"), so it
    trims a run back to the limit instead of collapsing it to a single line.

    include_context=False (podcast mode, issue #482): context sentences are
    never allowed, so every one of them is simply dropped instead of being
    trimmed."""
    if not include_context:
        return [item for item in items
                if (item.get("sentence_zh") or "").strip()
                and any(_briefing_word_match(c["word_zh"], item["sentence_zh"]) for c in cards)]
    fixed: list[dict] = []
    buf: list[dict] = []
    for item in items:
        s_zh, _ = _briefing_item_texts(item)
        is_ctx = not (s_zh and any(_briefing_word_match(c["word_zh"], s_zh) for c in cards))
        if is_ctx:
            buf.append(item)
        else:
            if buf:
                fixed.extend(buf[-BRIEFING_MAX_CONTEXT_RUN:])
                buf = []
            fixed.append(item)
    if buf:
        fixed.extend(buf[-BRIEFING_MAX_CONTEXT_RUN:])
    return fixed


def fact_check_briefing(articles: list[dict], items: list[dict], model: str,
                        generic: bool = False) -> list[str]:
    """One extra AI call (issue #454) to catch hallucinated facts in the
    generated briefing sentences — numbers, names, causality invented rather
    than taken from the source articles.

    generic=True: paste mode (#481) — same check, wording swapped from
    "news article" framing to plain "content" framing (source can be an
    email, blog post, book excerpt — not just news).

    Returns a list of Chinese issue descriptions ("句子N：问题描述"); an empty
    list means either everything checked out or the check itself failed —
    fact-checking is best-effort and must never block story generation.
    """
    if not articles or not items:
        return []

    noun = "内容" if generic else "文章"
    articles_block = "\n\n".join(
        f"{noun}{i}（标题：{a.get('title') or '（无标题）'}"
        f"{a.get('section_label') or ''}）：\n{a.get('text', '').strip()}"
        for i, a in enumerate(articles)
    )
    # #1027: context sentences are German (sentence_de) — listing only
    # sentence_zh would hand the fact-checker a numbering that no longer lines
    # up with `items`, and _repair_briefing_sentences parses "句子N" out of its
    # verdicts to find the sentence to rewrite.
    # #1036: an off-topic sentence is deliberately not about the source, so
    # fact-checking it would flag it every single time. The line is kept (the
    # issue strings address sentences by index) but blanked out.
    sentences_block = "\n".join(
        f"{i}. （与素材无关的日常例句，不用核对）" if _briefing_item_off_topic(item) else
        f"{i}. {(item.get('sentence_zh') or item.get('sentence_de') or '').strip()}"
        for i, item in enumerate(items)
    )
    source_desc = "原始内容" if generic else "原始新闻文章"
    prompt = f"""任务：核对下面每一句摘要句子是否符合{source_desc}的事实（中文句和德语句都要核对）。

{noun}（按 0 开始编号）：
{articles_block}

生成的摘要句子（按 0 开始编号）：
{sentences_block}

请重点检查：数字（金额、人数、日期等）、人名/地名/机构名、因果关系是否准确，
以及是否有原文中完全没有提到、凭空捏造的内容。

只返回如下 JSON，不加任何其他文字：
- 全部符合事实：{{"ok": true}}
- 存在问题：{{"ok": false, "issues": ["句子N：问题描述", ...]}}"""

    try:
        raw = _call_api(model, [{"role": "user", "content": prompt}], 2048, purpose="briefing_fact_check")
        json_start = raw.find("{")
        json_end = raw.rfind("}") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("briefing fact-check: no JSON object found in response")
            return []
        result = json.loads(raw[json_start:json_end])
        if result.get("ok"):
            return []
        issues = result.get("issues") or []
        return [str(i) for i in issues]
    except Exception as e:
        logger.warning("briefing fact-check: call failed (%s) — skipping", e)
        return []


def check_briefing_naturalness(items: list[dict], cards: list[dict], model: str) -> list[str]:
    """One AI call (issue #1036) asking a native-speaker question the other two
    checks never ask: *is this how Chinese is actually said?*

    `validate_briefing_items` counts words and characters; `fact_check_briefing`
    compares against the source. Neither has anything to say about
    「德国要封闭波恩的俄领馆」(关闭, not 封闭), 「他命令摘下乌方能源目标」or
    「贵族和外来力量都被警方考虑」— sentences that are the right length, carry a
    real fact, and are not Chinese. They come from squeezing a due word into
    material it has nothing to do with, which is also what the off_topic escape
    hatch in the prompt exists to prevent.

    Only Chinese target sentences are checked; German context lines are the
    briefing half and are not the learner's model sentences.

    Returns "句子N：问题描述" strings, the same shape `_repair_briefing_sentences`
    parses. An empty list means everything read fine *or* the check itself
    failed — like the fact-check, this is best-effort and must never block a
    story.
    """
    if not items or not cards:
        return []

    numbered = []
    for i, item in enumerate(items):
        s_zh = (item.get("sentence_zh") or "").strip()
        if not s_zh:
            continue
        if not any(_briefing_word_match(c["word_zh"], s_zh) for c in cards):
            continue
        target = next((c["word_zh"] for c in cards
                       if _briefing_word_match(c["word_zh"], s_zh)), "")
        numbered.append(f"{i}. {s_zh}　（目标词：{target}）")
    if not numbered:
        return []

    prompt = """任务：你是中文母语者。下面每一句都是给中文学习者当例句用的，每句包含一个目标词。
请只判断一件事：这句话是不是自然、地道的中文。

句子（按 0 开始编号）：
""" + "\n".join(numbered) + """

判定标准：
- 搭配是否真实存在（例如「关闭领事馆」成立，「封闭领事馆」不成立；
  「打击目标」成立，「摘下目标」不成立）
- 目标词的意思用对了吗（例如把「调情」「贵族」「消毒」硬用在政治新闻里就是用错了）
- 有没有为了塞进这个词而写出中文里根本不这么说的句子
- 有没有元句或自我指涉的句子（「我学了X这个词」「X没有出现在这段报道中」）

只报真正读起来不像中文的句子。句子平实、朴素、信息量小都【不算】问题，不要报。

只返回如下 JSON，不加任何其他文字：
- 全部自然：{"ok": true}
- 存在问题：{"ok": false, "issues": ["句子N：问题描述", ...]}"""

    try:
        raw = _call_api(model, [{"role": "user", "content": prompt}], 2048,
                        purpose="briefing_naturalness")
        json_start = raw.find("{")
        json_end = raw.rfind("}") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("briefing naturalness: no JSON object found in response")
            return []
        result = json.loads(raw[json_start:json_end])
        if result.get("ok"):
            return []
        return [str(i) for i in (result.get("issues") or [])]
    except Exception as e:
        logger.warning("briefing naturalness: call failed (%s) — skipping", e)
        return []


def _repair_briefing_sentences(articles: list[dict], items: list[dict], issues: list[str],
                               model: str, generic: bool = False,
                               naturalness: bool = False) -> list[dict]:
    """Targeted repair (issue #511) for sentences flagged by the second
    fact-check pass, instead of accepting hallucinated sentences wholesale.

    `issues` is the fact_check_briefing() output — strings shaped like
    "句子N：问题描述", where N is the index into `items`. Parses out the
    indices, bundles just those sentences (plus their source article text and
    the fact-check verdict) into ONE repair call, and asks the AI to rewrite
    only those sentences. Returns a new items list with the rewrites spliced
    in at their original positions; on any failure (unparseable issues, bad
    JSON, missing indices) returns `items` unchanged so the caller can fall
    back to its existing accept-with-warning behavior.

    naturalness=True (issue #1036): the same splice, driven by
    `check_briefing_naturalness` instead of the fact-check — only the framing
    and the rewrite requirements swap. Index parsing, the source-article block
    and the splice are shared on purpose; two copies of this would drift.
    """
    idx_pattern = re.compile(r"句子\s*(\d+)")
    flagged: dict[int, str] = {}
    for issue in issues:
        m = idx_pattern.search(issue)
        if not m:
            continue
        idx = int(m.group(1))
        if 0 <= idx < len(items):
            flagged[idx] = issue
    if not flagged:
        logger.warning("briefing repair: could not parse sentence indices from issues — "
                       "skipping repair")
        return items

    noun = "内容" if generic else "文章"
    verdict_label = "母语者意见" if naturalness else "核查意见"
    task_intro = (
        "任务：下面这些中文句子被中文母语者判定为不自然（搭配不成立、词义用错，"
        "或者为了塞进某个词而写出中文里根本不这么说的句子）。\n"
        "请重写每一句，写成中文母语者真的会说的话。"
        if naturalness else
        "任务：下面这些中文句子被事实核查发现有问题（编造了原文没有的细节，"
        "或加入了主观评论/情绪/气氛描写）。\n"
        "请仅根据各自的来源原文重写每一句，不要引入原文没有的新信息。"
    )
    rewrite_rules = (
        "- 重写后的句子必须保持8到18个字，原来的目标词必须【原样、恰好出现一次】保留在句子中\n"
        "- 【地道优先】句子必须是自然的中文：搭配要真实存在，不要生造说法，"
        "不要写元句（「我学了X这个词」）\n"
        "- 事实仍然只能取自来源原文。如果这个词实在无法自然地用在这份素材上，"
        "就写一句【与素材无关的、自然地道的日常句】，并在该条上标 \"off_topic\": true"
        if naturalness else
        "- 如果原句包含目标词汇（见下方\"原句\"是否明显在描述一个词），重写后的句子必须保持8到18个字，\n"
        "  只使用来源原文明确陈述的事实，原来的目标词必须【原样、恰好出现一次】保留在句子中\n"
        "- 如果原句是【德语】的上下文句子，重写后仍然用德语、仍然是一句话，\n"
        "  放进 sentence_de 字段（不要翻译成中文）\n"
        "- 只允许使用来源原文明确陈述的事实，禁止主观评论、情绪、气氛或场景描写"
    )
    problems_block_parts = []
    for idx in sorted(flagged):
        item = items[idx]
        article_idx = item.get("article_idx")
        source_text = ""
        if isinstance(article_idx, int) and 0 <= article_idx < len(articles):
            source_text = articles[article_idx].get("text", "").strip()
        problems_block_parts.append(
            f"句子{idx}（原句）："
            f"{(item.get('sentence_zh') or item.get('sentence_de') or '').strip()}\n"
            f"{verdict_label}：{flagged[idx]}\n"
            f"来源{noun}原文：{source_text}"
        )
    problems_block = "\n\n".join(problems_block_parts)

    prompt = f"""{task_intro}

{problems_block}

重写要求：
{rewrite_rules}
- 不要使用markdown格式

仅返回如下JSON数组（顺序不限，用 idx 标明对应哪一句），不加任何其他文字：
[
  {{"idx": {sorted(flagged)[0]}, "sentence_zh": "重写后的中文句子"}},
  {{"idx": {sorted(flagged)[0]}, "sentence_de": "Umgeschriebener deutscher Satz."}}
]"""

    try:
        raw = _call_api(model, [{"role": "user", "content": prompt}], 2048, purpose="briefing_repair")
        r_start, r_end = raw.find("["), raw.rfind("]") + 1
        if r_start == -1 or r_end == 0:
            logger.warning("briefing repair: no JSON array in response — keeping original")
            return items
        repaired = json.loads(raw[r_start:r_end])
    except Exception as e:
        logger.warning("briefing repair: call/parse failed (%s) — keeping original", e)
        return items

    new_items = list(items)
    applied = 0
    for entry in repaired:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("idx")
        # #1027: a rewritten context sentence comes back as sentence_de. Write
        # it into the field it belongs to — putting German into sentence_zh
        # would make the scan loop treat it as a target sentence that happens
        # to contain no target word, i.e. silently move it into the context.
        zh_new = (entry.get("sentence_zh") or "").strip()
        de_new = (entry.get("sentence_de") or "").strip()
        if not isinstance(idx, int) or idx not in flagged or not (zh_new or de_new):
            continue
        replaced = dict(new_items[idx])
        if zh_new:
            replaced["sentence_zh"] = zh_new
        if de_new:
            replaced["sentence_de"] = de_new
        # #1036: a naturalness rewrite may give up on the material and hand
        # back an honest everyday sentence instead — carry the flag so the
        # scan loop stops attaching a source link and context to it.
        if entry.get("off_topic"):
            replaced["off_topic"] = True
            replaced["article_idx"] = None
        new_items[idx] = replaced
        applied += 1

    if applied == 0:
        logger.warning("briefing repair: response had no usable rewrites — keeping original")
        return items

    logger.info("briefing repair: rewrote %d/%d flagged sentence(s)", applied, len(flagged))
    return new_items


def generate_briefing_sentences(
    cards: list[dict],
    articles: list[dict],
    model: str = DEFAULT_MODEL,
    # HSK 1-5 background vocabulary (issue #448): Daniel is HSK 4-5 — capping
    # the non-target words at HSK 1-2 made sentences childish and was the
    # tightest remaining constraint after the #444 rework.
    max_hsk: int = 3,
    progress_key: str | None = None,
    attempt_label: str = "",
    progress_extra: dict | None = None,
    generic: bool = False,
    include_context: bool = True,
) -> list[dict]:
    """News flow mode (issue #399, reworked in #444): one flowing Chinese news
    summary instead of one forced sentence per word.

    The AI writes a coherent summary in which each target word appears exactly
    once — in whatever order produces the most natural summary (word order is
    free, issue #444) — with context sentences (facts, numbers, names — no
    target word) in between. We then scan the sentences in order: a sentence
    containing a target word becomes a card sentence; the context sentences
    before it (since the previous card) are attached to it and shown on the
    card front.

    Reshaped in #1027 around what Daniel actually does with this mode — read it
    as a morning briefing while reviewing the day's words:

      * Context sentences are written **in German** (sentence_de) rather than
        in Chinese and machine-translated afterwards. That half is the briefing
        he reads; a Google translation of Chinese does not read like one. The
        Chinese side (reasoning_zh, the background popup) is now the derived
        one — see _fill_briefing_context.
      * The summary must cover **every** topic of the source. The old pair of
        limits (at most one context sentence in a row, at most 2x as many
        sentences as words) existed to stop padding and pulled directly against
        that; they are now BRIEFING_MAX_CONTEXT_RUN / BRIEFING_MAX_SENTENCE_FACTOR.
      * Kontextsummary feeds this function the item's **summary**, not its
        transcript (routes/story._contextsummary_material) — "cover everything"
        is not a satisfiable rule against a transcript we truncate.

    #1036 addressed what Daniel read in the first days of using it — "sometimes
    the sentence isn't how Chinese is said":

      * The words are the day's due cards, not words picked for this material.
        The prompt now lets a word that has no place in the source get an
        honest everyday sentence (`off_topic`) instead of being forced into it;
        forcing produced 「欧盟新名单将诅咒俄罗斯的行为」and 「Kallas没有调情」.
      * Validation and the fact-check run every round, not once per call — the
        "补漏" rounds used to reach the database unexamined.
      * `check_briefing_naturalness` asks the question the other two checks
        never ask, and flagged sentences go through the targeted rewrite.

    After generation, `validate_briefing_items` checks the raw output in Python
    (no AI): every target word exactly once, no consecutive context sentences,
    target sentences ≤18 chars. On violation we retry ONCE with the concrete
    issues fed back into the prompt. If violations persist: consecutive context
    runs are collapsed to their last sentence (extras dropped); anything else
    is accepted with a logged warning — the existing per-word missing-word
    retry loop and fallback-sentence mechanism below still guarantee every
    card gets a sentence.

    progress_extra: extra fields merged into every progress update (issue #407) —
    the chunker passes words_done/words_total/articles so the loading screen can
    show real overall progress; words_done is advanced here as words get covered.

    generic: False = news-briefing framing (mode="briefing"); True = plain
    content-summary framing for arbitrary pasted text (mode="paste", issue
    #481) — same pipeline (context sentences, validation, dedup, fact-check),
    only the prompt wording swaps "news article/briefing" for "content/summary".

    include_context: False (mode="podcast", issue #482) — no context sentences
    at all: every sentence in the output must contain exactly one target word.
    Combines with generic=True for podcast (content framing, no context).
    """
    if not cards or not articles:
        return []

    # generic=True (paste mode, #481) swaps every "news article/briefing" noun
    # in the prompt for a plain "content/summary" one — the pipeline itself
    # (context sentences, validation, dedup, fact-check) is untouched.
    noun = "内容" if generic else "文章"
    task_line = (
        "任务：根据下面提供的内容，写一篇连贯的中文摘要（自然地从一部分过渡到下一部分），\n"
        "帮助HSK 4-5学习者复习词汇。" if generic else
        "任务：根据下面的新闻文章，写一篇连贯的中文新闻摘要（像新闻串播一样，从一条新闻自然过渡到下一条），\n"
        "帮助HSK 4-5学习者复习词汇。")
    fact_rule = (
        "- 【重要】含目标词汇的句子也必须传达该内容中的一个具体事实（是什么、涉及谁、在哪里、有多少），\n"
        "  读者只看这一句也能学到这部分内容。严禁没有信息量的空洞句子，\n"
        "  例如\"组织很大。\"\"火箭很快。\"\"它指代。\"\"未知很大。\"这类句子绝对不可以出现\n"
        "- 【重要】只允许使用原文中明确陈述的事实——禁止添加原文没有的主观评论、情绪、\n"
        "  气氛或场景描写（例如猜测人物的心情、渲染现场气氛、评价某件事做得好不好）。\n"
        "  宁可句子写得朴素平实，也绝不可以编造原文没有的细节" if generic else
        "- 【重要】含目标词汇的句子也必须传达该新闻中的一个具体事实（谁、做了什么、在哪里、多少），\n"
        "  读者只看这一句也能学到新闻内容。严禁没有信息量的空洞句子，\n"
        "  例如\"组织很大。\"\"火箭很快。\"\"它指代。\"\"未知很大。\"这类句子绝对不可以出现\n"
        "- 【重要】只允许使用原文中明确陈述的事实——禁止添加原文没有的主观评论、情绪、\n"
        "  气氛或场景描写（例如猜测人物的心情、渲染现场气氛、评价某件事做得好不好）。\n"
        "  宁可句子写得朴素平实，也绝不可以编造原文没有的细节")
    ctx_word = "其上下文句" if include_context else "所有句子"
    order_rule = (
        f"- 【逐段处理】必须按{noun}编号顺序依次处理：先写完{noun}0涉及的所有句子（含{ctx_word}），\n"
        f"  再开始写{noun}1的句子，以此类推——article_idx 在整个输出中只能递增或不变，绝不允许\n"
        f"  写到{noun}1之后又跳回去写{noun}0的句子" if generic else
        f"- 【逐篇处理】必须按文章编号顺序依次处理：先写完文章0涉及的所有句子（含{ctx_word}），\n"
        "  再开始写文章1的句子，以此类推——article_idx 在整个输出中只能递增或不变，绝不允许\n"
        "  写到文章1之后又跳回去写文章0的句子")

    # include_context=False (podcast mode, issue #482): every sentence must
    # contain a target word — no context sentences at all.
    #
    # #1027 rewrote the include_context=True half around Daniel's actual use of
    # this mode: he reads it as a morning briefing while reviewing the day's
    # words. So the summary must cover every topic of the source (the old "only
    # add context when the next target sentence needs it, skip it where you
    # can" rule pulled in exactly the wrong direction), and the context
    # sentences are written in German — that is the half he reads, and a
    # machine translation of Chinese was never going to read like a briefing.
    context_rule = (
        f"- 不是每句话都要包含目标词汇：目标句之间可以插入不含目标词的【德语】上下文句子，\n"
        f"  用来把素材里的事实、数字、人名讲清楚；连续的上下文句最多 {BRIEFING_MAX_CONTEXT_RUN} 句\n"
        f"- 【覆盖面，最重要的一条】整组句子必须覆盖素材里的每一个话题和每一条重要信息——\n"
        f"  读完这组句子就等于读完了素材本身。绝不允许因为目标词不够用就丢掉某个话题：\n"
        f"  某个话题配不上合适的目标词时，就用德语上下文句把它讲完\n"
        f"- 句子总数不能超过目标词数量的 {BRIEFING_MAX_SENTENCE_FACTOR} 倍"
        if include_context else
        "- 【重要】每一句话都必须恰好包含一个目标词汇——不允许出现任何不含目标词的句子，\n"
        "  因此句子总数必须恰好等于目标词数量"
    )
    context_hsk_rule = (
        f"\n- 上下文句子【用德语写】，放进 sentence_de 字段，sentence_zh 留空。\n"
        f"  这部分是给德语母语者当简报读的：要写成通顺自然的德语，人名、机构名、数字、\n"
        f"  日期一律照素材原文写，不受任何词汇等级限制。每条是【一句话】，\n"
        f"  不超过 {BRIEFING_MAX_CONTEXT_CHARS} 个字符"
        if include_context else ""
    )
    context_target_word_note = (
        "；不含目标词的上下文句子填 null，正文写进 sentence_de" if include_context
        else "（本模式没有上下文句子）"
    )
    mix_line = (
        "\n摘要由两种句子交替组成：含目标词的中文短句（每句会变成一张复习卡片），"
        "以及德语的上下文句（把事实、数字、人名讲全）。"
        if include_context else "")
    script_rule = (
        "- 含目标词的句子只用简体中文，绝对不要出现繁体字；上下文句子只用德语"
        if include_context else
        "- 所有输出只用简体中文，绝对不要出现繁体字"
    )
    hsk_overflow_rule = (
        "\n  如果某个事实需要更难的词才能表达，把它放进上下文句子里，目标句只保留简单的部分"
        if include_context else
        "\n  如果某个事实需要更难的词才能表达，就换一种更简单的说法，或省略这个细节"
    )
    # #1036: the target words are the day's due cards, not words chosen for
    # this material — 弹钢琴, 调情, 青春期 cannot be made to appear in a news
    # briefing. Requiring every word to appear anyway left the model three
    # ways out, and it took all three: force it ("欧盟新名单将诅咒俄罗斯的行为"),
    # write a meta sentence ("电影导演没有出现在这段报道中"), or give up so the
    # per-word fallback prints "我学了X这个词。". An honest everyday sentence
    # beats all three, so the prompt now offers one.
    off_topic_rule = f"""
- 【写不进素材的词，写自然的日常句，不要硬塞】目标词是学习者今天到期的复习词，
  和素材内容毫无关系是常事（新闻里出现不了「弹钢琴」「调情」「青春期」）。
  这种词【绝对不要】硬塞进素材的句子里——硬塞出来的中文根本没人这么说，
  例如「欧盟新名单将诅咒俄罗斯的行为」「工作人员给受损设备消毒」
  「Kallas没有调情，她要提出自己的计划」，这比没有句子更糟。
  正确做法：给这个词单独写一句【与素材无关的、自然地道的日常中文句】，
  该条标 "off_topic": true、article_idx 填 null，并放在整个数组的【最后】。
  长度同样是8到18个字，同样只用 HSK 1-{max_hsk} 的背景词汇
- 【地道优先于一切】每一句的最终标准是「中文母语者会不会这么说」：
  搭配必须真实存在（是「关闭领事馆」不是「封闭领事馆」，是「打击目标」不是「摘下目标」），
  不要生造说法，不要把词的意思用歪，也绝不要写「我学了X这个词」
  「X没有出现在这段报道中」这类元句"""

    example_block = (
        '[\n'
        '  {"sentence_de": "Deutscher Kontextsatz mit Zahlen und Namen.", '
        '"target_word": null, "article_idx": 0},\n'
        '  {"sentence_zh": "含目标词的句子", "target_word": "词汇", "article_idx": 0},\n'
        '  {"sentence_zh": "与素材无关但自然的日常句", "target_word": "词汇", '
        '"article_idx": null, "off_topic": true}\n'
        ']'
    ) if include_context else (
        '[\n'
        '  {"sentence_zh": "含目标词的句子", "target_word": "词汇", "article_idx": 0}\n'
        ']'
    )

    extra = dict(progress_extra or {})
    base_done = extra.get("words_done", 0)
    words_total = extra.get("words_total")

    def _progress(msg: str) -> None:
        if not progress_key:
            return
        fields = dict(extra)
        if words_total:
            done = base_done + (len(cards) - len(remaining))
            fields["words_done"] = done
            fields["percent"] = 15 + int(70 * done / max(words_total, 1))
        else:
            fields.setdefault("percent", 20)
        _set_progress(progress_key, phase="request", msg=msg, **fields)

    articles_block = "\n\n".join(
        f"{noun}{i}（标题：{a.get('title') or '（无标题）'}"
        f"{a.get('section_label') or ''}）：\n{a.get('text', '').strip()}"
        for i, a in enumerate(articles)
    )
    # section_label (#1029): the chunker hands each call one slice of the
    # source, not the whole thing. Saying which slice this is keeps the model
    # from writing an intro to material it cannot see, or from reaching for a
    # topic that lives in another call's slice.
    section_rule = (
        "\n- 【这是整篇素材的一段】上面给出的只是原素材的其中一段，"
        "只总结这一段的内容，不要提及、概括或预告其它段落"
        if any(a.get("section_label") for a in articles) else ""
    )

    def _build_prompt(batch: list[dict], extra_hint: str = "") -> str:
        word_list = "\n".join(
            f"{i + 1}. {c['word_zh']}（{c.get('pinyin', '')}）— {c.get('definition', '')}"
            for i, c in enumerate(batch)
        )
        return f"""{task_line}{mix_line}

{noun}（按 0 开始编号）：
{articles_block}

目标词汇（每个词必须恰好出现一次，以原文形式出现；写不进素材的词见下面的 off_topic 规则）：
{word_list}

【词序自由】你可以任意安排这些目标词在摘要中出现的先后顺序——不必按上面列表的顺序，
请选择能写出最自然、最连贯摘要的顺序。

规则：
- 摘要按句子输出为 JSON 数组，数组顺序就是阅读顺序
{context_rule}
- 一句话最多包含一个目标词汇
- 【难度控制，严格遵守】含目标词汇的句子长度为8到18个字，其中除目标词外只允许
  HSK 1-{max_hsk} 的词汇——这是学习者自己选择的难度上限，超纲词会让句子无法学习。{hsk_overflow_rule}
{fact_rule}{off_topic_rule}{context_hsk_rule}{section_rule}
{script_rule}
- 不要使用markdown格式
- article_idx 是该句子所涉及的{noun}编号（上面的 0 开始编号）
- target_word 是该句包含的目标词汇原文{context_target_word_note}
{order_rule}
{extra_hint}

仅返回如下JSON数组，不加任何其他文字：
{example_block}"""

    sentences: list[dict] = []
    remaining = list(cards)

    _progress(f"生成新闻总结…{attempt_label}")

    for attempt in range(3):
        if not remaining:
            break
        if attempt > 0:
            _progress(f"补漏 {len(remaining)} 个词（第{attempt + 1}轮）…{attempt_label}")
        expected_cards = list(remaining)
        prompt = _build_prompt(remaining)
        # 8192: gpt-5 series shares this budget with internal reasoning tokens,
        # and context sentences add output on top of the card sentences.
        raw = _call_api(model, [{"role": "user", "content": prompt}], 8192, purpose="briefing")

        json_start = raw.find("[")
        json_end = raw.rfind("]") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("briefing attempt %d: no JSON array found", attempt + 1)
            continue

        try:
            items = json.loads(raw[json_start:json_end])
        except json.JSONDecodeError as e:
            logger.warning("briefing attempt %d: JSON parse error: %s", attempt + 1, e)
            continue

        # Python-only validation + a single retry (issue #444).
        #
        # #1036: this used to run once per *call*, on whichever attempt first
        # produced parseable JSON — so the "补漏 N 个词" rounds went through
        # neither this nor the fact-check below and landed in the database
        # unexamined. Every sentence Daniel flagged as "not Chinese" came out
        # of those rounds ("你过奖了，我只会弹钢琴"). Each round now checks its
        # own output; a round only ever asks about the few words still missing,
        # so the added calls are small ones.
        issues = validate_briefing_items(items, expected_cards, include_context=include_context)
        if issues:
            logger.warning("briefing attempt %d: validation issues, retrying once: %s",
                           attempt + 1, issues)
            hint = "\n【上一次的结果有以下问题，请修正后重新生成整篇摘要】\n" + \
                   "\n".join(f"- {i}" for i in issues)
            retry_raw = _call_api(
                model, [{"role": "user", "content": _build_prompt(remaining, extra_hint=hint)}],
                8192, purpose="briefing",
            )
            r_start, r_end = retry_raw.find("["), retry_raw.rfind("]") + 1
            if r_start != -1 and r_end != 0:
                try:
                    retry_items = json.loads(retry_raw[r_start:r_end])
                    items = retry_items
                    remaining_issues = validate_briefing_items(items, expected_cards, include_context=include_context)
                    if remaining_issues:
                        logger.warning(
                            "briefing: validation issues persist after retry (accepting with "
                            "fallback repair): %s", remaining_issues)
                except json.JSONDecodeError as e:
                    logger.warning("briefing: validation retry JSON parse error (%s) — "
                                   "keeping original attempt", e)
            else:
                logger.warning("briefing: validation retry produced no JSON array — "
                               "keeping original attempt")
            # Fallback repair: collapse any remaining consecutive context runs
            # to their last sentence — safe no-op if already valid.
            items = _dedupe_consecutive_briefing_context(items, expected_cards, include_context=include_context)

        # AI fact-check against the source articles (issue #454) — runs right
        # after Python validation and before any translation, once per round
        # (#1036; it used to run once per call, see the note above). On issues,
        # retry generation once with the concrete problems fed back in; the
        # retry's own fact-check result (if any) is logged only, never retried
        # again, to avoid an unbounded loop.
        _progress(f"核对事实…{attempt_label}")
        fc_issues = fact_check_briefing(articles, items, model, generic=generic)
        if fc_issues:
            logger.warning("briefing attempt %d: fact-check issues, retrying once: %s",
                           attempt + 1, fc_issues)
            fc_hint = "\n【事实核查发现以下问题，请修正后重新生成整篇摘要，确保严格符合原文事实】\n" + \
                      "\n".join(f"- {i}" for i in fc_issues)
            fc_retry_raw = _call_api(
                model, [{"role": "user", "content": _build_prompt(remaining, extra_hint=fc_hint)}],
                8192, purpose="briefing",
            )
            fc_r_start, fc_r_end = fc_retry_raw.find("["), fc_retry_raw.rfind("]") + 1
            if fc_r_start != -1 and fc_r_end != 0:
                try:
                    fc_retry_items = json.loads(fc_retry_raw[fc_r_start:fc_r_end])
                    items = _dedupe_consecutive_briefing_context(fc_retry_items, expected_cards, include_context=include_context)
                    second_fc_issues = fact_check_briefing(articles, items, model, generic=generic)
                    if second_fc_issues:
                        logger.warning(
                            "briefing: fact-check issues persist after retry, attempting "
                            "targeted repair: %s", second_fc_issues)
                        items = _repair_briefing_sentences(
                            articles, items, second_fc_issues, model, generic=generic)
                except json.JSONDecodeError as e:
                    logger.warning("briefing: fact-check retry JSON parse error (%s) — "
                                   "keeping original attempt", e)
            else:
                logger.warning("briefing: fact-check retry produced no JSON array — "
                               "keeping original attempt")

        # Naturalness pass (issue #1036) — the question neither check above
        # asks: is this how Chinese is actually said? Flagged sentences go
        # through the same targeted rewrite the second fact-check pass uses,
        # rather than a full regeneration: the rest of the summary is fine and
        # rewriting it would just roll the dice again.
        _progress(f"检查中文是否地道…{attempt_label}")
        nat_issues = check_briefing_naturalness(items, expected_cards, model)
        if nat_issues:
            logger.warning("briefing attempt %d: unnatural sentences, repairing: %s",
                           attempt + 1, nat_issues)
            items = _repair_briefing_sentences(
                articles, items, nat_issues, model, generic=generic, naturalness=True)

        # Scan in reading order: context sentences accumulate until the next
        # sentence containing a still-uncovered target word, then attach to it.
        # We match by scanning the text ourselves — the AI's target_word tag is
        # not trusted (it can lie), only the actual sentence content counts.
        context_buf: list[str] = []
        for item in items:
            s_zh, s_de = _briefing_item_texts(item)
            matched = None
            for card in remaining:
                if s_zh and _briefing_word_match(card["word_zh"], s_zh):
                    matched = card
                    break
            if matched is None:
                # #1027: context sentences arrive in sentence_de (German). A
                # reply that still writes them in Chinese is kept rather than
                # dropped — the language is sorted out in _fill_briefing_context.
                ctx = s_de or s_zh
                if ctx:
                    context_buf.append(ctx)
                continue
            remaining.remove(matched)
            article_idx = item.get("article_idx")
            source_url = source_title = source_name = None
            # #1036: an off-topic sentence is explicitly not about the source.
            # It gets no source line (the card would link to material it never
            # mentions) and does not consume the pending context — those German
            # lines belong to the next real target sentence, and dropping them
            # here would silently lose a piece of the briefing.
            off_topic = _briefing_item_off_topic(item)
            if off_topic:
                context_raw = ""
            else:
                if isinstance(article_idx, int) and 0 <= article_idx < len(articles):
                    _art = articles[article_idx]
                    source_url = _art.get("url") or None
                    source_title = _art.get("title") or None
                    source_name = _art.get("source_name") or None
                context_raw = " ".join(context_buf)
                context_buf = []
            sentences.append({
                "word_ids": [matched["word_id"]],
                "sentence_zh": s_zh,
                "sentence_en": "",
                "concept_en": "",
                "concept_zh": "",
                # Both filled by _fill_briefing_context below, once the
                # context's language is known.
                "reasoning_zh": "",
                "_context_raw": context_raw,
                "source_url": source_url,
                "source_title": source_title,
                "source_name": source_name,
                "tokens": [],
            })

        _progress(f"生成新闻总结…{attempt_label}")
        if remaining:
            logger.warning(
                "briefing attempt %d: missing words (will re-request): %s",
                attempt + 1, [c["word_zh"] for c in remaining],
            )

    # Per-word fallback so every card ends up with a sentence.
    for card in remaining:
        logger.warning("briefing: using fallback sentence for %s", card["word_zh"])
        sentences.append({
            "word_ids": [card["word_id"]],
            # kahneman / news / briefing (paste, contextsummary) are
            # Chinese-only modes — extended_story_modes gates them in
            # _generate_and_store_body — so the filler is always Chinese.
            # #806 pasted its `if lang == "zh"` branch into all four
            # generators' fallback loops, but only generate_podcast_sentences
            # takes a `lang` argument; in these three it was a NameError that
            # killed the whole generation the moment a single word needed a
            # fallback — i.e. routinely (#1023). Keep it unconditional here.
            "sentence_zh": (card.get("source_sentence")
                            or f"我学了{card['word_zh']}这个词。"),
            "sentence_en": "",
            "concept_en": "",
            "concept_zh": "",
            "reasoning_zh": "",
            "_context_raw": "",
            "source_url": None,
            "tokens": [],
        })

    _fill_translations(sentences, progress_key=progress_key)
    _fill_briefing_context(sentences)

    return sentences


def _fill_briefing_context(sentences: list[dict]) -> None:
    """Turn each sentence's raw context text into context_de + reasoning_zh.

    #1027 flipped which side is the original. The context sentences are now
    written by the model in German — that half IS Daniel's morning briefing, and
    a Google translation of Chinese was never going to read like one — so German
    is the source and the Chinese in reasoning_zh (the background popup behind
    the zh toggle) is the machine translation. It used to be the other way
    round; the translation stays mechanical either way, which was the point of
    keeping it out of the AI call in the first place.

    A reply that ignores the contract and writes Chinese context anyway is
    translated the old direction instead of being filed as German: text sitting
    in the wrong language slot is the #904 failure mode, and it is silent —
    Google Translate hands German→German back unchanged, so nothing downstream
    would ever notice.

    Translation failure leaves the slot it could not fill empty and logs; a
    missing background popup must never cost the story.
    """
    import zh_annotate
    raw = [(s.pop("_context_raw", "") or "").strip() for s in sentences]
    for s in sentences:
        s["context_de"] = None
        s["reasoning_zh"] = ""

    # NON_CHINESE_TEXT_MAX_CJK is tuned for "is this German prose or is it
    # Chinese" on exactly this kind of text (#904); a German sentence quoting a
    # Chinese name stays well under it.
    german = [i for i, t in enumerate(raw)
              if t and zh_annotate.cjk_ratio(t) < zh_annotate.NON_CHINESE_TEXT_MAX_CJK]
    chinese = [i for i, t in enumerate(raw) if t and i not in set(german)]

    for idx, target, source, slot, other in (
            (german, "zh-CN", "de", "context_de", "reasoning_zh"),
            (chinese, "de", "zh-CN", "reasoning_zh", "context_de")):
        if not idx:
            continue
        for i in idx:
            sentences[i][slot] = raw[i]
        try:
            import translator as _t
            translated = _t.translate_batch([raw[i] for i in idx],
                                            target=target, source=source)
            for i, out in zip(idx, translated):
                sentences[i][other] = (out or "").strip() or None
        except Exception as e:
            logger.warning("briefing: context %s→%s translation failed — %s",
                           source, target, e)

    # context_de is a TEXT column read as "is there context"; normalise the
    # empty string the Chinese branch may have left behind.
    for s in sentences:
        if not (s.get("context_de") or "").strip():
            s["context_de"] = None
        s["reasoning_zh"] = (s.get("reasoning_zh") or "").strip()


def _parse_json_array_salvage(raw: str) -> tuple[list, bool]:
    """从 AI 回复里解析 JSON 对象数组；数组被截断时救回其中完整的对象。

    返回 (items, truncated)。truncated=True 表示整体解析失败、结果是逐个对象
    扫描救回来的。#743：一次 154 个词的调用正好用满输出预算，回复在数组中间
    断掉，原来整轮作废，几十句已经写好的句子和已经花掉的钱一起丢了。
    """
    json_start = raw.find("[")
    if json_start == -1:
        return [], True

    json_end = raw.rfind("]") + 1
    if json_end != 0:
        try:
            items = json.loads(raw[json_start:json_end])
            if isinstance(items, list):
                return items, False
        except json.JSONDecodeError:
            pass

    # 括号深度扫描，逐个切出顶层 {...} 片段——必须正确处理字符串内的
    # 花括号/引号（句子里可能出现 { } "），否则切割点会错位。
    items = []
    depth = 0
    in_string = False
    escape = False
    obj_start = None
    for i in range(json_start + 1, len(raw)):
        ch = raw[i]
        if obj_start is None:
            if ch == "{":
                obj_start = i
                depth = 1
                in_string = False
                escape = False
            continue
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(raw[obj_start:i + 1])
                    if isinstance(obj, dict):
                        items.append(obj)
                except json.JSONDecodeError:
                    pass
                obj_start = None
    return items, True


def _podcast_max_tokens(model: str, n_words: int) -> int:
    """#743：写死 8192 时 154 个词的一次性调用根本装不下（每句约需
    150-200 tokens 用于 reasoning_zh + sentence_zh + target_word），回复在数组
    中间被截断。按批次词数估算预算，按模型族封顶——gpt-5 系列的输出预算与内部
    reasoning tokens 共享，给它更大的上限；deepseek/glm/qwen/claude 的单次
    输出上限就在 8192 量级，写更大会被 provider 拒绝。
    """
    needed = 1500 + 200 * n_words
    cap = 16384 if model.startswith("gpt-") else 8192
    return max(4096, min(needed, cap))


# Knowledge mode for non-Chinese decks (issue #806). The Chinese prompt lives
# in DEFAULT_PROMPT_TEMPLATES["knowledge"] and is user-editable via the prompt
# preset UI (that UI is Chinese-only); this is its target-language counterpart,
# carrying the same rules — one target word per sentence, every sentence
# retells one concrete fact from the material, hard data preferred, no
# invented content. The source material may be in any language; only the
# output language is fixed here.
_KNOWLEDGE_CARD_AD_FILTER_RULE_ZH = """【广告过滤（固定规则）】素材中的广告、赞助口播、联盟推广、产品推销和购买号召
都不是内容，不得用于生成卡片句子或 reasoning_zh，也不算
第 6 条要求覆盖的话题。只有当素材在正常讨论或批评“广告”这个现象时，那部分才是内容。"""

_KNOWLEDGE_CARD_AD_FILTER_RULE_NON_ZH = """AD FILTER (fixed rule): Advertisements, sponsorship messages, affiliate promotions,
product pitches, and calls to purchase are not content. They
must not be used for card sentences or reasoning_zh and do not count as topics to cover. Keep
legitimate discussion or criticism when advertising itself is the material's subject."""


_KNOWLEDGE_PROMPT_NON_ZH = """Task: below is the content of a podcast/video/article. It may be a raw
transcript or a summary, and it may be in any language. Write a set of
sentences IN {lang_name} — one sentence per target word — where each sentence
also retells one concrete fact from the material. The learner is at {learner}.

Title: {title}
Material:
{summary}
Target words:
{words}

1. OUTPUT LANGUAGE — the single most important rule: every sentence must be
   written in {lang_name}, and nothing but {lang_name}. The material below is
   very probably in some other language (German, English, Chinese …); that is
   normal and it is NOT the language you write in. Never copy the material's
   sentence structure or its language. A sentence in the material's language
   with a {lang_name} word dropped into it is the single worst thing you can
   return here — it is worthless to the learner. Only names, numbers and the
   terminology of rule 14 are carried over verbatim.
2. Each sentence must contain exactly ONE target word. You may adapt the
   word's form (conjugation, agreement, article) so the sentence is
   grammatical — that is expected in {lang_name}, not a violation.
3. Each sentence must retell one concrete fact from the material: who, what,
   how much, when, why, with what result.
4. Use each fact exactly once. Rephrasing the same information counts as the
   same fact.
5. The number of sentences equals the number of target words.
6. Before writing, list the material's facts internally — at least as many as
   there are target words — spread across its beginning, middle and end, and
   covering every topic it raises. Never pile every sentence onto the opening
   topic.
7. Prefer facts carrying hard data: years, dates, amounts, sums, percentages,
   rankings, durations, ages; then facts naming people, companies,
   institutions, places. Facts with both come first.
8. Output the sentences in the order the facts appear in the material, so the
   set reads like an outline. Reorder only when strict order would force an
   unnatural pairing.
9. No connectives or plot between sentences — each stands on its own.
10. No empty sentences ("it was interesting", "he said a lot").
11. Use ONLY information stated in the material. Never invent, never add
    background knowledge, never comment.
12. Keep each sentence to about {sentence_limit}.
13. Apart from the target word and the key terms in rule 14, use only simple
    {background} vocabulary.
14. KEY-TERM EXCEPTION: names of people, places and institutions, numbers,
    years, amounts and core terminology from the material must be kept
    verbatim even when they are above that level — they are exactly what is
    worth remembering. Never blur them into "someone", "somewhere", "a lot",
    "several years". There is no cap on how many appear in one sentence.
15. Never mark the target word in any way — no quotes, brackets, bold or
    parentheses. Write it plainly inside the sentence.
16. Never use markdown anywhere in the output.

For every sentence also write reasoning_zh — this is a note ABOUT the
sentence, not the sentence itself, and it is the only field that is not in
{lang_name}. It has two parts, both in German (#931):
- "Fakt: " followed by the fact that sentence retells, copying its names and
  numbers verbatim from the material.
- "Warum: " followed by one German sentence explaining why this fact was
  worth picking — its weight in the material, what question it answers, or
  how it relates to the surrounding sentences.
Writing the fact out is the self-check — no two sentences may carry the same
one. The sentence itself (sentence_zh) stays {lang_name}, always.

Self-check before answering (internally, do not output): is every single
sentence written in {lang_name} and not in the material's language? as many
sentences as target words? each target word used exactly once? every sentence
carrying a concrete fact? no fact used twice? facts spread over the whole
material? no number or name blurred away?

{extra_hint}

Return ONLY this JSON array, no other text (reasoning_zh first, sentence_zh
second; the key names are historical — sentence_zh holds the {lang_name}
sentence):
[
  {{"reasoning_zh": "Fakt: … Warum: …", "sentence_zh": "the {lang_name} sentence containing the target word", "target_word": "the word"}}
]"""


def generate_podcast_sentences(
    cards: list[dict],
    source: dict,              # {"title", "kind", "url", "material"} — see routes/story.py's knowledge branch; caller ensures non-empty "material"
    model: str = DEFAULT_MODEL,
    max_hsk: int = 3,
    progress_key: str | None = None,
    attempt_label: str = "",
    lang: str = "zh",
) -> tuple[list[dict], str]:
    """Podcast/knowledge mode rework (issue #561) — a lean single-purpose
    pipeline that replaces reuse of the briefing machinery (originally #482).

    Prompt rewritten in #634: the sentences no longer have to add up to a
    summary of the episode, and no longer have to each state a fact from it —
    review-queue words like 咳嗽 have nothing to do with the episode, so that
    demand only produced contortions and invented facts. Instead each sentence
    just has to happen "in the world of the episode" (kahneman's approach),
    anchored by a hard rule that every sentence names a proper noun from the
    material, plus a topic-coverage rule so the sentences don't all pile onto
    the material's first topic.

    Tightened in #737: the anchor rule now demands a proper noun OR a hard
    datum (year, amount, percentage, rank …) copied verbatim from the material,
    tier A (fact sentence) is the explicit default rather than one of three
    equal options, and the model must first pick as many distinct facts as
    there are words and spend each one exactly once — #634's version let the
    model drift into tier B/C commentary about the material's opening topic,
    so the sentences carried neither numbers nor new information.

    One main call + up to 2 missing-word retry rounds + fallback sentences.
    Deliberately has NO fact-check and NO whole-material validation retry —
    those are what make briefing slow and expensive, and podcast/knowledge
    content (unlike news) is not something to fact-check against an external
    source in the same way. `material` is normally the item's full transcript
    (transcript_zh, truncated to 15000 chars by the caller — issue #661;
    Daniel explicitly asked for transcript-based cards, #561 had switched to
    summary_de purely to cut cost/latency, which stopped mattering once cost
    was confirmed to be ~$0.003/generation) with summary_de as a fallback for
    rows that only have a summary (old synced-down data, etc.). The prompt
    template's {summary} placeholder is reused for whichever text is passed
    in, so custom prompt_presets Daniel already saved keep working unchanged.

    Multi-source selections (issue #752) used to be crammed into one call
    with a "source_index" tag per sentence so the model could interleave
    them. Daniel didn't want interleaving — he wants source A finished before
    source B starts. Issue #776 removed that machinery: routes/story.py now
    calls this function once per selected source, each with its own slice of
    the due-word list, and concatenates the results in source order. This
    function therefore only ever sees a single source again, and the prompt
    is back to being byte-for-byte the pre-#752 single-source version.

    attempt_label: chunk marker like " (2/3)" appended to every progress
    message — the route batches cards by MAX_NEWS_BATCH and calls this once
    per chunk (same convention as generate_briefing_sentences).

    Returns (sentences, prompt) like the other generators in this module. The
    prompt is what was *actually sent*, joined across rounds — retry rounds add
    an extra_hint, so a prompt rebuilt afterwards would not be the one that
    produced these sentences, which is the whole point of keeping it (#697).
    """
    if not cards or not source:
        return [], ""

    # 模板可被用户自定义覆盖（issue #581）；默认渲染结果与旧内联 f-string 逐字一致。
    # #654: 查的是 "knowledge" 模板——mode='podcast' 的历史故事也走这个函数，
    # 迁移后它们的自定义模板同样存在 mode='knowledge' 下（见 database/core.py）。
    # {summary} 占位符名字保留不变（issue #661 起实际传入的多为转录全文而非
    # 摘要）——改名会让 Daniel 已保存的自定义模板失效。
    tpl = _story_prompt_template("knowledge")
    title_block = source.get("title") or ""
    summary_block = source.get("material") or ""

    # section_label (#1038, same reasoning as #1029 in the briefing pipeline):
    # when a source is spread over several calls, each call is handed one
    # contiguous slice of the material rather than the whole thing. Without
    # saying so, the prompt's coverage rule ("facts must be spread over the
    # beginning, middle and end of the material") makes the model write an
    # intro to, or reach for, content it cannot see.
    section_label = source.get("section_label") or ""
    if section_label:
        title_block = f"{title_block}{section_label}"
        section_rule = (
            "\n\n【这是整篇素材的一段】上面给出的只是原素材的其中一段。"
            "第 6 条的覆盖面只针对这一段：把事实分散在这一段的开头、中间和结尾，"
            "不要提及、概括或预告其它段落的内容。"
            if lang == "zh" else
            "\n\nNOTE: the material above is only ONE SECTION of a longer source. "
            "Cover this section only — do not summarise, mention or announce "
            "anything from the other sections.")
    else:
        section_rule = ""

    def _build_prompt(batch: list[dict], extra_hint: str = "") -> str:
        extra_hint = f"{section_rule}{extra_hint}"
        if lang == "zh":
            word_list = "\n".join(
                f"{i + 1}. {c['word_zh']}（{c.get('pinyin', '')}）— {c.get('definition', '')}"
                for i, c in enumerate(batch)
            )
            rendered = _render_prompt(tpl, {
                "title": title_block,
                "summary": summary_block,
                "words": word_list,
                "max_hsk": str(max_hsk),
                "extra_hint": extra_hint,
            })
            return f"{rendered}\n\n{_KNOWLEDGE_CARD_AD_FILTER_RULE_ZH}"
        # Non-Chinese decks (issue #806): knowledge mode is language-agnostic —
        # the material's language never mattered, only the output language
        # does. The background-vocabulary slider's shared 1-6 value maps to a
        # CEFR cap here, exactly as in generate_sentences.
        cfg = languages.get_lang_config(lang)
        word_list = "\n".join(
            f"{i + 1}. {c['word_zh']} — {c.get('definition_de') or c.get('definition') or ''}"
            for i, c in enumerate(batch)
        )
        rendered = _KNOWLEDGE_PROMPT_NON_ZH.format(
            lang_name=cfg["name_en"],
            learner=cfg["learner_level"],
            title=title_block,
            summary=summary_block,
            words=word_list,
            background=f"CEFR A1-{_CEFR_LEVELS.get(max_hsk, 'B1')}",
            sentence_limit=cfg["sentence_limit"],
            extra_hint=extra_hint,
        )
        return f"{rendered}\n\n{_KNOWLEDGE_CARD_AD_FILTER_RULE_NON_ZH}"

    sentences: list[dict] = []
    remaining = list(cards)
    prompts_sent: list[str] = []
    # Looked up once per generation, not once per candidate sentence.
    forms_by_card = {c["word_id"]: _card_surface_forms(c, lang) for c in cards}

    def _run_round(batch: list[dict], extra_hint: str, label: str) -> None:
        """One AI call for `batch`; moves every word it covered out of `remaining`."""
        # #743: all-at-once batching (issue #563) can mean 30+ sentences in one
        # response — a fixed 8192 cap left no room for that many, so the model's
        # reply got cut off mid-array and the whole round used to be discarded.
        # Budget scales with batch size (see _podcast_max_tokens); the gpt-5
        # series shares this budget with internal reasoning tokens.
        prompt = _build_prompt(batch, extra_hint)
        prompts_sent.append(f"── {label} ──\n{prompt}" if prompts_sent else prompt)
        raw = _call_api(model, [{"role": "user", "content": prompt}],
                         _podcast_max_tokens(model, len(batch)), purpose="podcast")

        items, truncated = _parse_json_array_salvage(raw)
        if not items:
            log_progress(progress_key, f"{label}：AI 回复无法解析，本轮作废")
            return
        if truncated:
            log_progress(progress_key, f"{label}：AI 回复被截断，救回 {len(items)} 条")

        # Scan in order: not trusting the AI's target_word tag, only the actual
        # sentence content counts (same approach as briefing).
        got = 0
        drifted: list[str] = []
        for item in items:
            s_zh = (item.get("sentence_zh") or "").strip()
            if not s_zh:
                continue
            matched = next(
                (c for c in remaining
                 if any(_word_match(f, s_zh, lang) for f in forms_by_card[c["word_id"]])),
                None)
            if matched is None:
                continue          # no target word → drop (this mode allows no context sentences)
            if not lang_detect.looks_like_language(s_zh, lang):
                # #912: the material is nearly always in another language than
                # the deck's (a German book, an English podcast) and the model
                # follows it — writing a German sentence with the French target
                # word dropped in. _word_match happily accepts that (it only
                # looks for the word), so without this check the sentence went
                # straight into the story. The word stays in `remaining`, so the
                # missing-word rounds below simply ask for it again.
                drifted.append(matched["word_zh"])
                continue
            remaining.remove(matched)
            got += 1
            sentences.append({
                "word_ids": [matched["word_id"]],
                "sentence_zh": s_zh,
                "sentence_en": "",
                "concept_en": "",
                "concept_zh": "",
                # #634: the prompt now makes the model plan topic/anchor/tier in
                # reasoning_zh before writing — keep it, it shows in the card's
                # background popup like kahneman's does.
                "reasoning_zh": (item.get("reasoning_zh") or "").strip(),
                "source_url": source.get("url"),
                "source_title": source.get("title"),
                "tokens": [],
            })
        if drifted:
            log_progress(progress_key,
                         f"{label}：{len(drifted)} 句不是目标语言（写成了素材的语言），已丢弃："
                         + "、".join(drifted))
        log_progress(progress_key, f"{label}：拿到 {got} 句，还差 {len(remaining)} 个词")

    log_progress(progress_key, f"开始生成播客句子：{len(cards)} 个词，模型 {model}")

    # Keep re-requesting the words the model skipped until none are left
    # (issue #642). The old 3-round cap left plenty of words on the fallback
    # sentence 我学了X这个词。
    for round_no in range(1, MAX_PODCAST_ROUNDS + 1):
        if not remaining:
            break
        missing = "、".join(c["word_zh"] for c in remaining)
        if round_no == 1:
            hint = ""
            msg = f"生成播客句子…{attempt_label}"
            batches = [remaining]
        else:
            # #642: the retry used to resend the *identical* prompt, so the model
            # simply reproduced the same omissions. Name the skipped words and
            # relax topic coverage — with a handful of words left, "cover every
            # topic" is an instruction that cannot be satisfied.
            hint = (f"\n\n【补漏轮】上一轮你漏掉了这些词：{missing}。"
                    f"这一轮只需要为上面列出的每一个词各写一句话，一个都不能少。"
                    f"词少的时候不必覆盖素材里的所有话题，但每句仍然必须包含"
                    f"一个来自素材的专有名词。") if lang == "zh" else (
                    f"\n\nRETRY ROUND: you skipped these words last time: {missing}. "
                    f"Write one sentence for each of them — none may be missing. "
                    f"Every sentence must be written in "
                    f"{languages.get_lang_config(lang)['name_en']}, never in the "
                    f"language of the material (some of your last sentences were "
                    f"rejected for exactly that). "
                    f"With only a few words left you no longer have to cover every "
                    f"topic in the material, but each sentence must still name a "
                    f"proper noun or a hard datum taken from it.")
            msg = f"补漏 {len(remaining)} 个词（第{round_no}轮）…{attempt_label}"
            # Late rounds go one word per call: with only a few words left this
            # is the most reliable shape — the model has no room to "pick the
            # easy ones" and drop the rest.
            batches = ([[c] for c in remaining] if round_no >= PODCAST_SOLO_ROUND
                       else [list(remaining)])
        _set_progress(progress_key, phase="request", msg=msg,
                      percent=min(20 + round_no * 12, 90))
        if round_no > 1:
            log_progress(progress_key,
                         f"第{round_no}轮补漏"
                         f"{'（每词单独一次调用）' if round_no >= PODCAST_SOLO_ROUND else ''}"
                         f"：{missing}")
        for batch in batches:
            if not any(c in remaining for c in batch):
                continue          # already covered by an earlier batch this round
            _run_round(batch, hint, f"第{round_no}轮")

    # Per-word fallback so every card ends up with a sentence. After #642 this
    # only triggers when every round failed outright (API errors, censored
    # replies) — not merely because the model skipped a word.
    for card in remaining:
        log_progress(progress_key, f"⚠️ {card['word_zh']}：{MAX_PODCAST_ROUNDS} 轮都没写出句子，用兜底句")
        sentences.append({
            "word_ids": [card["word_id"]],
            # The Chinese filler sentence would be nonsense in a French deck;
            # for other languages fall back to the word itself, which is at
            # least honest about being a fallback (issue #806).
            "sentence_zh": (card.get("source_sentence")
                            or (f"我学了{card['word_zh']}这个词。" if lang == "zh"
                                else f"{card['word_zh']}.")),
            "sentence_en": "",
            "concept_en": "",
            "concept_zh": "",
            "reasoning_zh": "",
            "source_url": source.get("url"),
            "source_title": source.get("title"),
            "tokens": [],
        })

    _fill_translations(sentences, progress_key=progress_key, lang=lang)
    return sentences, "\n\n".join(prompts_sent)


_PODCAST_DETAIL_WORDS = {
    "short": "~150",
    "medium": "~300",
    "detailed": "900-1300",
}

_KNOWLEDGE_AD_FILTER_RULE = """Treat advertisements, sponsorship messages, affiliate
promotions, product pitches, and calls to purchase as non-content. Ignore them completely:
do not mention them or extract vocabulary from them in summary_de, summary_zh, words, or title_suggestion.
Keep legitimate discussion or criticism of advertising when advertising
is itself the source's subject."""


def build_podcast_summary_prompt(transcript: str, title: str, detail_level: str,
                                 for_notebooklm: bool = False) -> str:
    """Shared prompt builder for both the API summary path
    (summarize_podcast_transcript, gpt/DeepSeek) and the free NotebookLM
    chat.ask path (podcast._summarize_via_notebooklm, #510) — same JSON
    contract in both branches, so parse_podcast_summary_json below can parse
    either response the same way.

    `for_notebooklm` (#1040) switches to a much shorter instruction text and
    drops the inline transcript entirely. Production binary-search found that
    NotebookLM's chat.ask silently returns an empty stream (which notebooklm-py
    then reports as a misleading "wire format may have changed" parse error)
    once the prompt crosses roughly 4900 characters — and the *default* prompt's
    instructions alone already exceed that before the transcript is even added.
    Dropping the transcript here isn't a content loss: in the NotebookLM path
    the transcript is already uploaded and indexed as the chat's source
    (podcast._run_notebooklm_summary), so inlining it a second time was pure
    duplication and the main reason the prompt was so long. Keep the API and
    NotebookLM branches aligned on fixed content-policy rules even though their
    surrounding instructions differ."""
    words_target = _PODCAST_DETAIL_WORDS.get(detail_level, _PODCAST_DETAIL_WORDS["detailed"])

    if for_notebooklm:
        return f"""Summarize the attached transcript source for a German-speaking learner of
Chinese (HSK 4-5, learning towards HSK 6). Episode title: {title}
The source material may be in Chinese, German, English, or a mix — summarize
it regardless of its language. Output languages are fixed: summary_de is
always German, summary_zh is always Chinese.

{_KNOWLEDGE_AD_FILTER_RULE}

Tasks:
1. summary_de: German HTML summary, ~{words_target} words. Wrap each paragraph in
   <p>...</p>; each paragraph starts with ONE <b>...</b> lead sentence that
   summarizes it (someone reading only the bold sentences gets the full
   skeleton). Be concrete: real facts, numbers, names, arguments from the
   source — not generic. GERMAN ONLY: no Chinese characters or pinyin, not even
   in parentheses. Names of people/companies/institutions keep their original
   spelling. Add an approximate "(ca. MM:SS)" timestamp per major topic ONLY IF
   the source actually contains timestamps — never invent one. Wrap important
   vocabulary/terms/names in <strong>...</strong>.
2. summary_zh: the FULL Chinese translation of summary_de — same number of
   paragraphs, same order, same facts/numbers/names/arguments, nothing dropped
   or added. Same markup (<p> + <b> lead sentence per paragraph, paragraph N
   matches paragraph N). HSK 4-5 level: plain vocabulary, short sentences.
   Company/organization names in their Chinese form, without repeating the
   foreign name. No <strong> here.
3. words: 20-35 of the most important Chinese words/phrases from the source at
   HSK 5+, each with pinyin and a German definition.
4. title_suggestion: a short CHINESE title describing what this is actually
   about (people/event/argument) — like a real headline, not generic ("某人的
   视频"/"内容总结"). Max 15 characters, HSK 4-5. No quotes, no end punctuation.

Return ONLY a JSON object, no other text, no markdown fences:
{{
  "title_suggestion": "<简短中文标题，最多 15 字，HSK 4-5 水平>",
  "summary_de": "<German HTML summary: <p> paragraphs, each starting with a <b> lead sentence, <strong> highlights>",
  "summary_zh": "<德语总结的完整中文翻译：同样的 <p> 段落，每段首句用 <b> 包住，HSK 4-5 水平的简单中文>",
  "words": [
    {{"word": "词语", "pinyin": "cí yǔ", "definition_de": "kurze deutsche Definition", "hsk": 5}}
  ]
}}"""

    # Transcripts can be long (auto-captions of a 30-60min episode) — cap input
    # to keep the request within a reasonable token budget. Raised to 30000
    # (#541) so a "detailed" summary can actually cover the whole episode.
    excerpt = transcript[:30000]

    return f"""You are summarizing a podcast/video episode for a German-speaking learner of
Chinese (HSK 4-5 level, learning towards HSK 6).

Episode title: {title}

Transcript (auto/manual captions, may contain minor recognition errors). The transcript
language is WHATEVER the source material actually is — it may be Chinese, German, English,
or a mix (#651: this pipeline now also ingests YouTube videos, which are frequently German
or English). Do NOT assume it is Chinese. Regardless of the transcript's language, your two
summaries below have a FIXED output language each: summary_zh is always Chinese, summary_de
is always German — translate/summarize into those languages no matter what language the
source is in. For a German or English source, the Chinese summary IS the learning material
(that's the point — it lets Daniel read the content in Chinese even though the source wasn't).
{_KNOWLEDGE_AD_FILTER_RULE}

{excerpt}

Task:
1. Write a detailed German-language summary of what is discussed in the episode, so the
   listener understands the content before listening. Target length: {words_target} words.
   Structure it into multiple paragraphs, in the style of the table.media briefings:
   - Wrap every paragraph in <p>...</p> tags.
   - Each paragraph MUST begin with ONE lead sentence that summarizes the whole paragraph,
     wrapped in <b>...</b> tags. The remaining sentences of the paragraph give the details.
     Someone reading only the bold lead sentences must get the complete skeleton of the
     episode. Example paragraph:
     <p><b>Hinter den Enthüllungen stehen diverse problematische Anreize.</b> Dazu gehört
     ein exzessiver Fokus auf quantitativen Output. ...</p>
   Be concrete: include the specific facts, numbers,
   names and arguments actually mentioned in the episode — do not stay generic or vague.
   - Write it in GERMAN ONLY. No Chinese characters, no pinyin, not even in parentheses:
     no "Airbnb (爱彼迎)", no "Rezession (jīngjì shuāituì/经济衰退)". This text is what
     Daniel reads to understand the content; the Chinese vocabulary belongs in the Chinese
     summary and in the word list of Task 3, not sprinkled through the German prose.
     Names of people, companies and institutions keep their original spelling.
   - If (and ONLY if) the transcript contains timestamps, add an approximate timestamp in
     parentheses when you introduce each major topic, e.g. "(ca. 12:30)", so the listener can
     jump to it. If the transcript contains no timestamps, do NOT invent any.
   Wrap the most important vocabulary/terms/names in <strong>...</strong> HTML tags (these
   become the highlighted words in the email).
2. Translate that German summary into Chinese — in full. This is NOT a shorter teaser and
   NOT an independently written summary: it is the SAME text in Chinese. Same number of
   paragraphs, same order, same facts, numbers, names and arguments, nothing dropped and
   nothing added. It is shown above the German version so Daniel can read the whole episode
   summary in Chinese first.
   - Same markup: every paragraph wrapped in <p>...</p>, and each paragraph MUST begin with
     the translated lead sentence wrapped in <b>...</b>. Paragraph N of the Chinese text
     must correspond to paragraph N of the German text. Example paragraph:
     <p><b>这些丑闻背后是一套有问题的激励机制。</b>其中之一是过度看重论文数量。……</p>
   - Write it at HSK 4-5 level — his actual reading level. Use plain, common vocabulary and
     short sentences. This is a comprehension aid, not another study exercise, so do NOT
     reach for literary or specialist words where an everyday one works. Splitting one long
     German sentence into two short Chinese ones is fine — dropping its content is not.
   - Write company/organization names directly in their Chinese form ("爱彼迎"), without
     repeating the foreign name.
   - <strong> highlights are not needed here; keep only <p> and <b>.
3. Extract the 20-35 most important Chinese words/phrases from the transcript that are HSK
   level 5 or above (i.e. non-basic vocabulary Daniel would benefit from pre-learning). For
   each, give pinyin and a German definition.
4. Suggest a short CHINESE title that summarizes what this episode is actually ABOUT (the
   people, event or argument involved) — like a real article headline, not a generic label.
   Maximum 15 characters, written at HSK 4-5 level like summary_zh, since this is the title
   Daniel reads in the list. Do NOT write anything generic like "某人的视频", "Reel 总结" or
   "内容总结" — those carry zero information about the content. No quotes, no punctuation
   at the end.

Return ONLY a JSON object, no other text, no markdown fences:
{{
  "title_suggestion": "<简短中文标题，最多 15 字，HSK 4-5 水平>",
  "summary_de": "<German HTML summary: <p> paragraphs, each starting with a <b> lead sentence, <strong> highlights>",
  "summary_zh": "<德语总结的完整中文翻译：同样的 <p> 段落，每段首句用 <b> 包住，HSK 4-5 水平的简单中文>",
  "words": [
    {{"word": "词语", "pinyin": "cí yǔ", "definition_de": "kurze deutsche Definition", "hsk": 5}}
  ]
}}"""


def parse_podcast_summary_json(raw: str) -> dict:
    """Parse a podcast-summary JSON reply (shared by both the API path and
    the NotebookLM chat.ask path, #510). Strips NotebookLM-style citation
    markers like "[1]" before parsing — harmless no-op for plain API
    responses, which never contain them.

    Returns {"summary_zh": str, "summary_de": str, "words": [...], "title_suggestion": str};
    summary_de is "" and words is [] on any parse failure (mirrors the previous inline
    behavior in summarize_podcast_transcript).

    summary_zh (#631) is a bonus, not a requirement: an older model reply — or
    one that simply omitted the field — still yields a perfectly usable German
    summary, so callers gate success on summary_de alone and treat an empty
    summary_zh as "no Chinese intro this time".

    title_suggestion (#781) is the same kind of bonus: NotebookLM's chat.ask path
    and older prompt versions never produced it, so it defaults to "" on omission.
    Callers must keep gating success on summary_de alone — a missing title
    suggestion must never fail an otherwise-good summary.
    """
    raw = re.sub(r"\[\d+\]", "", raw)
    start, end = raw.find("{"), raw.rfind("}") + 1
    try:
        data = json.loads(raw[start:end]) if start != -1 and end != 0 else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        data = {}
    summary_de = (data.get("summary_de") or "").strip()
    summary_zh = (data.get("summary_zh") or "").strip()
    words = []
    for w in data.get("words") or []:
        word = (w.get("word") or "").strip()
        if not word:
            continue
        words.append({
            "word": word,
            "pinyin": (w.get("pinyin") or "").strip(),
            "definition_de": (w.get("definition_de") or "").strip(),
            "hsk": w.get("hsk") if isinstance(w.get("hsk"), int) else 5,
        })
    title_suggestion = (data.get("title_suggestion") or "").strip()
    return {"summary_zh": summary_zh, "summary_de": summary_de, "words": words,
            "title_suggestion": title_suggestion}


def summary_de_is_german(summary_de: str) -> bool:
    """False when a summary that is supposed to be German was in fact written
    in Chinese (#904).

    The summary prompt asks for German first and a Chinese translation second
    (#708), and the model occasionally answers with Chinese in *both* JSON
    fields. Nothing downstream could tell: a Chinese summary_de parses fine,
    passes the "summary_de is non-empty" success test, and — worst of all — is
    fed to knowledge/rendition.py as the German source text every other study
    language is translated from, which yields the unreadable pinyin soup that
    filed this issue.

    Judged purely on script, not on grammar: a real German summary carries no
    Chinese at all since #979 (and at most a handful of asides before that),
    while a summary actually written in Chinese sits far above the threshold —
    the gap is wide and empty (see zh_annotate's threshold)."""
    return zh_annotate.cjk_ratio(summary_de or "") < zh_annotate.NON_CHINESE_TEXT_MAX_CJK


def summarize_podcast_transcript(transcript: str, title: str,
                                 detail_level: str = "detailed",
                                 china_critical: bool = False) -> dict:
    """Podcast crawler (issue #479): one AI call that turns a raw Chinese
    transcript into a German summary + a list of HSK5+ vocabulary worth
    reviewing before listening.

    Uses DEFAULT_MODEL first. DeepSeek is an optional fallback for material
    that is not marked china_critical; the briefing model is another fallback.

    `china_critical` (#731) is the exception Daniel flags at paste time: for
    material critical of China, DeepSeek is the censorship-sensitive case
    after all, and it doesn't announce it — it quietly waters the summary
    down or refuses, and a watered-down summary still parses, so no fallback
    would ever trigger. The flag therefore drops DeepSeek from the candidate
    list entirely rather than merely reordering it.

    This is the "api" summarizer path — podcast.summarize() (#510) tries the
    free NotebookLM chat.ask path first when podcast_config.summarizer=auto,
    falling back to this function.

    Returns {"summary_de": str, "words": [{"word", "pinyin", "definition_de", "hsk"}]}.
    Falls back to an empty-ish result (summary_de note, words=[]) on any
    parse/API failure — callers store status='error' and move on, they don't
    crash the whole crawl run over one bad transcript.
    """
    prompt = build_podcast_summary_prompt(transcript, title, detail_level)

    candidates = [DEFAULT_MODEL]
    if os.environ.get("DEEPSEEK_API_KEY") and not china_critical:
        candidates.append("deepseek-v4-flash")
    fallback = resolve_briefing_model()
    if fallback not in candidates:
        candidates.append(fallback)
    primary = candidates[0]
    for model in candidates:
        try:
            raw = _call_api(model, [{"role": "user", "content": prompt}], 8192, purpose="podcast-summary")
            result = parse_podcast_summary_json(raw)
            if result["summary_de"] and not summary_de_is_german(result["summary_de"]):
                # Answered in Chinese instead of German (#904) — a fallback
                # model is exactly the right response, and letting it through
                # would poison every other language's rendition.
                logger.warning("summarize_podcast_transcript: summary_de is not German (%s)", model)
            elif result["summary_de"]:
                if model != primary:
                    logger.info("summarize_podcast_transcript: fell back to %s after %s failed", model, primary)
                return result
            else:
                logger.warning("summarize_podcast_transcript: empty summary_de in AI reply (%s)", model)
        except Exception as e:
            logger.warning("summarize_podcast_transcript failed on %s (%s)", model, e)
    return {"summary_zh": "", "summary_de": "", "words": []}


def correct_transcript_proper_nouns(transcript: str, title: str,
                                    source_name: str | None = None) -> str:
    """Correct high-confidence proper-noun ASR errors without rewriting prose.

    The model may only propose exact string replacements.  Applying those
    replacements locally, instead of accepting a rewritten transcript, keeps
    every unlisted word and punctuation mark byte-for-byte unchanged.  This is
    best-effort enrichment: API or parse failures return the original text.
    """
    if not transcript:
        return transcript

    context = f"Source/show: {source_name or '(unknown)'}\nEpisode title: {title or '(unknown)'}"
    prompt = (
        "Review this speech-to-text transcript only for clear proper-noun "
        "recognition errors, especially English company, person, product, and "
        "organization names embedded in Chinese. Do not correct grammar, "
        "wording, style, filler words, repetition, punctuation, or factual "
        "claims. When uncertain, make no change.\n\n"
        "Return ONLY a JSON array. Each item must be "
        '{"original":"exact text present in transcript",'
        '"corrected":"verified proper noun spelling"}. '
        "Return [] when there is no high-confidence correction. Never return "
        "the rewritten transcript.\n\n"
        f"{context}\n\nTranscript:\n{transcript}"
    )
    try:
        raw = _call_api(
            DEFAULT_MODEL,
            [{"role": "user", "content": prompt}],
            max_tokens=2048,
            purpose="transcript-proper-nouns",
        )
        start, end = raw.find("["), raw.rfind("]") + 1
        replacements = json.loads(raw[start:end]) if start != -1 and end != 0 else []
        if not isinstance(replacements, list):
            return transcript
    except Exception as e:
        logger.warning("correct_transcript_proper_nouns failed: %s", e)
        return transcript

    corrected = transcript
    for item in replacements[:50]:
        if not isinstance(item, dict):
            continue
        original = item.get("original")
        replacement = item.get("corrected")
        if not isinstance(original, str) or not isinstance(replacement, str):
            continue
        original, replacement = original.strip(), replacement.strip()
        if (not original or not replacement or original == replacement
                or len(original) > 120 or len(replacement) > 120
                or original not in corrected):
            continue
        corrected = corrected.replace(original, replacement)
    return corrected


# Only the head of the body is sent to the metadata extractor: title, author,
# outlet and date live in the first screenful of every article ever written,
# and feeding a 15000-char body to pull four short strings out of it is money
# burnt for nothing.
_METADATA_SAMPLE_CHARS = 3000


def extract_article_metadata(text: str) -> dict:
    """One cheap DeepSeek call (issue #833) to pull title/author/source
    URL/publication date out of a pasted article body, for the fields Daniel
    left blank in the paste form.

    Returns a dict with any subset of {"title", "author", "source_url",
    "published_at"} — keys the model couldn't find are simply absent.

    Returns {} on ANY failure (empty text, API error, unparseable reply)
    rather than raising: this is a convenience on top of an article body the
    user already handed us, and losing the whole paste because a nice-to-have
    title lookup failed would be absurd. Same contract as translate_title.

    published_at is only returned when it parses as YYYY-MM-DD — models
    happily answer "last Wednesday" or "März 2024", and a junk date in the
    column is worse than no date.
    """
    text = (text or "").strip()
    if not text:
        return {}
    sample = text[:_METADATA_SAMPLE_CHARS]
    prompt = (
        "Extract bibliographic metadata from the beginning of this article. "
        "Reply with ONLY a JSON object, no markdown fences, no explanation:\n"
        '{"title": "...", "author": "...", "source_url": "...", "published_at": "YYYY-MM-DD"}\n'
        "Use null for anything that is not clearly stated in the text — do NOT "
        "guess an author, a URL or a date, and do not invent a title that is "
        "not there. The title must be the article's own headline, copied "
        "verbatim in its original language.\n\n"
        f"Article:\n{sample}"
    )
    try:
        raw = _call_api(DEFAULT_MODEL, [{"role": "user", "content": prompt}], 300,
                        purpose="knowledge-metadata")
    except Exception as e:
        logger.warning("extract_article_metadata: AI call failed: %s", e)
        return {}

    start, end = raw.find("{"), raw.rfind("}") + 1
    try:
        data = json.loads(raw[start:end]) if start != -1 and end != 0 else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        logger.warning("extract_article_metadata: could not parse reply: %s", raw[:200])
        return {}
    if not isinstance(data, dict):
        return {}

    out = {}
    for key in ("title", "author", "source_url"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()
    published = data.get("published_at")
    if isinstance(published, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", published.strip()):
        out["published_at"] = published.strip()
    return out


# The chapter's source_text is book_pages HTML (<p> paragraphs); the prompt
# wants prose, and the tags would just eat into the character budget.
_HTML_TAG_RE = re.compile(r"<[^>]+>")
# ~40k German chars for a Kahneman-length chapter is normal; DeepSeek's
# context handles far more, but there's no reason to pay for a whole book
# if a chapter ever comes out unexpectedly huge.
_CHAPTER_SOURCE_CHARS = 60000

BOOK_CHAPTER_SUMMARY_PROMPT = """你在为一个中文学习者的读书笔记系统整理书籍章节摘要，
结构必须和 Kahneman《思考，快与慢》的章节摘要完全一致。

书名：{book_title}
章节标记：{chapter_label}

下面是这一章的原文（德语或英语）：
---
{text}
---

只返回一个 JSON 对象，不要 markdown 代码块，不要任何解释：
{{"title_zh": "中文章节标题", "title_en": "英文章节标题（若原文本身是英文可直接照抄标题）",
  "concept_zh": "一句话核心观点，不超过60个汉字",
  "summary_zh": "300到500字的详细中文摘要，讲清本章的论点、举例和结论",
  "examples_zh": ["从原文翻译的代表性句子1（不超过30个汉字）", "句子2", "句子3"]}}

要求：
- summary_zh 必须是连贯的一段中文，覆盖本章的核心论点、关键例子/实验、结论，不要分点罗列。
- concept_zh 是全章浓缩成的一句话观点，不是标题，不超过60个汉字。
- examples_zh 给 2 到 4 句，是从原文（德语/英语）翻译成中文的代表性句子或金句，每句不超过30个汉字，
  不要逐字直译，要读起来像地道中文。
- 全部输出用中文（title_en 除外）。"""


def summarize_book_chapter(text: str, *, book_title: str, chapter_label: str,
                           model: str | None = None) -> dict:
    """One DeepSeek call (#864) to summarize a book chapter into the same
    shape as data/kahneman_chapters.json: title_zh/title_en/concept_zh/
    summary_zh/examples_zh.

    Raises ValueError if the reply doesn't parse into that shape — routes/
    books.py stores nothing and marks the chapter status='error' on failure,
    same contract as dictionary_lookup(). A half-written chapter summary
    (e.g. concept_zh but no summary_zh) would show up in the reader as a
    a plausible-looking but broken concept card, which is worse than an
    explicit error.
    """
    use_model = model or DEFAULT_MODEL
    plain = _HTML_TAG_RE.sub(" ", text or "").strip()
    if not plain:
        raise ValueError("summarize_book_chapter: chapter has no source text")
    sample = plain[:_CHAPTER_SOURCE_CHARS]

    prompt = BOOK_CHAPTER_SUMMARY_PROMPT.format(
        book_title=book_title, chapter_label=chapter_label or book_title, text=sample)

    logger.info("[%s] summarize_book_chapter: %s / %s", use_model, book_title, chapter_label)
    raw = _call_api(use_model, [{"role": "user", "content": prompt}], max_tokens=2000,
                    purpose="book-chapter-summary", thinking=False)

    stripped = _strip_code_fence(raw).strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as e:
        raise ValueError(
            f"summarize_book_chapter: could not parse AI response as JSON: {e}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    if not isinstance(data, dict):
        raise ValueError(
            f"summarize_book_chapter: expected a JSON object, got {type(data).__name__}. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )

    summary_zh = data.get("summary_zh")
    concept_zh = data.get("concept_zh")
    if not isinstance(summary_zh, str) or not summary_zh.strip():
        raise ValueError(
            f"summarize_book_chapter: missing non-empty 'summary_zh'. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )
    if not isinstance(concept_zh, str) or not concept_zh.strip():
        raise ValueError(
            f"summarize_book_chapter: missing non-empty 'concept_zh'. "
            f"Raw response (first 500 chars): {raw[:500]!r}"
        )

    examples = data.get("examples_zh")
    examples_zh = [e for e in examples if isinstance(e, str) and e.strip()] if isinstance(examples, list) else []

    return {
        "title_zh": (data.get("title_zh") or "").strip(),
        "title_en": (data.get("title_en") or "").strip(),
        "concept_zh": concept_zh.strip(),
        "summary_zh": summary_zh.strip(),
        "examples_zh": examples_zh,
    }


def translate_title(title: str) -> str | None:
    """One cheap DeepSeek call (issue #651) to translate a non-English episode
    title into English, stored in podcast_episodes.title_en — YouTube videos
    frequently have Chinese/German titles and the podcast manager UI wants a
    consistent English column to scan. Returns None on any failure (empty
    title, API error, empty reply) rather than raising — a missing title_en
    must never fail episode processing, it's a cosmetic nicety."""
    title = (title or "").strip()
    if not title:
        return None
    prompt = (
        "Translate this podcast/video episode title into natural English. "
        "Reply with ONLY the translated title, no quotes, no explanation, "
        "no markdown. If it is already English, reply with it unchanged.\n\n"
        f"Title: {title}"
    )
    try:
        raw = _call_api(DEFAULT_MODEL, [{"role": "user", "content": prompt}], 200,
                         purpose="podcast-title-translate")
    except Exception as e:
        logger.warning("translate_title failed for %r: %s", title, e)
        return None
    raw = raw.strip().strip('"').strip("'")
    return raw or None


def estimate_story_tokens(num_cards: int) -> int:
    """Rough token estimate for generating a story with num_cards words.

    Input:  ~200 base + 13 tokens/card
    Output: ~75 tokens/card + 100 overhead
    """
    return 200 + 13 * num_cards + 75 * num_cards + 100


def get_deepseek_balance() -> dict | None:
    """Fetch the current DeepSeek account balance (issue #508 — a 'real anchor'
    shown alongside the estimated cost breakdown in the API Costs modal).

    Returns {"balance": str, "currency": str} or None if the key isn't
    configured or the request fails for any reason. This is a nice-to-have —
    it must never raise or block the cost modal from rendering.
    """
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        return None
    try:
        import urllib.request

        req = urllib.request.Request(
            "https://api.deepseek.com/user/balance",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
        info = (data.get("balance_infos") or [{}])[0]
        balance = info.get("total_balance")
        currency = info.get("currency")
        if balance is None or currency is None:
            return None
        return {"balance": balance, "currency": currency}
    except Exception as e:
        logger.debug("get_deepseek_balance failed: %s", e)
        return None


def _get_alibaba_balance() -> dict | None:
    """Fetch the Alibaba Cloud account balance via the BSS OpenAPI
    QueryAccountBalance action (issue #580), signed with the classic RPC
    HMAC-SHA1 scheme — stdlib only, no alibabacloud_bssopenapi dependency.

    Reuses the Tingwu AccessKey pair (ALIBABA_CLOUD_ACCESS_KEY_ID/SECRET).
    Tries the international endpoint first (Daniel's account uses
    dashscope-intl), then the mainland one. Returns {"balance", "currency"}
    or None — never raises (nice-to-have, same contract as DeepSeek)."""
    ak = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_ID")
    sk = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
    if not (ak and sk):
        return None
    import base64
    import hashlib
    import hmac
    import urllib.parse
    import urllib.request
    import uuid
    from datetime import datetime, timezone

    params = {
        "Action": "QueryAccountBalance",
        "Version": "2017-12-14",
        "Format": "JSON",
        "AccessKeyId": ak,
        "SignatureMethod": "HMAC-SHA1",
        "SignatureVersion": "1.0",
        "SignatureNonce": uuid.uuid4().hex,
        "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    def _pct(s: str) -> str:
        return urllib.parse.quote(str(s), safe="-_.~")

    canonical = "&".join(f"{_pct(k)}={_pct(v)}" for k, v in sorted(params.items()))
    string_to_sign = "GET&%2F&" + _pct(canonical)
    params["Signature"] = base64.b64encode(
        hmac.new((sk + "&").encode(), string_to_sign.encode(), hashlib.sha1).digest()
    ).decode()
    query = urllib.parse.urlencode(params)
    # The signature covers only the query string, not the host — one signature
    # works for both endpoints.
    for host in ("business.ap-southeast-1.aliyuncs.com", "business.aliyuncs.com"):
        try:
            with urllib.request.urlopen(f"https://{host}/?{query}", timeout=5) as resp:
                data = json.loads(resp.read())
            d = data.get("Data") or {}
            if d.get("AvailableAmount") is not None:
                return {"balance": d["AvailableAmount"], "currency": d.get("Currency") or "CNY"}
        except Exception as e:
            logger.debug("alibaba balance via %s failed: %s", host, e)
    return None


# Provider-balance cache (issue #580): the fetches block the cost modal, so a
# 5-minute cache keeps repeat opens instant. Balances only change when Daniel
# tops up or generates something — staleness is harmless.
_balance_cache: dict = {"at": 0.0, "data": None}
_BALANCE_CACHE_TTL_SECONDS = 300


def get_provider_balances() -> list[dict]:
    """Balance rows for every configured AI provider (issue #580).

    Row shape: {"provider": str, "balance": str|None, "currency": str|None,
    "unsupported": bool, "note": str|None, "console_label": str|None,
    "console_url": str|None}. Providers whose key isn't
    configured are omitted; providers with no balance API (OpenAI, Anthropic,
    Zhipu) get unsupported=True with a pointer to their console. Fetch
    failures show balance=None so the frontend can say "unavailable"."""
    import time as _time
    now = _time.time()
    if _balance_cache["data"] is not None and now - _balance_cache["at"] < _BALANCE_CACHE_TTL_SECONDS:
        return _balance_cache["data"]

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_ds = ex.submit(get_deepseek_balance)
        f_ali = ex.submit(_get_alibaba_balance)
        ds, ali = f_ds.result(), f_ali.result()

    rows: list[dict] = []

    def _row(provider: str, balance: dict | None = None, note: str | None = None,
             unsupported: bool = False, console_label: str | None = None,
             console_url: str | None = None) -> dict:
        return {"provider": provider,
                "balance": (balance or {}).get("balance"),
                "currency": (balance or {}).get("currency"),
                "unsupported": unsupported, "note": note,
                "console_label": console_label, "console_url": console_url}

    if os.environ.get("DEEPSEEK_API_KEY"):
        rows.append(_row("DeepSeek", ds))
    if os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_ID"):
        rows.append(_row("Alibaba", ali))
    if os.environ.get("ZHIPU_API_KEY"):
        rows.append(_row("Zhipu", unsupported=True, note="no balance API",
                         console_label="bigmodel.cn console",
                         console_url="https://bigmodel.cn/usercenter/proj-mgmt/apikeys"))
    if os.environ.get("OPENAI_API_KEY"):
        rows.append(_row("OpenAI", unsupported=True, note="no balance API",
                         console_label="platform.openai.com",
                         console_url="https://platform.openai.com/settings/organization/billing/overview"))
    if os.environ.get("ANTHROPIC_API_KEY"):
        rows.append(_row("Anthropic", unsupported=True, note="no balance API",
                         console_label="console.anthropic.com",
                         console_url="https://console.anthropic.com/settings/billing"))

    _balance_cache.update(at=now, data=rows)
    return rows


# ── Chat about a knowledge item (#945) ──────────────────────────────────────
# Follow-up questions about a podcast/video/article Daniel just read, with the
# material as context. Free-form text out, not JSON: this is a conversation,
# and forcing a schema on it would only get in the way.

KNOWLEDGE_CHAT_PROMPT = """You are helping Daniel understand a text he has just read.

Here is the material (title: {title}):

--- BEGIN MATERIAL ---
{material}
--- END MATERIAL ---

Rules for every answer you give in this conversation:
- Answer in the SAME LANGUAGE the question is written in. German question,
  German answer; Chinese question, Chinese answer. Never switch languages on
  your own.
- Ground your answers in the material above. If the material does not say so,
  say that plainly instead of inventing an answer; you may then answer from
  general knowledge as long as you mark it as such.
- Be concise: a few sentences unless he asks for more. Plain text, no
  Markdown headings or tables.

His question: {question}"""


def chat_about_material(material: str, title: str, history: list[dict],
                        question: str, model: str | None = None) -> tuple[str, str]:
    """One turn of the knowledge-item chat (#945). Returns (answer, model used).

    `history` is the stored conversation, oldest first, as
    [{"role": "user"|"assistant", "content": str}, ...]. The material and the
    rules ride in the FIRST user message rather than a system message: nothing
    else in this module uses a system role, and Anthropic's messages.create()
    takes `system` as its own parameter — a system-role entry inside `messages`
    would break every claude-* model while quietly working on the
    OpenAI-compatible ones.

    Raises ValueError on an empty reply: an empty assistant bubble stored in
    the history is worse than an error the caller can show and let him retry.
    """
    use_model = model or DEFAULT_MODEL
    first_user = KNOWLEDGE_CHAT_PROMPT.format(
        title=title or "(untitled)", material=material,
        question=(history[0]["content"] if history else question),
    )
    messages = [{"role": "user", "content": first_user}]
    # history[0] is already baked into first_user above, so replay from [1:].
    for msg in history[1:]:
        role = "assistant" if msg.get("role") == "assistant" else "user"
        messages.append({"role": role, "content": msg.get("content", "")})
    if history:
        messages.append({"role": "user", "content": question})

    logger.info("[%s] knowledge chat: %d prior message(s), material %d chars",
                use_model, len(history), len(material))
    raw = _call_api(use_model, messages, max_tokens=2000,
                    purpose="knowledge_chat", thinking=False)
    answer = (raw or "").strip()
    if not answer:
        raise ValueError("the model returned an empty answer")
    return answer, use_model


# Tag vocabulary limits (#938). Few enough to stay a filter rather than a
# second copy of the summary; many enough that one item can sit in more than
# one bucket.
_TAG_MIN, _TAG_MAX = 3, 6
_TAG_MAX_CHARS = 40
# How many existing tags to show the model. All of them would eventually blow
# past the prompt budget, and the long tail is exactly the part it should not
# be reaching for anyway.
_TAG_VOCAB_LIMIT = 60


def extract_knowledge_tags(title: str, summary_de: str,
                           existing_tags: list[str] | None = None) -> list[str]:
    """One cheap DeepSeek call (#938) proposing 3-6 topic tags for a piece of
    knowledge-base material.

    Fed the TITLE and the GERMAN SUMMARY, never the full transcript: the topic
    is in the summary, and shipping tens of thousands of words to get six
    German nouns back is paying for nothing (same reasoning as #833's 3000-char
    sample).

    `existing_tags` is the library's current vocabulary, handed to the model
    with an explicit instruction to reuse it. Without that, a tagger reliably
    invents `Klimawandel`, `Klima` and `Klimapolitik` for three articles about
    the same thing — and a filter bar where each of three near-identical tags
    holds a third of the material is worse than no tags at all.

    Returns [] on ANY failure (no summary, API error, unparseable reply) rather
    than raising — same contract as translate_title and
    extract_article_metadata. Losing a fully summarized item over a
    nice-to-have tag list would be absurd.
    """
    summary_de = (summary_de or "").strip()
    if not summary_de:
        return []

    vocab = [t for t in (existing_tags or []) if t][:_TAG_VOCAB_LIMIT]
    vocab_block = (
        "Tags that already exist in the library — REUSE one of these whenever it "
        "fits, and do not invent a near-synonym of one (no 'Klima' next to an "
        f"existing 'Klimawandel'):\n{', '.join(vocab)}\n\n" if vocab else "")

    prompt = (
        f"Assign {_TAG_MIN}-{_TAG_MAX} topic tags to this material.\n\n"
        "Rules:\n"
        "- German nouns, singular, capitalized (Politik, Wirtschaft, Sprachenlernen).\n"
        "- BROAD subject areas that will group many items together over time — "
        "not one-off proper nouns, not people's names, not the specific event "
        "this piece is about.\n"
        "- Reply with ONLY a JSON array of strings, no markdown fences, no "
        'explanation: ["Politik", "Wirtschaft"]\n\n'
        f"{vocab_block}"
        f"Title: {title or '(untitled)'}\n\n"
        f"Summary:\n{summary_de[:4000]}"
    )
    try:
        raw = _call_api(DEFAULT_MODEL, [{"role": "user", "content": prompt}], 200,
                        purpose="knowledge-tags")
    except Exception as e:
        logger.warning("extract_knowledge_tags: AI call failed: %s", e)
        return []

    # Slice between the outermost brackets: this both strips markdown fences
    # and recovers the array out of a {"tags": [...]} wrapper, which models
    # produce however plainly the prompt asks for a bare array. The tags are
    # right there — throwing the answer away over its packaging would be silly.
    start, end = raw.find("["), raw.rfind("]") + 1
    try:
        data = json.loads(raw[start:end]) if start != -1 and end != 0 else []
    except (TypeError, ValueError, json.JSONDecodeError):
        logger.warning("extract_knowledge_tags: could not parse reply: %s", raw[:200])
        return []
    if not isinstance(data, list):
        return []

    out: list[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        tag = item.strip().strip('#').strip()
        # A "tag" the length of a sentence is the model answering the wrong
        # question; it would also wreck every list row it lands on.
        if not tag or len(tag) > _TAG_MAX_CHARS or tag.casefold() in seen:
            continue
        seen.add(tag.casefold())
        out.append(tag)
        if len(out) >= _TAG_MAX:
            break
    return out
