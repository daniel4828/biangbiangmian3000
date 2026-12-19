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
Baseline; T01; T02 Node part; T05; T06/T07 (removal, verified 2026-12-19); T10; T30; T50 (18 tests).

## Implemented but unverified
Nothing.

## Work in progress
T20-T22, T31, T60, T11+T40 (see below).

## Active subagent assignments
(2026-12-19, cloud session) Running in parallel with disjoint files: T20-T22 (`routes/review.py`, `database/core.py`, `schema.sql`, `static/js/review.js`; spec `tasks/T20.md`), T31 (`web_auth.py`, `routes/account.py`, `main.py`, `scripts/accounts.py`, `static/invite.html`/`recover.html`; spec `tasks/T31.md`), T60 (`static/index.html`, `style.css`, `app.js`, `home.js`, `misc.js`, `nozoom.js`), T11+T40 (`account_context` use in `routes/{books,imports,story,sync,tasks,utils}.py`, `ai.py`, `tts.py`, `codex_sub.py`, `queue_manager.py`). If the session ends before they report, their edits are uncommitted in the worktree: run the suites, review `git diff`, and either finish or commit per task. Done: T01, T02 (Node), T05, T06, T07, T10, T30, T50, T59.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
19 Python tests attempt network access (`TESTING.md`). Six strict expected failures in `tests/test_review_characterization.py` mark real review defects that T20 to T22 must fix.

## Test status
See `TESTING.md`.

## Next actions
1. Review/test/commit T20-T22, T31, T60, T11+T40 one by one. 2. Apply the `routes/review.py` follow-ups from T40. 3. T41 (route authorization matrix, owner-only/admin-only), T42 (browser state per account), T43 (AI limits), T44 (settings scope). 4. T61-T64 mobile review, onboarding, entry; visual verification. 5. T51, T70, T71, T80, T08, T90 final review and report.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
