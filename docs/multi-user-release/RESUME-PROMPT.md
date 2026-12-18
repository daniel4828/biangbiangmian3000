# Continuation prompt (paste into Codex, Claude Code or another agent)

Continue the BBM multi-user release on branch `release/multi-user`.
1. Read `AGENTS.md` and the fixed rules in `CLAUDE.md`.
2. Read `docs/multi-user-release/HANDOVER.md`, `PROJECT.md`, `PLAN.md` and `DECISIONS.md`.
3. Check the branch, uncommitted changes, recent commits, `tasks/*.md` and running processes. The repository is authoritative.
4. Verify partial work, then resume the highest-priority unfinished task in `PLAN.md`.
5. Use subagents where useful; they must not run Git. Review and test their work yourself.
6. Update PROGRESS, PLAN, TESTING and HANDOVER after every task and commit small checkpoints.
7. Continue autonomously until `PROJECT.md` part 1, section 27 is satisfied.

Restrictions you inherit: no merge into `main` (it deploys automatically), no live data migration, no deployment without the product owner's explicit authorization. Synthetic test data only. The user wants reports in English, with their own messages first restated in French.
