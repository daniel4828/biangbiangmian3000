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
Baseline (`TESTING.md`); T01 review characterization tests; T02 Node harnesses (103/103).

## Implemented but unverified
Nothing.

## Work in progress
T01, T02, T30; next T10 (`database/core.py`, account context).

## Active subagent assignments
(2026-12-18, cloud session) Running: T06 step B backend removal, T07 step B frontend removal, T50 owner adoption. Implementers cannot delete files: they blank them and list paths in `tasks/T06-delete.txt` / `T07-delete.txt`; the orchestrator runs `git rm`. Specs written and waiting: `tasks/T20.md` (T20-T22), `tasks/T31.md`. Done earlier: T01, T02 (Node part), T05, T10, T30, T59.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
19 Python tests attempt network access (`TESTING.md`). Six strict expected failures in `tests/test_review_characterization.py` mark real review defects that T20 to T22 must fix.

## Test status
See `TESTING.md`.

## Next actions
1. Collect T06/T07 step B and T50, review, `git rm` listed files, run suites. 2. T20-T22 (spec `tasks/T20.md`) and T31 (spec `tasks/T31.md`). 3. T11/T40 account-scoped memory, then T41-T44, T60-T64.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
