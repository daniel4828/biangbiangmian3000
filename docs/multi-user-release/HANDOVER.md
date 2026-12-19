# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27, plus part 3 (removed features) and part 4 (the smartphone experience is a primary release criterion).

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Since 2026-12-18 evening a cloud Claude Code session continues the work on branch **`claude/gallant-ptolemy-envmog`** (the cloud session may only push there). It started from `origin/release/multi-user` 759ea3d; **the newest work is on `claude/gallant-ptolemy-envmog`**. Whoever continues: `git fetch origin && git log --oneline origin/release/multi-user..origin/claude/gallant-ptolemy-envmog`, then fast-forward `release/multi-user` to it (it is a strict descendant). Never merge either into `main` without the product owner's approval.

## Current milestone
M0, then M1 (behaviour protection).

## Completed and verified
Baseline; T01; T02 Node part; T05; T06/T07 removal; T10; T11/T40 per-account memory and threads; T20-T22 review transaction, op_id retry, persistent Undo; T30; T31 multi-user auth; T41 route access classes (`route_policy.py`), per-account files, startup migration of all account DBs; T50 owner adoption. Full suite 1915 passed, 0 failed (2026-12-19).

## Implemented but unverified
T60 mobile shell (rendered and measured, simulated viewports only). Commit 56699c8 `wip:` holds PARTIAL, UNREVIEWED work of T61 (mobile review screen: `static/js/review.js`, `static/mobile.css`, `static/index.html`, `static/app.js`, `static/js/boot.js`, `tasks/T61.md`) and T80 (backup/restore: `scripts/backup_all.py`, `scripts/restore_set.py`, `scripts/backup_db.sh`, `scripts/backup_retention.py`, `database/accounts.py`, `tests/test_backup_restore.py`). Both subagents stopped at a usage limit mid-task. Review the diff of 56699c8, finish, run the suites.

## Work in progress
T61, T80 (see above).

## Active subagent assignments
None running (2026-12-19: T61 and T80 subagents were stopped by a usage limit; their partial work is in commit 56699c8).

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
19 Python tests attempt network access (`TESTING.md`). Six strict expected failures in `tests/test_review_characterization.py` mark real review defects that T20 to T22 must fix.

## Test status
See `TESTING.md`.

## Next actions
1. Finish/review/test T61 and T80 (commit 56699c8).
2. T42 browser state per account (localStorage namespacing, clear on logout), logout button and account screen in the shell (T62), invitation/onboarding/empty states (T62), settings: hide Codex option for members.
3. T43 AI/TTS cost limits per account; T44 settings scope shown in the UI.
4. T63 mobile vocabulary entry; T64 visual verification at 320-430 px + independent mobile review.
5. T51 offline sync owner-only check; T70 performance baseline; T71 health check and logs without learning content; T08 archive plan.
6. T90 independent review, fixes, final report with recommendation. No merge/deploy/live migration without the product owner's approval.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
