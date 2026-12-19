# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27, plus part 3 (removed features) and part 4 (the smartphone experience is a primary release criterion).

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Since 2026-12-18 evening a cloud Claude Code session continues the work on branch **`claude/gallant-ptolemy-envmog`** (the cloud session may only push there). It started from `origin/release/multi-user` 759ea3d; **the newest work is on `claude/gallant-ptolemy-envmog`**. Whoever continues: `git fetch origin && git log --oneline origin/release/multi-user..origin/claude/gallant-ptolemy-envmog`, then fast-forward `release/multi-user` to it (it is a strict descendant). Never merge either into `main` without the product owner's approval.

## Current milestone
M7 (mobile UX: T62 onboarding running, T63/T64 next), then M10 (T90 review and final report).

## Completed and verified
Baseline; T01; T02 (hermetic: `tests/conftest.py` blocks every non-loopback connect and unsets proxies); T05; T06/T07 removal; T09 e-book reader removal (D13, code gone, tables kept); T10; T11/T40; T20-T22; T30; T31 (+ fix 2026-12-19: invitation/recovery form POSTs sent `Origin: null` and were refused, now decided by `Sec-Fetch-Site`); T41; T42 browser state per account + logout + account page (Scenario J checked in Chromium, iPhone 13 profile); T43 AI/TTS limits; T44 settings scope tags + role visibility; T50; T60; T61 mobile review screen; T70 performance (`PERFORMANCE.md`, N+1 fixed); T71 private logs + `/api/health`; T80 multi-file backup/restore rehearsed (`OPERATIONS.md`). Full suite 2026-12-19: 1892+ passed, 0 failed; Node 93 passed.

## Implemented but unverified
T51: every sync route is owner-only (T41 test `test_sync_routes_are_owner_only`); Scenario M as an end-to-end offline test is still open.

## Work in progress
T62 invitation texts, 3-step onboarding for new members, empty states (`tasks/T62.md`).

## Active subagent assignments
T62 implementer (started 2026-12-19). If it is not running any more, check `git status` for its uncommitted files and the Status line in `tasks/T62.md`.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
None blocking. Documented limitations: `PERFORMANCE.md` (daily-target fill on every next-card request; whole word list in one response, 122 KB gzipped for 6,660 words). Real-device checks have not been done (simulated viewports only).

## Test status
See `TESTING.md`.

## Next actions
1. Review/test T62; browser walk: invitation -> onboarding -> add word -> first review at 320/390 px.
2. T63: Add screen on the phone (keyboard never hides the action), unify mixed-language labels to English (D12 Q4).
3. Leftovers: `static/js/misc.js` click logger sends element text to the server (stop); Again-regen/top-up have no visible error on a budget 429.
4. T64 visual verification at 320/360/375/390/430/768/1280 + independent mobile review; T51 Scenario M test.
5. T90 independent review, fixes, final report (15 sections + recommendation). No merge/deploy/live migration without the product owner's approval.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
