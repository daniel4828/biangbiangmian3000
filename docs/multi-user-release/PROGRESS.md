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
