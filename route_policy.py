"""Access class of every HTTP route (#1748, T41).

In multi-user mode (MULTI_USER=1) every route has exactly one class:

  public  reachable without a session (the T31 public paths, web_auth.PUBLIC_PATHS)
  member  any logged-in account; all data comes from that account's own
          database via database.get_db() (isolation by D1/D2), files from
          account_context.files_dir()
  owner   bound to the owner's personal setup (laptop sync, the server's
          imports/ directory, the Codex subscription); guard: web_auth.require_owner
  admin   server-wide function (restart, shared log buffer, account
          administration); guard: web_auth.require_admin

The table below is the single source of truth: tests/test_route_authorization.py
enumerates main.app.routes and fails for every route that is not listed, so a
new route must be classified here. It also checks that public routes really are
public in web_auth, and that every owner/admin route rejects an ordinary
account. In single-user mode the owner/admin guards allow everything.

Keys are the route path templates exactly as FastAPI reports them (so "{id}"
names matter). A plain path applies to all its methods; "METHOD /path" overrides
for one method. Partial routes (a member route with an admin/owner part) stay
"member" here and say so in docs/multi-user-release/tasks/T41.md:
  GET /api/costs      member; the provider `balances` are returned to admins only
  GET/PUT /api/ai-backend  member; the Codex status and the "subscription"
                      choice are owner-only, other accounts always use the API
  /api/kahneman/*     member; the shared chapter file is "not available" to
                      every account except the owner
"""

PUBLIC = "public"
MEMBER = "member"
OWNER = "owner"
ADMIN = "admin"
CLASSES = (PUBLIC, MEMBER, OWNER, ADMIN)

