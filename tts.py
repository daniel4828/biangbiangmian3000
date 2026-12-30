"""
Text-to-speech wrapper using edge-tts. Audio is played in the browser
(/api/tts-file + <audio>); there is no server-side playback.

preload()          — pre-generate audio in background without playing
preload_all_async()— pre-generate a batch in parallel; awaitable

Cache strategy: files in data/tts/<sha256(text)>.mp3, kept for 7 days (#1752)
  - Survives server restarts; audio in use is never generated twice
  - Atomic write (tmp → rename) prevents partial files
  - Every use refreshes the file's mtime (at most once a day); the daily cron
    scripts/prune_tts_cache.py deletes files not used for CACHE_DAYS days
  - Per-path single-flight lock (#1181): concurrent requests for the same
    uncached sentence (e.g. the frontend's bulk fetch racing preload_all_async)
    serialize on one generation instead of two coroutines racing to write the
    same tmp file and rename it out from under each other
"""

import asyncio
import hashlib
import logging
import os
import threading
import time
import uuid
import weakref

import edge_tts

import account_state
import languages
import limits
from offline import is_offline

# Bypass system proxy (e.g. Shadowrocket in China) for edge-tts WebSocket connections.
# The VPN tunnel routes traffic at the network level, so direct connections work fine.
os.environ.setdefault("NO_PROXY", "*")
os.environ.setdefault("no_proxy", "*")

logger = logging.getLogger(__name__)

VOICE = "zh-CN-XiaoxiaoNeural"
TTS_CACHE_DIR = "data/tts"

# The cache is deliberately SHARED between accounts (#1748, T40): the path is a
# hash of text+voice, i.e. a pure language resource without any account data.

# Audio not used for this many days is deleted by scripts/prune_tts_cache.py (#1752).
CACHE_DAYS = 7
_TOUCH_AFTER_S = 24 * 3600  # refresh mtime on use at most once a day

# Per-session TTS progress: key → {"done": int, "total": int}. Keys embed deck
# ids, which collide between accounts, so this is account-scoped (#1748, T40).
_preload_progress = account_state.ScopedDict()


