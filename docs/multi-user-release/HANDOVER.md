# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27, plus part 3 (removed features) and part 4 (the smartphone experience is a primary release criterion).

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Since 2026-12-18 evening a cloud Claude Code session continues the work on branch **`claude/gallant-ptolemy-envmog`** (the cloud session may only push there). It started from `origin/release/multi-user` 759ea3d; **the newest work is on `claude/gallant-ptolemy-envmog`**. Whoever continues: `git fetch origin && git log --oneline origin/release/multi-user..origin/claude/gallant-ptolemy-envmog`, then fast-forward `release/multi-user` to it (it is a strict descendant). Never merge either into `main` without the product owner's approval.

## Current milestone
M7 closing: T64 visual sweep done, independent mobile review running (2026-12-19). Then M10 (T90 review and final report).

## Completed and verified
Baseline; T01; T02 (hermetic: `tests/conftest.py` blocks every non-loopback connect and unsets proxies); T05; T06/T07 removal; T09 e-book reader removal (D13, code gone, tables kept); T10; T11/T40; T20-T22; T30; T31 (+ fix: invitation/recovery POSTs sent `Origin: null`, now decided by `Sec-Fetch-Site`); T41; T42 browser state per account + logout + account page (Scenario J); T43 AI/TTS limits + members limited to `MEMBER_AI_MODELS` (default gpt-6-luna, `limits.effective_model`, review finding 5); T44 settings scope tags; T50; T51 (Scenario M: `tests/test_scenario_m.py`); T60; T61; T62 onboarding (walk at 320x568); T63 add-word sheet; T70 performance (`PERFORMANCE.md`); T71 private logs + `/api/health` + click logger sends no element text; T80 backup/restore (`OPERATIONS.md`). Security review findings 1-6 fixed (cross-site `/api/*` refused, browser Basic checked, due-notify owner-only, TTS cache private, tts.preload scoped, member models). Full suite 2026-12-19: 1915 passed, 4 skipped, 0 failed; Node 107 passed.

## Implemented but unverified
T64: sweep at 320/360/375/390/430/768/1280, light+dark, owner+member: 0 horizontal scroll, 0 console errors (script `scratchpad/vis2.js` style; touch targets fixed in `static/mobile.css` T64 block). Independent mobile review pending; real-device check not done.

## Work in progress
T64 independent mobile review (general-purpose agent, Playwright against a scratch server on port 8013). Fix its findings, then T90.

## Active subagent assignments
Four read-only reviewers started 2026-12-19 (none edits files): mobile UX (Playwright on port 8013), T90 data integrity/scheduling/undo/migration, T90 isolation/privacy/auth, T90 docs/rollout/offline/dependencies. If they are gone, rerun the same four assignments (PROJECT §26 list) and collect findings into `FINAL-REVIEW.md`.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
None blocking. Documented limitations: `PERFORMANCE.md` (daily-target fill on every next-card request; whole word list in one response, 122 KB gzipped for 6,660 words). Real-device checks have not been done (simulated viewports only).

## Test status
See `TESTING.md`.

## Next actions
1. Fix findings of the independent mobile review; mark T64 VERIFIED (real-device check stays listed as not done).
2. T90: final independent review against PROJECT §27, then final report (15 sections + recommendation) in `FINAL-REPORT.md`.
3. Known limitations to carry into the report: AI budget is checked before a call, not reserved (one call can overshoot slightly); `/api/logs` is admin-only, so promote only the owner during the pilot; login throttle needs correct proxy headers (`--proxy-headers`, `FORWARDED_ALLOW_IPS`) on the server; simulated viewports only; daily-target fill per request; whole word list in one response.
4. No merge/deploy/live migration without the product owner's approval.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