POLICY: dict[str, str] = {
    # --- main.py -------------------------------------------------------------
    "/login": PUBLIC,
    "/": MEMBER,
    "/sw.js": MEMBER,              # service worker script (#1826)
    "/add": MEMBER,
    "/dict": MEMBER,
    "/quick": MEMBER,
    "/translate": MEMBER,
    "/api/version": MEMBER,
    "/api/health": PUBLIC,         # readiness check, no personal data (T71)
    "/api/log": MEMBER,
    "/api/logs": ADMIN,            # shared ring buffer: lines of every account
    "/api/restart": ADMIN,         # kills the process for everybody
    "/static": MEMBER,             # mount; the public files are in web_auth.PUBLIC_PATHS
    "/openapi.json": MEMBER,       # FastAPI's own routes: behind the login, API shape only
    "/docs": MEMBER,
    "/docs/oauth2-redirect": MEMBER,
    "/redoc": MEMBER,

    # --- routes/account.py -----------------------------------------------------
    "/logout": PUBLIC,
    "/invite/{token}": PUBLIC,
    "/recover/{token}": PUBLIC,
    "/api/account": MEMBER,
    "/api/account/password": MEMBER,
    "/api/account/limits": MEMBER,   # limits.py (T43): own daily AI/TTS usage
    "/api/account/quota-request": MEMBER,   # T66: "ask Daniel for more" (members only in effect)
    "/api/account/sessions": MEMBER,
    "/api/account/sessions/revoke-others": MEMBER,
    "/api/account/sessions/{session_id}": MEMBER,
    "/api/admin/accounts": ADMIN,
    "/api/admin/invitations": ADMIN,
    "/api/admin/invitations/{invitation_id}": ADMIN,
    "/api/admin/accounts/{account_id}/disable": ADMIN,
    "/api/admin/accounts/{account_id}/enable": ADMIN,
    "/api/admin/accounts/{account_id}/admin": ADMIN,
    "/api/admin/accounts/{account_id}/recovery": ADMIN,
    "/api/admin/audit": ADMIN,
    "/api/admin/quota": ADMIN,                                      # T66
    "/api/admin/quota-requests/{request_id}/approve": OWNER,
    "/api/admin/quota-requests/{request_id}/deny": OWNER,
    "/api/admin/settings/members-use-subscription": OWNER,          # the owner's subscription

    # --- routes/oauth.py (#1864) --------------------------------------------------
    "/.well-known/oauth-protected-resource": PUBLIC,
    "/.well-known/oauth-protected-resource/mcp": PUBLIC,
    "/.well-known/oauth-authorization-server": PUBLIC,
    "/oauth/register": PUBLIC,
    "/oauth/authorize": PUBLIC,     # consent page; checks the session itself
    "/oauth/token": PUBLIC,
    "/api/account/connections": MEMBER,
    "/api/account/connections/{grant_id}": MEMBER,

    # --- routes/mcp.py (#1864) ------------------------------------------------------
    "/mcp": MEMBER,                 # bearer token only (web_auth), never cookie/Basic

    # --- routes/usage.py (#1859) ------------------------------------------------
    "/api/admin/usage": ADMIN,
    "/api/admin/usage-limits/default": OWNER,
    "/api/admin/usage-limits/{account_id}": OWNER,

    # --- routes/onboarding.py (T62): non-owner accounts only get "needed": true ------
    "/api/onboarding": MEMBER,

    # --- routes/language_errors.py (#1935): the owner's own mistakes ----------
    "/api/language-errors": OWNER,
    "/api/language-errors/analyze": OWNER,
    "/api/language-errors/token": OWNER,
    "/api/language-errors/ingest": OWNER,   # also the write-only token (web_auth)

    # --- routes/sync.py (only registered with LOCAL_MODE / OFFLINE_MODE) ------
    "/api/sync/start": OWNER,
    "/api/sync/progress": OWNER,

    # --- routes/ai_settings.py -------------------------------------------------
    "/api/ai-backend": MEMBER,     # partial: Codex part owner-only (see docstring)
    "/api/admin/ai-access": OWNER,                          # #1911: server's API keys
    "/api/admin/ai-access/check": OWNER,                    # and Codex sign-in
    "/api/admin/ai-access/keys/{provider}": OWNER,
    "/api/admin/ai-access/codex-login": OWNER,

    # --- routes/browse.py --------------------------------------------------------
    "/api/import": OWNER,          # reads the server's imports/ directory
    "/api/word/{word_id}": MEMBER,
    "/api/word/{word_id}/regenerate-fields": MEMBER,
    "/api/word/{word_id}/apply-regen-result": MEMBER,
    "/api/word/{word_id}/ai-enrich": MEMBER,
    "/api/browse-words": MEMBER,
    "/api/vocab-index": MEMBER,
    "/api/words/random": MEMBER,
    "/api/random-words": MEMBER,
    "/api/hanzi": MEMBER,
    "/api/hanzi/{char_id}": MEMBER,
    "/api/hanzi/{char_id}/regenerate": MEMBER,
    "/api/search-words": MEMBER,
    "/api/word-search": MEMBER,
    "/api/words/{word_id}/cards": MEMBER,
    "/api/cards/{card_id}/suspend": MEMBER,
    "/api/cards/{card_id}/leech": MEMBER,
    "/api/cards/{card_id}/unleech": MEMBER,
    "/api/cards/bulk-unleech": MEMBER,
    "/api/cards/bulk-leech-new": MEMBER,
    "/api/cards/{card_id}/reset": MEMBER,
    "/api/cards/{card_id}": MEMBER,
    "/api/cards/bulk-bury": MEMBER,
    "/api/cards/bulk-suspend": MEMBER,
    "/api/cards/bulk-delete": MEMBER,
    "/api/cards/{card_id}/move": MEMBER,
    "/api/cards/bulk-move": MEMBER,
    "/api/entries/{entry_id}/add-to-deck": MEMBER,
    "/api/browse": MEMBER,
    "/api/stats": MEMBER,
    "/api/retention": MEMBER,
    "/api/calendar-stats": MEMBER,
    "/api/card-evolution": MEMBER,
    "/api/costs": MEMBER,          # partial: balances for admins only
    "/api/costs/call/{call_id}": MEMBER,
    "/api/pinyin": MEMBER,

    # --- routes/decks.py ---------------------------------------------------------
    "/api/mode": MEMBER,
    "/api/langs": MEMBER,
    "/api/lang-settings": MEMBER,
    "/api/daily-target": MEMBER,
    "/api/sibling-priority": MEMBER,
    "/api/decks": MEMBER,
    "/api/decks/{deck_id}": MEMBER,
    "/api/decks/{deck_id}/cards": MEMBER,
    "/api/trash": MEMBER,
    "/api/trash/{deck_id}/restore": MEMBER,
    "/api/trash/{deck_id}": MEMBER,
    "/api/decks/{deck_id}/toggle-all-suspension": MEMBER,
    "/api/trash/cards/{card_id}/restore": MEMBER,
    "/api/trash/cards/{card_id}": MEMBER,
    "/api/trash/{deck_id}/cards": MEMBER,
    "/api/trash/{deck_id}/cards/{card_id}": MEMBER,
    "/api/presets": MEMBER,
    "/api/presets/apply": MEMBER,
    "/api/presets/{preset_id}": MEMBER,
    "/api/decks/{deck_id}/preset": MEMBER,
    "/api/decks/{deck_id}/preset/assign": MEMBER,
    "/api/decks/{deck_id}/preset/toggle-mix": MEMBER,
    "/api/decks/{deck_id}/preset/set-default": MEMBER,
    "/api/presets/{preset_id}/categories": MEMBER,
    "/api/presets/{preset_id}/categories/{category}": MEMBER,
    "/api/category-preset": MEMBER,
    "/api/lang-queue-mix": MEMBER,
    "/api/category-reset": MEMBER,
    "/api/category-new-order": MEMBER,
    "/api/new-limits": MEMBER,
    "/api/category-queue-mix": MEMBER,

    # --- routes/dictionary.py ------------------------------------------------------
    "/api/dict/lookup": MEMBER,
    "/api/dict/chat": MEMBER,
    "/api/dict/chat-stream": MEMBER,
    "/api/dict/lookup-stream": MEMBER,
    "/api/dict/warm": MEMBER,
    "/api/translate": MEMBER,
    "/api/quick-chats": MEMBER,
    "/api/quick-chats/{chat_id}": MEMBER,
    "/api/dict/history": MEMBER,
    "/api/dict/history/{qid}": MEMBER,

    # --- routes/imports.py ---------------------------------------------------------
    "/api/import/preview": MEMBER,
    "/api/import/upload": MEMBER,
    "/api/import/progress/{job_id}": MEMBER,
    "/api/import/directory": OWNER,   # imports_dir is a host path chosen by the client
    "/api/add-word-ai": MEMBER,
    "/api/native-language": MEMBER,
    "/api/ui-language": MEMBER,
    "/api/word-list/preview": MEMBER,
    "/api/word-list/save": MEMBER,
    "/api/{lang}/irregular-form-cards": MEMBER,
    "/api/tts-voices": MEMBER,
    "/api/{lang}/verb-slot-weights": MEMBER,
    "/api/es/tense-focus": MEMBER,
    "/api/es/tense-focus/step": MEMBER,
    "/api/{lang}/conj-settings": MEMBER,
    "/api/{lang}/conj-patterns": MEMBER,
    "/api/add-word-ai/progress/{job_id}": MEMBER,
    "/api/save-word": MEMBER,
    "/api/words/{word_id}/to-day": MEMBER,
    "/api/saved/{word_id}/promote": MEMBER,

    # --- routes/review.py ------------------------------------------------------------
    "/api/today/{deck_id}/{category}": MEMBER,
    "/api/today-unfinished": MEMBER,
    "/api/today-unfinished-decks": MEMBER,
    "/api/today-mixed/{deck_id}": MEMBER,
    "/api/review": MEMBER,
    "/api/again-regen-enabled": MEMBER,
    "/api/review/requeue": MEMBER,
    "/api/review/undo": MEMBER,
    "/api/review/peek": MEMBER,
    "/api/cards/{card_id}/bury": MEMBER,
    "/api/cards/{card_id}/unbury": MEMBER,
    "/api/cards/{card_id}/calendar": MEMBER,
    "/api/cards/{card_id}/timeline": MEMBER,
    "/api/review/due-notify-check": OWNER,
    "/api/review/due-status": MEMBER,   # Android app polls it (#1917)
    "/api/sessions": MEMBER,
    "/api/sentence-question": MEMBER,
    "/api/sentence-question/prompt": MEMBER,

    # --- routes/story.py ---------------------------------------------------------------
    "/api/story/{deck_id}/{category}": MEMBER,
    "/api/story/{deck_id}/{category}/regenerate": MEMBER,
    "/api/story-sentence/{sentence_id}/star": MEMBER,
    "/api/starred-sentences": MEMBER,
    "/api/story-sentence/{sentence_id}/flag": MEMBER,
    "/api/flagged-sentences": MEMBER,
    "/api/story-sentence/{sentence_id}/translation": MEMBER,
    "/api/story-prompt/{story_id}": MEMBER,
    "/api/prompt-template/{mode}": MEMBER,   # stored in the account's own database
    "/api/prompt-presets/{mode}": MEMBER,
    "/api/prompt-presets/{preset_id}": MEMBER,
    "/api/prompt-presets/{preset_id}/activate": MEMBER,
    "/api/stories": MEMBER,
    "/api/stories/{story_id}": MEMBER,
    "/api/story/{deck_id}/{category}/history": MEMBER,
    "/api/sentence-for-word/{word_id}": MEMBER,
    "/api/kahneman/chapters": MEMBER,        # partial: owner's shared file, see docstring
    "/api/kahneman/chapter/{number}": MEMBER,
    "/api/story/{deck_id}/{category}/count": MEMBER,
    "/api/story/{deck_id}/{category}/existing": MEMBER,
    "/api/tts-file": MEMBER,                 # text-hash cache, shared by design (D3)
    "/api/preload-session/{deck_id}/{category}": MEMBER,
    "/api/tts-progress/{deck_id}/{category}": MEMBER,
    "/api/pregen-today": MEMBER,
    "/api/pregen-config": MEMBER,
    "/api/pregen-enabled": MEMBER,
    "/api/day-cutoff-hour": MEMBER,
    "/api/story/{deck_id}/{category}/cancel": MEMBER,
    "/api/story-progress/{deck_id}/{category}": MEMBER,

    # --- routes/tasks.py -----------------------------------------------------------------
    "/api/tasks": MEMBER,
    "/api/tasks/cancel": MEMBER,

    # --- routes/words.py -----------------------------------------------------------------
    "/api/known-words": MEMBER,
    "/api/known-words/{word}": MEMBER,
    "/api/new-words": MEMBER,
    "/api/translate-selftest": MEMBER,
}

# Per-method overrides: "METHOD /path" -> class (none needed today).
METHOD_POLICY: dict[str, str] = {}

_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})


def classify(method: str | None, path: str) -> str | None:
    """Class of a route, or None if it is not listed (= unclassified)."""
    if method is not None:
        override = METHOD_POLICY.get(f"{method.upper()} {path}")
        if override is not None:
            return override
    return POLICY.get(path)


def iter_routes(app):
    """Yield (method, path) for every route of `app`; a Mount (no methods)
    yields (None, mount path)."""
    yield from _iter(getattr(app, "routes", []), "")


def _iter(routes, prefix):
    for route in routes:
        # FastAPI >= 0.16x keeps include_router() entries as lazy
        # _IncludedRouter objects without .path: walk the original router.
        original = getattr(route, "original_router", None)
        if original is not None:
            ctx = getattr(route, "include_context", None)
            yield from _iter(original.routes, prefix + (getattr(ctx, "prefix", "") or ""))
            continue
        path = getattr(route, "path", None)
        if path is None:
            continue
        path = prefix + path
        methods = getattr(route, "methods", None)
        if not methods:
            yield None, path
            continue
        for method in sorted(set(methods) - _IGNORED_METHODS):
            yield method, path
