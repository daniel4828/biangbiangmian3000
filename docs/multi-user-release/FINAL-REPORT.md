# BBM multi-user release — final report

Release candidate: branch `claude/gallant-ptolemy-envmog` (strict descendant of `release/multi-user`), based on
`main` 28421dac. 46+ commits, 282 files, +23k / −41k lines (94 files deleted). Nothing is merged, deployed or
migrated: that waits for the product owner's decision. Evidence lives in the documents linked per section.

Legend: **verified** = test or run observed; **decision** = chosen design; **assumption** = not checkable here.

## 1. Executive summary

BBM can now serve several people, each with a private account and a private learning database, while the
owner's existing history stays exactly where and as it is. Review submission is transactional and idempotent;
Undo is scoped and survives restarts; every in-memory queue, cache and background job belongs to one account.
The discontinued features (podcasts, audiobooks, transcription, mail-in processing, Instagram, knowledge base,
e-book reader) are removed from code; their data stays on disk. The interface has a mobile shell (bottom tabs,
thumb-reach review, onboarding for beginners, add-word sheet, account and people pages). Four independent
reviewers examined the result; every critical and important finding is fixed and re-tested. All checks run in
a cloud sandbox with synthetic data; no real phone and no production data were used.

Recommendation: see §15.

## 2. What users can now do

- **Owner (Daniel):** everything as before on the same data (decks, presets, FSRS, advanced settings, stories,
  dictionary, imports, offline sync), plus: invite people (Settings → People: link with Copy/Share), see and
  revoke invitations, disable/enable accounts, create a recovery link, see own devices and sign them out.
- **Invited learner:** accept an invitation on the phone (username, password, show-password toggle), three-step
  onboarding (language, daily new words, first words), add words with AI ("Study today" or "★ List"), review with
  large bottom buttons and Undo, browse words, see progress, change password, sign out. Daily limits for AI cost
  and new speech; a clear "Daily limit reached. You can still study." message. AI runs on the owner's Codex
  subscription (T66): at most 10 % of its 5-hour window per day; then "Ask Daniel for more" sends a message to the
  owner's Postbote chat "🀄 BBM"; the owner answers "ok" (or approves in Settings → People) for another 10 %.
  Members cannot choose the model.
- **Everyone:** sessions per device, logout clears browser storage, account switch on a shared device shows no
  previous data.

## 3. Architecture before and after

Before (revision 28421dac, `ARCHITECTURE.md`): one SQLite file, one optional password, module-level globals for
Undo, queues, day cutoff, locked decks, job status and logs; seven separate commits per review; browser state in
~40 localStorage keys shared by whoever used the browser.

After:
```
request → web_auth (cookie session | Basic; CSRF same-origin; cross-site /api refused)
        → accounts.db (accounts, invitations, sessions, recovery, audit, login throttle)
        → ContextVar(account)  — fails closed in multi-user mode
             ├─ get_db() → that account's SQLite file (owner: data/srs.db in place; members: data/users/<id>/srs.db)
             ├─ ScopedDict/ScopedSet → queues, jobs, progress, caches per account
             ├─ files_dir() → account file root
             ├─ account_context.spawn/submit → threads carry the account (raw threads forbidden by test)
             └─ limits → per-member AI budget, model allow-list, concurrency, TTS characters
route_policy.py: every route classified public/member/owner/admin, enforced by test.
```
Review path: one `database.transaction()` (BEGIN IMMEDIATE) for card update, log, conjugation (savepoint),
siblings, burying and the persisted operation (op_id, Undo record). Single-user mode (MULTI_USER unset) keeps the
old behaviour on the same code.

## 4. Major engineering decisions and reasons (`DECISIONS.md`)

