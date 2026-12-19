# Final independent review (T90, PROJECT §26)

Round 1, 2026-12-19. Four read-only reviewers with separate assignments: data integrity/scheduling/Undo/migration/backup;
isolation/privacy/auth; docs/rollout/offline/dependencies; mobile UX. Each finding below was checked by the orchestrator
(code read or repro) before it was accepted. Status: OPEN / FIXED (commit) / ACCEPTED (documented limitation).

## Data integrity (reviewer 1)
No critical finding. Fine: transactions (BEGIN IMMEDIATE, fault injection at every write step), op_id replay and conflicts,
card_version, scheduling code unchanged vs `main` (srs.py, fsrs.py, queue_manager.py), adoption repeatable, backup coverage.

| # | Sev | Finding | Status |
|---|---|---|---|
| D1 | important | Undo of a conjugation rating restores the pattern row even when another tab rated the same pattern later (`conj_patterns.undo_record`) | FIXED b75fd39 |
| D2 | important | Backup sets copy all owner media uncompressed every 6 h (`scripts/backup_all.py` owner files root = `data/`, incl. archived audio/books) — disk-full risk | FIXED c4cd443 |
| D3 | minor | Undo restores all review columns even if the card was suspended/reset since (no after-state comparison) | FIXED b75fd39 |
| D4 | minor | A `card_changed` 409 blocks every older Undo of that tab forever | FIXED b75fd39 |
| D5 | minor | Replay of an op_id that was undone answers `replayed: true` although no review is stored | FIXED b75fd39 |
| D6 | minor | OPERATIONS template ran `python3 scripts/backup_db.sh`; set reads account list from live accounts.db, not from its copy; "stop the app" not enforced in adoption | FIXED c4cd443 (+ OPERATIONS template) |

## Isolation and privacy (reviewer 2)
No cross-account leak, no authorization hole. Fine: middleware, sessions, invitations/recovery, Argon2id, route policy,
scoped registries, threads (except below), files, browser storage, request logs.

| # | Sev | Finding | Status |
|---|---|---|---|
| S1 | important | `translator.py` runs translations in a raw thread pool: the paid DeepSeek fallback runs without account → budget and model limit skipped, cost not logged, call fails on log. `limits.is_limited()` is not fail-closed | FIXED cafe557 |
| S2 | important | Aborted AI streams are never logged (free calls by disconnecting); no input length cap on dictionary chat/lookup; parallel requests all pass the budget check | FIXED cafe557 (concurrency default 4: the app itself runs up to 4 calls) |
| S3 | minor | Learning content in exception logs (`irregular_cards.py:219`, `importer.py:759`) | FIXED cafe557 |
| S4 | minor | Shared TTS cache reveals whether a text was spoken before (D3 design; exact text needed) | ACCEPTED |
| S5 | minor | 10 wrong passwords lock new logins of a username for 15 min, also the owner (existing cookies keep working) | ACCEPTED |
| S6 | minor | Every Basic-auth request runs Argon2 (CPU) | ACCEPTED |
| S7 | minor | `/docs` (Swagger) loads from a CDN | FIXED cafe557 |

## Docs, rollout, offline, dependencies (reviewer 3)
| # | Sev | Finding | Status |
|---|---|---|---|
| O1 | critical | Rollout "check out the release branch" fights the cron deploy (`deploy/deploy.sh` restarts the service every minute when HEAD != origin/main), also during adoption | FIXED c4cd443 (rollout via main with MULTI_USER off, then adoption window) |
| O2 | critical | Rollback "deploy previous revision" is undone by the cron within a minute | FIXED c4cd443 (rollback = MULTI_USER=0, or revert PR) |
| O3 | critical | CI installs a fixed package list without `argon2-cffi` → startup check fails, merge blocked | FIXED |
| O4 | critical | = D2 | FIXED c4cd443 |
| O5 | important | Operator commands use system `python3` (no argon2) and no user → must be `sudo -u biang .venv/bin/python` | FIXED c4cd443 |
| O6 | important | = D6 template typo | FIXED |
| O7 | important | MIGRATION vs OPERATIONS disagree on deleting accounts.db at rollback | FIXED c4cd443 |
| O8 | important | Rollback without AUTH_USERNAME/AUTH_PASSWORD leaves the single-user app open; say keep them | FIXED c4cd443 |
| O9 | important | No environment checklist (PUBLIC_BASE_URL, budgets, MEMBER_AI_MODELS, TRUST_PROXY); HANDOVER proxy-header note misleading | FIXED c4cd443 |
| O10 | important | `docs/architecture/config.md` lists env vars of removed features as active | FIXED dfd58e7 |
| O11 | important | `scripts/README.md` documents deleted scripts; new CLIs undocumented | FIXED dfd58e7 |
| O12 | minor | structure.md, CLAUDE.md index, ARCHITECTURE.md, DECISIONS statuses, PLAN note, offline.md owner-only line, old backup_db.sh after rollback | FIXED dfd58e7 (sync_offline.sh default target left, documented) |