# Wählbare Stimmen pro Lernsprache (Einstellungen → Voices). Die gewählte
# Stimme steht in app_settings `tts_voice_<lang>`; leer/unbekannt = Standard
# aus languages.py. Andere Stimme = anderer Cache-Pfad (Präfix), alte Dateien
# bleiben, neue Audios werden mit der neuen Stimme erzeugt.
VOICE_OPTIONS: dict[str, list[tuple[str, str]]] = {
    "zh": [
        ("zh-CN-XiaoxiaoNeural", "Xiaoxiao – Festland, Frau"),
        ("zh-CN-XiaoyiNeural", "Xiaoyi – Festland, Frau"),
        ("zh-CN-YunxiNeural", "Yunxi – Festland, Mann"),
        ("zh-CN-YunjianNeural", "Yunjian – Festland, Mann"),
        ("zh-CN-YunyangNeural", "Yunyang – Festland, Mann (Nachrichten)"),
        ("zh-CN-YunxiaNeural", "Yunxia – Festland, Junge"),
        ("zh-CN-liaoning-XiaobeiNeural", "Xiaobei – Liaoning (Nordosten), Frau"),
        ("zh-CN-shaanxi-XiaoniNeural", "Xiaoni – Shaanxi, Frau"),
        ("zh-TW-HsiaoChenNeural", "HsiaoChen – Taiwan, Frau"),
        ("zh-TW-HsiaoYuNeural", "HsiaoYu – Taiwan, Frau"),
        ("zh-TW-YunJheNeural", "YunJhe – Taiwan, Mann"),
    ],
    "en": [
        ("en-GB-SoniaNeural", "Sonia – Großbritannien, Frau"),
        ("en-GB-RyanNeural", "Ryan – Großbritannien, Mann"),
        ("en-US-JennyNeural", "Jenny – USA, Frau"),
        ("en-US-GuyNeural", "Guy – USA, Mann"),
    ],
    "es": [
        ("es-DO-RamonaNeural", "Ramona – Dominikanische Republik, Frau"),
        ("es-DO-EmilioNeural", "Emilio – Dominikanische Republik, Mann"),
        ("es-ES-ElviraNeural", "Elvira – Spanien, Frau"),
        ("es-ES-AlvaroNeural", "Álvaro – Spanien, Mann"),
        ("es-MX-DaliaNeural", "Dalia – Mexiko, Frau"),
        ("es-MX-JorgeNeural", "Jorge – Mexiko, Mann"),
        ("es-CU-BelkysNeural", "Belkys – Kuba, Frau"),
        ("es-CU-ManuelNeural", "Manuel – Kuba, Mann"),
        ("es-PR-KarinaNeural", "Karina – Puerto Rico, Frau"),
        ("es-PR-VictorNeural", "Víctor – Puerto Rico, Mann"),
        ("es-CO-SalomeNeural", "Salomé – Kolumbien, Frau"),
        ("es-CO-GonzaloNeural", "Gonzalo – Kolumbien, Mann"),
        ("es-VE-PaolaNeural", "Paola – Venezuela, Frau"),
        ("es-AR-ElenaNeural", "Elena – Argentinien, Frau"),
        ("es-AR-TomasNeural", "Tomás – Argentinien, Mann"),
        ("es-CL-CatalinaNeural", "Catalina – Chile, Frau"),
        ("es-PE-CamilaNeural", "Camila – Peru, Frau"),
        ("es-US-PalomaNeural", "Paloma – USA, Frau"),
    ],
    "fr": [
        ("fr-FR-DeniseNeural", "Denise – Frankreich, Frau"),
        ("fr-FR-EloiseNeural", "Éloise – Frankreich, Mädchen"),
        ("fr-FR-HenriNeural", "Henri – Frankreich, Mann"),
        ("fr-FR-VivienneMultilingualNeural", "Vivienne – Frankreich, Frau"),
        ("fr-FR-RemyMultilingualNeural", "Rémy – Frankreich, Mann"),
        ("fr-BE-CharlineNeural", "Charline – Belgien, Frau"),
        ("fr-BE-GerardNeural", "Gérard – Belgien, Mann"),
        ("fr-CH-ArianeNeural", "Ariane – Schweiz, Frau"),
        ("fr-CH-FabriceNeural", "Fabrice – Schweiz, Mann"),
        ("fr-CA-SylvieNeural", "Sylvie – Kanada, Frau"),
        ("fr-CA-AntoineNeural", "Antoine – Kanada, Mann"),
    ],
}


def voice_setting_key(lang: str) -> str:
    return f"tts_voice_{lang}"


def voice_for(lang: str = "zh") -> str:
    """Effektive edge-tts-Stimme einer Lernsprache; wirft nie."""
    default = languages.get_lang_config(lang)["tts_voice"]
    allowed = {v for v, _ in VOICE_OPTIONS.get(lang, [])}
    if not allowed:
        return default
    try:
        import database
        chosen = database.get_app_setting(voice_setting_key(lang)) or ""
    except Exception:
        return default
    return chosen if chosen in allowed else default


def _cache_path(text: str, voice: str = VOICE) -> str:
    # Keep the existing key formula for the zh default voice so the pre-existing
    # cache stays valid; other voices get a voice-prefixed key to avoid collisions.
    if voice == VOICE:
        key = hashlib.sha256(text.encode()).hexdigest()
    else:
        key = hashlib.sha256(f"{voice}|{text}".encode()).hexdigest()
    return os.path.join(TTS_CACHE_DIR, f"{key}.mp3")