| Decision | Reason |
|---|---|
| D1 One database file per account; the owner's file adopted in place | No rewrite of 6+ years of history; isolation by construction (no forgotten `WHERE account_id`); a member can be backed up, restored or deleted as one file |
| D2 Account in a ContextVar that fails closed | A forgotten context raises instead of reading the owner's data |
| D3 Shared, immutable resources (lexicons, TTS files addressed by text hash) | Cost and disk; the only residual signal is "this exact text was spoken before" (accepted, S4) |
| Review op_id + card_version + persisted Undo | Lost responses, double taps and second devices are normal on phones |
| Members limited to cheap models, daily budget, 4 parallel calls | The owner pays every provider key |
| D13 Remove the e-book reader as well | Product owner decision 2026-12-19 |
| Rollout through `main` with `MULTI_USER` off first | The server deploys `main` every minute; a side branch would fight the cron (review finding O1) |

## 5. Migration and data preservation evidence (`MIGRATION.md`)

- `scripts/adopt_owner.py`: preflight (integrity, foreign keys, required tables, disk), verified backup with
  manifest, row-level fingerprint of every table before and after, owner account pointing at the existing file,
  additive `init_db()`. Exit 0 only if every pre-existing row is identical and no rows appeared in cards, review
  log, entries or stories. **Verified** on a synthetic legacy database (90 words, 270 cards, 1,186 reviews; and ×74)
  in `tests/test_owner_adoption.py` and by a CLI rehearsal on a scratch copy; repeatable after interruption.
- Known accepted difference: `init_db()` (also run on every start of the old code) normalises `due` of learning
  cards on a future day from datetime to date.
- **Not done:** a run on a copy of the real production database. That needs the product owner's approval and
  is step A of the rollout (OPERATIONS §3).

## 6. Account isolation evidence

