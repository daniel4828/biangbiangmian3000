# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27.

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Worktree: `.claude/worktrees/multi-user-release`. No application code changed yet.

## Current milestone
M0, then M1 (behaviour protection).

## Completed and verified
Baseline test results (`TESTING.md`).

## Implemented but unverified
Nothing.

## Work in progress
T01, T02, T30; next T10 (`database/core.py`, account context).

## Active subagent assignments
T01, T02 and T30 run in parallel on separate files. Scope and progress: `tasks/<TASK-ID>.md`.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
18 Node tests already fail on `main`. Some Python tests attempt network access.

## Test status
See `TESTING.md`.

## Next actions
1. Finish T00. 2. T01 and T02. 3. T10, then T11 and T20.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