def _hit(path: str) -> bool:
    """True if the cached file exists. Marks it as used (mtime) so the daily
    prune keeps audio that is still played (#1752)."""
    try:
        mtime = os.stat(path).st_mtime
    except FileNotFoundError:
        return False
    now = time.time()
    if now - mtime > _TOUCH_AFTER_S:
        try:
            os.utime(path, (now, now))
        except OSError as e:  # read-only cache (offline copy): still a hit
            logger.debug("tts  could not refresh mtime: %s", e)
    return True


def prune_cache(days: int = CACHE_DAYS, cache_dir: str | None = None) -> tuple[int, int]:
    """Delete cached mp3 files not used for `days` days. Returns
    (files deleted, bytes freed). Leftover .tmp files older than a day go too."""
    cache_dir = cache_dir or TTS_CACHE_DIR
    now = time.time()
    cutoff = now - days * 86400
    deleted = freed = 0
    try:
        names = os.listdir(cache_dir)
    except FileNotFoundError:
        return 0, 0
    for name in names:
        path = os.path.join(cache_dir, name)
        limit = cutoff if name.endswith(".mp3") else (now - 86400 if name.endswith(".tmp") else None)
        if limit is None:
            continue
        try:
            st = os.stat(path)
            if st.st_mtime < limit:
                os.unlink(path)
                deleted += 1
                freed += st.st_size
        except FileNotFoundError:
            continue
    return deleted, freed


class NotCachedOffline(Exception):
    """Offline mode + cache miss — the audio simply doesn't exist here (#612)."""


# Per-event-loop map of path → generation lock (#1181). preload() runs its own
# asyncio.run() in a background thread, i.e. a separate event loop from the
# one serving requests — an asyncio.Lock created on one loop raises if awaited
# on another, so locks must never be shared across loops. Keying the outer map
# by the running loop (via a WeakKeyDictionary so it's cleaned up when a loop
# is discarded) keeps each loop's locks isolated.
_gen_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]]" = \
    weakref.WeakKeyDictionary()


