# Progress (Europe/Berlin)

## 2026-12-18
- Branch `release/multi-user` created from `main` 28421dac in its own worktree.
- Assignment stored verbatim in `PROJECT.md`.
- Tracking issue #1748 created.
- Baseline tests run; results in `TESTING.md`.
- Read auth, review, queue, sync, backup and deployment code; confirmed single-user state in `ARCHITECTURE.md`.
- Decided D1 to D3 and D8; D4 to D7 proposed.
- Product decision received: remove podcasts, audiobooks, transcription, e-mail import, Instagram and related acquisition (D9). T05 to T08 inserted before T10.
- Product decision received: mobile first (D10). T59 to T64 define the work; T59 (audit and design) started.
- T02 Node part verified: 103/103 pass, diff reviewed, no assertion weakened. Open: the 19 Python tests that attempt network access.
- T01 delivered: 80 behaviour tests plus 6 strict expected failures that reproduce real defects (double submission, partial write, four incomplete Undo fields).
- T30 reviewed: 33 tests pass; six corrections requested before commit.
- T10 started (account context).
- T30 corrections reviewed; orchestrator additionally closed a throttle bypass with malformed usernames. 44 tests. Not yet connected to HTTP (T31).
- T10 verified: account context and per-account database, fail closed. Full suite with `-n 6`: 2587 passed, 4 skipped, 6 xfailed; failures: 6 known `install_cron` sandbox failures and 1 wrong test expectation, corrected and rerun.
- One earlier `-n 6` run aborted with "Different tests were collected"; not reproduced in the next run, cause unknown.
- T05 maps delivered (backend and frontend). T06/T07 start with a preparation step: move the parts the core needs out of the modules to be removed.
- T59 design reviewed and accepted (`MOBILE-UX.md`). It is based on source reading only; nothing was rendered, so sizes and contrast must be checked during T60 to T64.
- T06/T07 step A verified: mail sender, known words, word routes, word tools, key capture and Archive moved out of the discontinued modules. Frontend move checked line by line (only comments differ), Node 104/104.
- Startup no longer changes archived rows: purge, cache flush, transcript rewrite, job reset, status recovery and `processed_at`/`platform` backfill removed; tests that pinned them removed, `tests/test_archived_data_untouched.py` added.
- A hardcoded recipient address was removed from the code (it remains in the public Git history). The reminder mail now needs `NOTIFY_EMAIL_TO` or the existing database setting.

## 2026-12-18/19 (cloud Claude Code session, branch `claude/gallant-ptolemy-envmog`)
- Took over from the interrupted session; repository matched the documents (7 commits, clean tree). Full suite green.
- Fixed the "Different tests were collected" xdist flake: `test_bad_cookies_rejected` built parametrize ids from `time.time()`.
- T06/T07 step B verified: discontinued backend (podcast, knowledge, audio, mailbox, search, home), scripts, 6 dependencies, frontend screens and 41 test files removed; 135 files, -34,586 lines. No table dropped, startup no longer writes archived tables. Retired story modes answer 400; old stories still display with plain-text sources. Suite 1782 passed / 6 xfailed; Node 80/80; headless smoke at 390 px and 1280 px: no console errors, no failed requests, no calls to removed endpoints, no horizontal scroll.
- T50 owner adoption tool (preflight, online backup with manifest, semantic fingerprint, idempotent apply, restore check): 18/18 tests on a synthetic "Alice" legacy DB (270 cards in all states, 1,186 reviews).
- Kept on purpose (D11): e-book reader, `paste`/`kahneman` modes. `mailer` falls back to the stored legacy reminder address (read-only).
- Started in parallel: T20-T22, T31, T60.
- T60 mobile shell: rendered at 320/360/375/390/430/768/1280 px, light and dark: no horizontal scroll, no console errors, 5 tabs 56 px tall, composer above the tab bar, desktop without tab bar. Simulated viewports only (no real device).
- T11/T40: process registries per account (`account_state.ScopedDict/ScopedSet`, queue manager proxy), all background threads through `account_context.spawn/submit`, enforced by `tests/test_no_raw_threads.py`.
- T31: multi-user login, invitations, recovery, admin API, CSRF same-origin check, CLI `scripts/accounts.py`; 106 auth tests green, legacy single-user mode unchanged.
- T20-T22: one transaction per review, op_id replay, 409 for stale cards, persistent per-session Undo; the 6 strict xfails now pass. Full suite 1887 passed. Browser check on a simulated iPhone 13: 3 double-tapped ratings produced exactly 3 POSTs with op_ids; Undo 200.
- Scenario N: `/api/tts-file` answers 503 when the speech provider fails (was a 500 traceback); found while testing in the sandbox without network.
- Started: T41 (route authorization), T61 (mobile review screen), T80 (backup/restore, rollout/rollback).
- T41 verified: every route classified in `route_policy.py` (226 routes; the first test run only saw 15 because FastAPI 0.168 stores included routers lazily, enumerator fixed). Admin: logs, restart, account admin. Owner: laptop sync, server-side imports, Codex subscription, Kahneman file. Members get their own costs without provider balances. Full suite 1915 passed.
- T61 and T80 subagents stopped at a usage limit; partial work checkpointed as `wip` commit 56699c8, not yet reviewed.
- 2026-12-19 (cloud session, continued): T61 committed (Undo as 6 s snackbar + card menu item after an overlap at 320 px); T80 rehearsed end to end; T43 and T71 committed.
- T09 / D13: e-book reader removed (code, routes, UI, `pypdf`; tables kept as archive; old book stories readable, Again falls back to a plain sentence; `tests/test_book_mode_retired.py`).
- Browser walk-through found a real bug: accepting an invitation failed with 403 csrf (`Origin: null` because of `referrer: no-referrer`). Fixed and tested.
- Tests hermetic (network blocked in `conftest.py`); flaky `TestGetStory` fixed (background top-up thread disabled in that file).
- T70: `scripts/bench_journeys.py`; N+1 in daily-target fill fixed (3,108 -> 63 statements per next-card request); results in `PERFORMANCE.md`.
- T42/T44: account page, sign out (Clear-Site-Data + JS fallback, `/api/*` no-store), scope tags, Codex/logs hidden for members. Scenario J verified in the browser.
- Plan statuses corrected: commit 715af8d had marked T42/T44/T51/T63/T70 done by mistake.
