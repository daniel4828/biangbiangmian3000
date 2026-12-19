# Final independent review (T90, PROJECT §26)

Round 1, 2026-12-19. Four read-only reviewers with separate assignments: data integrity/scheduling/Undo/migration/backup;
isolation/privacy/auth; docs/rollout/offline/dependencies; mobile UX. Each finding below was checked by the orchestrator
(code read or repro) before it was accepted. Status: OPEN / FIXED (commit) / ACCEPTED (documented limitation).

## Data integrity (reviewer 1)
No critical finding. Fine: transactions (BEGIN IMMEDIATE, fault injection at every write step), op_id replay and conflicts,
card_version, scheduling code unchanged vs `main` (srs.py, fsrs.py, queue_manager.py), adoption repeatable, backup coverage.

| # | Sev | Finding | Status |
|---|---|---|---|
| D1 | important | Undo of a conjugation rating restores the pattern row even when another tab rated the same pattern later (`conj_patterns.undo_record`) | OPEN |
| D2 | important | Backup sets copy all owner media uncompressed every 6 h (`scripts/backup_all.py` owner files root = `data/`, incl. archived audio/books) — disk-full risk | OPEN |
| D3 | minor | Undo restores all review columns even if the card was suspended/reset since (no after-state comparison) | OPEN |
| D4 | minor | A `card_changed` 409 blocks every older Undo of that tab forever | OPEN |
| D5 | minor | Replay of an op_id that was undone answers `replayed: true` although no review is stored | OPEN |
| D6 | minor | OPERATIONS template ran `python3 scripts/backup_db.sh`; set reads account list from live accounts.db, not from its copy; "stop the app" not enforced in adoption | OPEN |

## Isolation and privacy (reviewer 2)
No cross-account leak, no authorization hole. Fine: middleware, sessions, invitations/recovery, Argon2id, route policy,
scoped registries, threads (except below), files, browser storage, request logs.

| # | Sev | Finding | Status |
|---|---|---|---|
| S1 | important | `translator.py` runs translations in a raw thread pool: the paid DeepSeek fallback runs without account → budget and model limit skipped, cost not logged, call fails on log. `limits.is_limited()` is not fail-closed | OPEN |
| S2 | important | Aborted AI streams are never logged (free calls by disconnecting); no input length cap on dictionary chat/lookup; parallel requests all pass the budget check | OPEN |
| S3 | minor | Learning content in exception logs (`irregular_cards.py:219`, `importer.py:759`) | OPEN |
| S4 | minor | Shared TTS cache reveals whether a text was spoken before (D3 design; exact text needed) | ACCEPTED |
| S5 | minor | 10 wrong passwords lock new logins of a username for 15 min, also the owner (existing cookies keep working) | ACCEPTED |
| S6 | minor | Every Basic-auth request runs Argon2 (CPU) | ACCEPTED |
| S7 | minor | `/docs` (Swagger) loads from a CDN | OPEN |

## Docs, rollout, offline, dependencies (reviewer 3)
| # | Sev | Finding | Status |
|---|---|---|---|
| O1 | critical | Rollout "check out the release branch" fights the cron deploy (`deploy/deploy.sh` restarts the service every minute when HEAD != origin/main), also during adoption | OPEN |
| O2 | critical | Rollback "deploy previous revision" is undone by the cron within a minute | OPEN |
| O3 | critical | CI installs a fixed package list without `argon2-cffi` → startup check fails, merge blocked | FIXED |
| O4 | critical | = D2 | OPEN |
| O5 | important | Operator commands use system `python3` (no argon2) and no user → must be `sudo -u biang .venv/bin/python` | OPEN |
| O6 | important | = D6 template typo | FIXED |
| O7 | important | MIGRATION vs OPERATIONS disagree on deleting accounts.db at rollback | OPEN |
| O8 | important | Rollback without AUTH_USERNAME/AUTH_PASSWORD leaves the single-user app open; say keep them | OPEN |
| O9 | important | No environment checklist (PUBLIC_BASE_URL, budgets, MEMBER_AI_MODELS, TRUST_PROXY); HANDOVER proxy-header note misleading | OPEN |
| O10 | important | `docs/architecture/config.md` lists env vars of removed features as active | OPEN |
| O11 | important | `scripts/README.md` documents deleted scripts; new CLIs undocumented | OPEN |
| O12 | minor | structure.md, CLAUDE.md index, ARCHITECTURE.md, DECISIONS statuses, PLAN note, offline.md owner-only line, old backup_db.sh after rollback | OPEN |

## Mobile UX (reviewer 4)
Pending.