- Tests: `test_account_context.py`, `test_account_memory_isolation.py` (Scenarios C, I), `test_route_authorization.py`
  (every route's class), `test_no_raw_threads.py`, `test_account_browser_state.py` + Node `account_state.test.cjs`
  (Scenario J), `test_auth_routes.py` (Scenarios A, B, O), `test_settings_scope.py` (Scenario H),
  `test_cost_limits*.py` (Scenario N).
- Browser runs (Chromium): owner and members on one server; logout leaves localStorage/sessionStorage empty, Back
  lands on `/login`, `/api/*` answers 401; the next account sees none of the previous data.
- Independent security review (round 1): no cross-account leak, no authorization hole. Its two important findings
  (translation thread without account, aborted streams uncounted) are fixed (`cafe557`).

## 7. Review reliability evidence (`tests/test_review_operations.py`, `test_transaction.py`, `test_scenario_m.py`)

- Fault injection at every write step leaves the database unchanged (Scenario F).
- Same op_id twice = one review, second answer replayed (Scenario E); different payload → 409; replay of an undone
  op → 409 `op_undone`.
- Stale card version → 409 with the current card (Scenario G).
- Undo: per browser session, survives restart, repeated Undo walks back, refuses (and closes) an operation whose
  card was reviewed, suspended or reset since, conjugation pattern state protected across tabs (Scenario D).
- Two accounts: separate operations and Undo; same op_id string in two accounts = two reviews (Scenario M).
- Scheduling code (`srs.py`, `fsrs.py`, `queue_manager.py`) is identical to `main`; characterization tests pass
  (Scenario P).

## 8. UX improvements (`MOBILE-UX.md`)

Bottom tab bar (Learn, Words, Add, Progress, Me); review with thumb-reach grade buttons (~86×60 px), Undo
snackbar, resume after interruption; invitation and recovery pages; three-step onboarding and empty states;
add-word sheet with target toggle and language placeholders; account page (password, devices, limits, sign out);
People page for admins; settings scope tags (device / account / language / deck); members see no owner-only
controls. Selectable style (Settings → Appearance → Style: Paper default, Classic, Jade, Bold; light and dark;
per device), all eight combinations checked at 390 px. Visual sweep at 320/360/375/390/430/768/1280 px, light and dark, owner and member: no horizontal scroll,
no console errors (emulated, `TESTING.md`). Independent mobile review findings: `FINAL-REVIEW.md` §Mobile.

## 9. Performance measurements (`PERFORMANCE.md`)

Same container, same data, before/after. Large data (≈20,000 cards): next card 3,123 → 63 SQL statements
(171 → 156 ms), deck list 3,261 → 155 statements. Three accounts reviewing at once: 0 lock errors (separate files).
Word list 5.8 MB raw / 122 KB gzipped. Startup ≈1.5 s.

## 10. Test results

Python (pytest, `-n 8`): 2050 passed, 4 skipped (need a live AI key), 0 failed. Node: 137 passed, 0 failed.
No test reaches the network (`tests/conftest.py`). CI now installs `requirements.txt` (it lacked `argon2-cffi`).
Baseline before the project: 2442 passed, 6 failed (sandbox), Node 18 failed — the drop in count comes from
deleting the tests of removed features.

## 11. Independent review results (`FINAL-REVIEW.md`)

Round 1, four reviewers with separate assignments. Critical: 4 (rollout fights the cron, rollback undone by the
cron, CI missing a dependency, backup sets copying archived media every 6 h) — all fixed. Important: 12 — all
fixed (conjugation Undo across tabs, uncounted member AI costs ×2, operator commands without venv/user,
environment checklist, stale docs, missing admin screen…). Minor: fixed or accepted with reasons in the table.
Round 2 (one fresh reviewer on all fixes and T66): 3 important (self-approval by an admin, Matrix reply
resolving the wrong request, calibration skewed by the owner's outside use) and 7 minor findings — all fixed with
tests; one note left open (stream abort accounting on a real disconnect, not checkable here).

## 12. Remaining limitations

- Verified only in emulation; no real iPhone/Android check; safe-area insets not testable here.
- Adoption not yet run on a copy of the real production database (rollout step A).
- AI budget is checked before a call, not reserved: up to 4 parallel calls can each overshoot a little.
- Undo refused once (409) after the card was changed elsewhere; that review then stays.
- 10 wrong passwords lock new logins of that username for 15 minutes (also the owner; open sessions keep working).
- `/api/logs` is admin-only and shows other people's log lines: keep the owner the only admin during the pilot.
- Daily-target fill runs on each next-card request (~75 ms at 20k cards); whole word list in one response.
- The shared TTS cache can tell whether an exact text was spoken before.
- Archived feature folders in `data/` are not in backup sets (listed with size in each manifest).
- Codex share is an estimate: the subscription only reports whole percent for everyone together, so member
  tokens are converted with a self-calibrating factor (`codex_quota.py`). The Matrix path is tested with fakes only
  until `deploy/bbm-chat-einrichten.sh` has run on the server.
- Offline laptop sync is owner-only; `sync_offline.sh`'s default SSH target is outdated since #1730.

## 13. Exact rollout procedure

`OPERATIONS.md` §3: A rehearsal on a backup copy → B merge the PR to `main` (single-user, no data change) →
C environment (`MULTI_USER`, `PUBLIC_BASE_URL`, `TRUST_PROXY`, limits; keep `AUTH_*`) → D adoption window
(stop, backup, dry run, apply, `MULTI_USER=1`, start, first set) → E smoke checks. Operator script template included.

## 14. Exact rollback procedure

`OPERATIONS.md` §4: Level 1 `MULTI_USER=0` + restart (seconds, same data); Level 2 revert the merge on `main`
via PR after a final backup set; Level 3 restore the pre-migration backup or a set.

## 15. Release recommendation

**READY WITH DOCUMENTED LIMITATIONS** — for a controlled pilot with a few invited people.

Reasons: every definition-of-done item in `PROJECT.md` §27 has evidence (tests, scenario runs, browser checks,
two review rounds with all critical/important findings fixed); scheduling is unchanged; the owner's data is
adopted in place with a verified backup and an instant rollback (`MULTI_USER=0`).

Before or during the pilot, still to do (none blocks the merge itself):
1. Rollout step A: rehearse the adoption on a copy of the real production database (`OPERATIONS.md` §3).
2. Run `sudo bash deploy/bbm-chat-einrichten.sh` once on the server, then send one test request (Matrix path is
   tested with fakes only).
3. Check the app once on a real phone (iPhone and Android), especially safe-area insets and the bottom bar.
4. Watch the Codex factor in Settings → People during the first days; adjust `CODEX_MIN_TOKENS_PER_PERCENT`
   if members are blocked too early or too late.

Nothing has been merged to `main`, deployed or migrated. That needs the product owner's explicit approval.
