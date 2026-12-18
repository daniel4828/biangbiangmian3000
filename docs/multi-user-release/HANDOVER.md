# BBM Engineering Handover

## Project objective
Invitation-only multi-user release for family and friends with private data, reliable reviews and intact owner history. Definition of done: `PROJECT.md`, part 1, section 27, plus part 3 (removed features) and part 4 (the smartphone experience is a primary release criterion).

## Original assignment
`docs/multi-user-release/PROJECT.md` (verbatim). Tracking issue: #1748.

## Current repository state
Branch `release/multi-user`, based on `main` 28421dac. Worktree: `.claude/worktrees/multi-user-release`. No application code changed yet.

## Current milestone
M0, then M1 (behaviour protection).

## Completed and verified
Baseline (`TESTING.md`); T01 review characterization tests; T02 Node harnesses (103/103).

## Implemented but unverified
Nothing.

## Work in progress
T01, T02, T30; next T10 (`database/core.py`, account context).

## Active subagent assignments
Running: T05 (backend map; frontend map is stored in `tasks/T05.md`), T10 (`account_context.py`, `database/core.py`, locked-deck cache), T30 (six corrections after review), T59 (mobile UX design). Done: T01, T02 (Node part). Scope and progress: `tasks/<TASK-ID>.md`.

## Important architectural decisions
`DECISIONS.md`: one database file per account; the owner keeps `data/srs.db` in place; identity in a ContextVar that fails closed.

## Current technical problems
19 Python tests attempt network access (`TESTING.md`). Six strict expected failures in `tests/test_review_characterization.py` mark real review defects that T20 to T22 must fix.

## Test status
See `TESTING.md`.

## Next actions
1. Collect T01, T02, T30. 2. T05 to T08: remove discontinued features first (D9). 3. T10, then T11 and T20.

## Safety and release constraints
No merge to `main`, deployment or live migration without explicit authorization from the product owner. This overrides R1/R3 in `CLAUDE.md`. Never use `data/srs.db` for tests.

## Recovery instructions
Run `git status` and `git log --oneline -15`, compare with `PLAN.md` and `tasks/`. The repository wins over the documents. Verify partial work; do not discard it.
