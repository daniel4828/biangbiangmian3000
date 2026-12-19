"""Datenschutz-Regeln für Logs (#1748, T71).

POLICY (gilt für jede Logzeile ab INFO, also auch für den Ringpuffer hinter
GET /api/logs):

  NIE loggen: Lerninhalt. Das sind Wörter, Pinyin, Definitionen, Beispielsätze,
  Notizen, Antworten der Nutzer, Geschichtentexte, Prompts und KI-Antworten,
  Wörterbuch-Anfragen, Buchtitel/Kapiteltexte und die Werte von
  Query-Parametern, die Inhalt tragen können (text, q, query, user_response,
  next_note, word, prompt ...). Ebenso keine Tokens, Passwörter, Cookies und
  keine Client-Kennungen (client_session, op_id).

  ERLAUBT: IDs (Karte, Wort, Deck, Geschichte), Anzahlen, Längen, Zeiten,
  Zustände, Bewertungen, Kategorien, Sprachcodes, Modellnamen, Konto-IDs.

  DEBUG darf Inhalt enthalten (Entwicklung). DEBUG ist in der Produktion aus:
  der Standard ist INFO (LOG_LEVEL), und im Mehrbenutzer-Betrieb wird
  LOG_LEVEL=DEBUG ohne LOG_ALLOW_DEBUG_CONTENT=1 auf INFO angehoben
  (effective_level()).

  Ausnahmen aus Bibliotheken (Traceback bei unbehandelten Fehlern) stehen auf
  ERROR und enthalten Quelltextzeilen, keine lokalen Variablen. Die
  Fehlermeldung einer Ausnahme kann Inhalt zitieren; der Ringpuffer ist deshalb
  nur für Administratoren lesbar (route_policy: /api/logs = admin).

Helfer unten: Redaktion der Query-Strings, des Pfads, des Zwecks eines KI-Aufrufs
und der UI-Klickzeile; ein Filter, der die Konto-ID an jede Zeile hängt.
"""

import logging
import os
import re
import secrets

# Query-Parameter, deren Wert im Anfragelog stehen darf (keine Inhalte).
SAFE_QUERY_KEYS = frozenset({
    "deck_id", "card_id", "word_id", "story_id", "sentence_id", "entry_id",
    "book_id", "chapter_id", "task_id", "id", "rating", "category", "lang",
    "limit", "page", "offset", "lines", "mode", "state", "sort", "order",
    "date", "days", "hour", "enabled", "no_generate", "background",
})
_SAFE_VALUE_RE = re.compile(r"^[A-Za-z0-9_.:\-]{0,24}$")


def redact_query(params) -> str:
    """'?deck_id=3&text=*&rating=3' aus einer Mapping-artigen Query. Werte nur
    für SAFE_QUERY_KEYS und nur wenn sie harmlos aussehen, sonst '*'."""
    parts = []
    for key in params.keys():
        value = str(params.get(key, ""))
        safe_key = key if re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", key) else "?"
        if key in SAFE_QUERY_KEYS and _SAFE_VALUE_RE.match(value):
            parts.append(f"{safe_key}={value}")
        else:
            parts.append(f"{safe_key}=*")
    return ("?" + "&".join(parts)) if parts else ""


def request_path(request, public_prefixes=("/invite/", "/recover/")) -> str:
    """Pfad für das Anfragelog: die Routenvorlage ('/api/word/{word_id}'),
    sonst der Pfad, gekürzt. Token-Pfade bleiben immer geschwärzt."""
    path = request.url.path
    for prefix in public_prefixes:
        if path.startswith(prefix):
            return prefix + "…"
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if template:
        return template
    return path[:80]


def request_account_id(request) -> str:
    """Konto-ID der Anfrage ('-' ohne Konto). Nur die ID, nie Name/Anzeigename."""
    account = request.scope.get("bbm_account")
    if isinstance(account, dict) and account.get("id"):
        return str(account["id"])
    import account_context
    ctx = account_context.current()
    return ctx.id if ctx is not None else "-"


def safe_purpose(purpose) -> str:
    """Zweck eines KI-Aufrufs ohne Inhalt: 'regen:<Wort>' -> 'regen'."""
    return str(purpose or "").split(":", 1)[0][:40]


_ACTION_FN_RE = re.compile(r"\[([A-Za-z_]\w{0,39})\]\s*$")


def clip_action(action) -> str:
    """UI-Klickzeile für das Log. Der Text entspricht der Beschriftung des
    angeklickten Elements und kann Inhalt sein (ein Wort auf einer Karte): nur
    der Funktionsname in [...] am Ende wird übernommen, sonst nur die Länge."""
    text = str(action or "")
    m = _ACTION_FN_RE.search(text)
    if m:
        return m.group(1)
    return f"<text {min(len(text), 999)} chars>"


def new_error_id() -> str:
    """Kurze zufällige Fehler-ID, die Nutzer melden können."""
    return secrets.token_hex(4)


def effective_level(env=None) -> str:
    """LOG_LEVEL, aber DEBUG nur im Einzelnutzer-Betrieb oder mit
    LOG_ALLOW_DEBUG_CONTENT=1. Standard: INFO."""
    env = os.environ if env is None else env
    level = (env.get("LOG_LEVEL") or "INFO").strip().upper()
    multi = (env.get("MULTI_USER", "").strip().lower() in ("1", "true", "yes"))
    allowed = env.get("LOG_ALLOW_DEBUG_CONTENT", "").strip().lower() in ("1", "true", "yes")
    if level in ("DEBUG", "NOTSET") and multi and not allowed:
        return "INFO"
    return level


class AccountFilter(logging.Filter):
    """Hängt record.account an (Konto-ID des aktuellen Kontexts, sonst '-')."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            import account_context
            ctx = account_context.current()
            record.account = ctx.id if ctx is not None else "-"
        except Exception:  # noqa: BLE001 - Logging darf nie selbst scheitern
            record.account = "-"
        return True