## Mobile UX (reviewer 4)
Emulated Chromium only (320/390/430/768, light/dark, owner and members). No blocker. Verified fine: login form,
tab bar, review screen (grade buttons ≈86×60 at the bottom, not covered), Undo snackbar, Add sheet, sign-out
(back stays on /login, API 401), member sees no owner-only controls, no page errors.

| # | Sev | Finding | Status |
|---|---|---|---|
| M1 | major | Deck pill controls clipped in `.tree-card` at 320/390 | FIXED (mobile fixes commit, browser-checked) |
| M2 | major | Back from a Settings sub-page leaves Settings | FIXED (mobile fixes commit, browser-checked) |
| M3 | major | Words tab opens on the (often empty) ★ List | FIXED (mobile fixes commit, browser-checked) |
| M4 | major | Floating search composer + header + tab bar take ~200 of 568 px at 320×568 | ACCEPTED (nothing unreachable; composer can be hidden in Settings) |
| M5 | minor | Creating label says "in Chinese" for Spanish/French | FIXED (mobile fixes commit, browser-checked) |
| M6 | minor | Small tap targets on Home/Review | FIXED 38ff94b for Home/Words (invisible larger hit area); review icons remain |
| M7 | minor | Light-mode contrast of learn/review counts ≈2.9:1 | FIXED (mobile fixes commit, browser-checked) |
| M8 | minor | Header title truncated at 320 by language tabs | ACCEPTED |
| M9 | minor | Add input: autocapitalize, enterkeyhint, label; onboarding placeholder cut | FIXED (mobile fixes commit, browser-checked) |
| M10 | minor | 苹/果 wraps in the Add error at 320 | ACCEPTED |
| M11 | minor | Onboarding step 3 title promises a pick list; no sign-out during onboarding | FIXED (mobile fixes commit, browser-checked) |
| M12 | minor | API Costs shows a developer note to members | FIXED (mobile fixes commit, browser-checked) |
| M13 | minor | Devices list shows raw user-agent strings | FIXED (mobile fixes commit, browser-checked) |

Checked and not a regression: "Hard 1d / Good 10m" on a learning card comes from the unchanged scheduling code
(`srs.preview_intervals`, `_learning_hard_delay`; srs.py/fsrs.py are identical to `main`). Google web translation
in `translator.py` is pre-existing behaviour of this repo (no rule against it here).

## Added by the orchestrator
| # | Sev | Finding | Status |
|---|---|---|---|
| X1 | important | The admin API had no screen: invitations only via a server CLI | FIXED 09126bd (Settings → People, admins only) |

## Round 2 (fixes since b75fd39 + T66 Codex share), one fresh reviewer, read-only
| # | Sev | Finding | Status |
|---|---|---|---|
| I1 | important | A non-owner admin could approve their own quota request, repeatedly | FIXED cfdde99 (approve/deny OWNER only, buttons only for the owner, tests) |
| I2 | important | Matrix reply to a no-longer-open request could decide another member's request | FIXED cfdde99 (unmatched reply decides nothing, answers "nicht mehr offen") |
| I3 | important | Calibration counts the owner's outside Codex use, factor slides down, members blocked early | FIXED cfdde99 (samples < 0.5× factor ignored, floor `CODEX_MIN_TOKENS_PER_PERCENT` 20000, factor shown in People) |
| m1 | minor | Aborted Codex stream priced as paid API | FIXED cfdde99 |
| m2 | minor | Codex stream aborted/failed before first delta not counted | FIXED cfdde99 (input estimate recorded) |
| m3 | minor | Empty usage counted as 0 | FIXED cfdde99 (chars/3 estimate) |
| m4 | minor | Streaming dictionary did not show the quota sheet | FIXED cfdde99 (SSE error carries `code`) |
| m5 | minor | Requests possible while the share is off; unlimited repeats | FIXED cfdde99 (400 `codex_quota_off`, max 3/day 409) |
| m6 | minor | Matrix message showed the default allowed % after a grant | FIXED cfdde99 |
| m7 | minor | Setup script: temp .env copy in /tmp, exit before last step if service still activating | FIXED cfdde99 |
| n1 | note | Real client disconnect: does the stream `finally` run inside the account context? | OPEN (not verifiable without a live server; worst case an aborted stream is not counted) |

Round-1 fixes re-checked by the round-2 reviewer: D1/D3/D4/D5 undo, backup_all, ai_slot, fail-closed limits, translator context, dictionary caps, log privacy — no regressions found.
