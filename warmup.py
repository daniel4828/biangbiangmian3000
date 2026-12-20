"""Background warm-up of slow first-use caches (#1771).

After every deploy the process restarts, and the first request that needs
one of these paid for loading it:
  * jieba's dictionary (Chinese tokenization of story sentences): ~0.5-1 s
  * a verb lexicon's indexes (Spanish/French queues and pull-forward): ~1-2 s

main.py's startup calls warm_at_startup(): one daemon thread loads them right
after a restart (a deploy, when nobody is reviewing), so the first click on a
deck finds them ready. Not on the home page: the loading holds the GIL (gzip
+ json in C), and a request arriving meanwhile waited 2 s (measured).
Lexicons only for languages that have decks (one costs ~175 MB of memory);
in multi-user mode only jieba (no single database to ask). Never raises.
"""
import logging
import threading

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_started: set[str] = set()


def _warm(lang: str) -> None:
    try:
        if lang == "zh":
            import jieba
            jieba.setLogLevel(logging.ERROR)
            jieba.initialize()
        else:
            import lexicon
            import verb_grammar
            if not verb_grammar.has(lang):
                return
            # Both lazy reverse indexes; any lookup builds them.
            lexicon.form_for("", "", "", lang)
            lexicon.forms_of("", lang)
        logger.info("warmup: %s ready", lang)
    except Exception as e:  # noqa: BLE001 — a warm-up must never break a request
        logger.warning("warmup: %s failed — %s", lang, e)


def _warm_all(langs: list[str]) -> None:
    for lang in langs:
        _warm(lang)


def warm_langs(langs) -> None:
    """Start loading the caches of `langs` in the background, once per process.

    One thread, one language after the other: the loading is pure Python and
    holds the GIL, so parallel threads made a request that arrived meanwhile
    wait seconds (measured: 2.2 s with three threads). Chinese (cheapest) first.
    """
    todo = []
    with _lock:
        for lang in sorted(langs or (), key=lambda l: (l != "zh", l)):
            if lang and lang not in _started:
                _started.add(lang)
                todo.append(lang)
    if todo:
        threading.Thread(target=_warm_all, args=(todo,), daemon=True,
                         name="warmup").start()


def warm_at_startup() -> None:
    """Called once from the app's startup; returns immediately."""
    def _run():
        langs = ["zh"]
        try:
            import account_context
            if not account_context.multi_user_enabled():
                import database
                off = set(database.get_disabled_langs())
                langs += [l for l in database.get_available_langs()
                          if l != "zh" and l not in off]
        except Exception as e:  # noqa: BLE001 — still warm Chinese
            logger.warning("warmup: language list unavailable — %s", e)
        warm_langs(langs)
    threading.Thread(target=_run, daemon=True, name="warmup-start").start()