def _lock_for(path: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    locks = _gen_locks.setdefault(loop, {})
    lock = locks.get(path)
    if lock is None:
        lock = locks[path] = asyncio.Lock()
    return lock


async def _ensure_cached(text: str, voice: str = VOICE) -> str:
    """Return path to mp3 for text, generating via edge-tts if not on disk.

    In offline mode a cache miss raises NotCachedOffline instead: opening an
    edge-tts WebSocket with no network would hang until its timeout and stall
    the request, so a miss has to fail immediately.

    Concurrent callers for the same uncached text serialize on a per-path
    lock (#1181) — otherwise two coroutines generating the same sentence at
    once (e.g. the frontend's bulk tts-file fetch racing preload_all_async)
    share one tmp filename and race each other's save()/rename(), and the
    loser finds its tmp file already moved out from under it.
    """
    path = _cache_path(text, voice)
    if _hit(path):
        return path

    if is_offline():
        logger.info("tts  offline cache MISS (%d chars) — no audio available", len(text))
        raise NotCachedOffline(text)

    loop = asyncio.get_running_loop()
    lock = _lock_for(path)
    async with lock:
        # Re-check now that we hold the lock — an earlier waiter may have
        # just finished generating this exact file.
        if _hit(path):
            _gen_locks.get(loop, {}).pop(path, None)
            return path

        # Daily new-speech limit of non-owner accounts (#1748, T43). Only a real
        # synthesis is checked and counted; cached audio never reaches this line.
        limits.check_tts_chars(len(text))

        os.makedirs(TTS_CACHE_DIR, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        logger.debug("tts  generating %r → %s", text[:30], os.path.basename(path))
        communicate = edge_tts.Communicate(text, voice)
        try:
            await communicate.save(tmp)
            if not os.path.exists(tmp):
                raise RuntimeError("edge-tts produced no output")
            os.replace(tmp, path)   # atomic: no partial files visible to readers
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            _gen_locks.get(loop, {}).pop(path, None)
            raise
        _gen_locks.get(loop, {}).pop(path, None)
        limits.record_tts_chars(len(text))
        logger.debug("tts  cached     %s", os.path.basename(path))
        return path


_TTS_CONCURRENCY = 12   # max parallel edge-tts connections
_TTS_TIMEOUT = 20.0     # seconds per sentence before giving up


async def preload_all_async(texts: list[str], progress_key: str | None = None,
                            lang: str = "zh") -> None:
    """Pre-generate audio for all texts with bounded concurrency. Awaitable — blocks until done.

    If progress_key is given, updates _preload_progress[progress_key] as each
    sentence finishes so callers can poll for live progress.
    """
    voice = voice_for(lang)
    total = len(texts)
    missing = [t for t in texts if not _hit(_cache_path(t, voice))]
    already_cached = total - len(missing)

    if progress_key is not None:
        _preload_progress[progress_key] = {"done": already_cached, "total": total}

    if not missing:
        logger.info("tts  all %d sentences already cached", total)
        if progress_key is not None:
            _preload_progress[progress_key]["done"] = total
        return

    if is_offline():
        # Nothing to generate without a network. Report the batch as finished
        # so the frontend's progress poll doesn't spin — the uncached
        # sentences just play silently (issue #612).
        logger.info("tts  offline — %d/%d sentences have no cached audio, skipping",
                    len(missing), total)
        if progress_key is not None:
            _preload_progress[progress_key]["done"] = total
        return

    logger.info("tts  generating %d/%d sentences (rest cached), concurrency=%d",
                len(missing), total, _TTS_CONCURRENCY)
    done_count = already_cached
    sem = asyncio.Semaphore(_TTS_CONCURRENCY)

    async def _cached_with_progress(text: str) -> str:
        nonlocal done_count
        async with sem:
            try:
                result = await asyncio.wait_for(_ensure_cached(text, voice), timeout=_TTS_TIMEOUT)
            except asyncio.TimeoutError:
                logger.warning("tts  timeout after %.0fs (%d chars)", _TTS_TIMEOUT, len(text))
                if progress_key is not None:
                    _preload_progress[progress_key]["error"] = "Audio timeout — skipped some sentences"
                done_count += 1
                if progress_key is not None:
                    _preload_progress[progress_key]["done"] = done_count
                return ""
            except Exception as e:
                logger.warning("tts  failed for sentence: %s", type(e).__name__)
                if progress_key is not None:
                    _preload_progress[progress_key]["error"] = f"Audio failed: {str(e)[:60]}"
                done_count += 1
                if progress_key is not None:
                    _preload_progress[progress_key]["done"] = done_count
                return ""
        done_count += 1
        if progress_key is not None:
            _preload_progress[progress_key]["done"] = done_count
        return result

    await asyncio.gather(*[_cached_with_progress(t) for t in missing])
    if progress_key is not None:
        _preload_progress[progress_key]["done"] = total


def preload(text: str, lang: str = "zh") -> None:
    """Fire-and-forget single-item preload (background thread)."""
    if is_offline():
        return
    voice = voice_for(lang)
    # With the caller's account (#1748, review finding): the per-account speech
    # limit (limits.check_tts_chars) only applies when the account is known.
    import account_context
    account_context.spawn(lambda: asyncio.run(_ensure_cached(text, voice)))


# Voices for languages that are NOT learning languages (issue #1017). German
# belongs here and not in `languages.py`: that registry drives /api/langs, the
# deck trees and the home tab bar, so adding de there would make a German deck
# tree appear. The gloss-reading mode needs a German voice and nothing else.
GLOSS_VOICES = {"de": "de-DE-KatjaNeural"}


async def get_cached_path(text: str, lang: str = "zh") -> str:
    """Return local mp3 path for text, generating via edge-tts if not cached."""
    voice = GLOSS_VOICES.get(lang) or voice_for(lang)
    return await _ensure_cached(text, voice)
