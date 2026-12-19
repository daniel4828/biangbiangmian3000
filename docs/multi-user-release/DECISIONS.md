# Decisions

Status: ACCEPTED (binding), PROPOSED (design chosen, not yet proven in code).

## D1. One SQLite database per account, plus one control database (ACCEPTED 2026-12-18)
- **Problem:** about 60 tables, none with an owner column; IDs are global; ownership must hold for every route.
- **Alternatives:** (a) shared DB with `user_id` on every table: every query, unique constraint and join changes, and one forgotten filter leaks data; the owner's history needs a risky row migration. (b) hybrid: shared dictionary plus private cards: entries carry personal notes, and editing would cross accounts.
- **Chosen:** `data/accounts.db` (accounts, invitations, sessions, admin audit) and one learning DB per account. The owner's account points at the **existing `data/srs.db`, in place**. Others live in `data/users/<account-id>/srs.db`.
- **Why:** every normal query already goes through `database.core.get_db()`. Choosing the file there isolates all routes at one boundary; a guessed card ID can only address the caller's own file.
- **Trade-offs:** schema migrations run once per account file; backup must cover several files; no cross-account queries (not wanted); common vocabulary is stored more than once (small).
- **Migration:** no learning rows are rewritten. Adoption = create the owner account that references `data/srs.db`.
- **Rollback:** previous code keeps working on `data/srs.db`; new tables there must stay additive.

## D2. Account identity travels in a `ContextVar`, fails closed (ACCEPTED)
Set from the server-side session only, never from client input. In multi-user mode `get_db()` without an account raises; it must never fall back to the owner's DB. Threads do not inherit context: all background work goes through one helper that copies it. With accounts disabled (tests, dev, CLI) `DB_PATH` behaves as today, so patching `database.core.DB_PATH` stays valid.

## D3. Process memory is keyed by account (ACCEPTED)
Queues, Undo, job registries, progress, per-user settings caches. Pure language resources (lexicon, HSK) and the text-addressed TTS cache stay shared.

## D4. A review is one transaction with a client operation ID (ACCEPTED, implemented, see PLAN)
An ambient `database.transaction()` makes nested `get_db()` calls share one connection, so the existing per-function commits become part of one unit: card, log, siblings, conjugation, note, Undo record. A `review_operations` row with a unique client ID stores the outcome; a retry returns it instead of reviewing again. A stale card version is rejected with 409. Scheduling maths is unchanged.

## D5. Undo is persisted per account and per browser session (ACCEPTED, implemented, see PLAN)
Stored with the operation, so it survives a restart. Undo is refused with a clear message if the card has been reviewed again since.

## D6. Accounts and sessions (ACCEPTED, implemented, see PLAN)
Argon2id via `argon2-cffi`; random opaque session tokens, only their hash stored, revocable; single-use expiring invitations and recovery links created by an administrator (no e-mail infrastructure needed). Login throttling and same-origin checks for state changes.

## D7. Administrator role (ACCEPTED, implemented, see PLAN)
Admins manage accounts, never read learning content. Server-wide functions are admin-only: logs, restart, prompts that affect the server. Personal integrations bound to the owner's credentials (IMAP mailbox, Signal, podcast cron, laptop sync, Codex subscription) are owner-only.

## D8. Release gate overrides repository rules R1/R3 (ACCEPTED)
Work stays on `release/multi-user`. No merge to `main`, deployment or live migration without explicit authorization.

## D9. Remove podcasts, audiobooks, transcription, e-mail import, Instagram and related content acquisition (ACCEPTED, product owner, 2026-12-18)
Full text: `PROJECT.md`, part 3. Removal happens before multi-user work on these areas. Code goes; **data stays**: no table or file is dropped, vocabulary and reviews that came from these features remain. Exact boundary: `tasks/T05.md`. D7's list of owner-only integrations shrinks accordingly.

## D10. The smartphone is the primary design target (ACCEPTED, product owner, 2026-12-18)
Full text: `PROJECT.md`, part 4. Comfortable one-handed use at 320 to 430 px is a release criterion; desktop keeps keyboard shortcuts and advanced workflows. Built in the web app (PWA), not in the frozen native Apple code. Simulated viewports and real devices are reported separately. Design work: `MOBILE-UX.md`.

## D11. Boundary of the removal in D9 (ACCEPTED, implemented, see PLAN; interpretation by the orchestrator, reported to the product owner)
- **Remove:** podcasts, audiobooks, transcription, read-along player, listening shelf, mailbox and newsletters, Instagram, Spotify, YouTube, Signal inbox, and the knowledge base that collects and processes this material (articles, uploads, summaries, feeds, `/save`), plus the story modes that need it (`knowledge`, `contextsummary`) and the home suggestions built from it.
- **Keep and list as candidates (T08), because the decision does not name them:** e-book reader with its story mode, `paste` and `kahneman` story modes.
- **Keep, core:** tappable words, glosses and sentence translation on cards, TTS, Archive of stories and sessions, dictionary, quick window.
- Old stories made from removed material stay readable; their source link becomes plain text.
- To be checked against the backend map before any code is deleted.

## D12. Defaults for the open mobile questions in MOBILE-UX.md section 11 (PROPOSED by the orchestrator; the product owner can change them)
- **Q1 Study now:** starts at once with existing sentences; new stories are made in the background or on request, within the account's AI limit.
- **Q2 New words:** active in the chosen deck, with a "Save for later" switch. The owner's existing list workflow keeps working.
- **Q3 Starter words:** small built-in lists, only from sources whose licence is checked; without them onboarding leads to adding the first word.
- **Q4 Interface language:** English, as fixed in the project rules; mixed German, Spanish and Chinese labels are unified.
- **Q5 Zoom:** pinch zoom is allowed again (accessibility); accidental double-tap zoom stays prevented through `touch-action`.
- **Q6 Tablet below 1000 px:** uses the Add and Words tabs instead of the floating search field.
- **Q7 Audio:** plays automatically by default, with a setting per device.

## D13. Remove the e-book reader too (ACCEPTED, product owner, 2026-12-19)
Answer to the open D11 question ("quitarlo por favor", meaning the e-reader). Remove the e-book reader with its upload, pages, chapters, chapter summaries and the `book` story mode, like D9: code goes, data stays (tables `books`, `book_pages`, chapters and stored files untouched; old book stories stay readable with plain-text sources). `pypdf` is dropped if nothing else uses it. Still kept as candidates: `paste` and `kahneman` modes.

## D14. Members share the owner's Codex subscription, capped per day; more on request via Postbote (ACCEPTED, product owner, 2026-12-19)
Product owner: everything runs over his Codex subscription; members are normal accounts that cannot change the
Codex model or backend; each member may use at most a share of the subscription's 5-hour window per day (default
10 %); when used up, a button "Ask Daniel for more" sends a message to his Postbote chat (Matrix, like the Lernapp
chat); he answers "ok" and the member gets another 10 % for that day. Goal: token costs must not explode.
Changes T41 ("members always use the paid API"): members now use the subscription when the owner allows it
(setting, default on) and fall back to the paid API with the USD budget only when the subscription fails.
Spec: `tasks/T66.md`.

## D15. Selectable visual style, default Paper (ACCEPTED, product owner, 2026-12-19)
The product owner chose from four rendered proposals and asked for all of them to stay selectable, default B.
Settings → Appearance → Style: `paper` (default), `classic` (the previous indigo look), `jade`, `bold`; each in
light and dark. Device setting (`localStorage.uiStyle`, kept on logout). Implemented only as token overrides in
`static/style-variants.css` (no layout changes), applied by `static/theme.js` before the stylesheets load.
