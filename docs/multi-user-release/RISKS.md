# Risks and open problems

| ID | Risk | Mitigation | State |
|---|---|---|---|
| R1 | Merging to `main` deploys within about a minute | Work only on `release/multi-user` | Open |
| R2 | A background thread without account context | Fail-closed `get_db()`, one helper, test that forbids raw threads | Open |
| R3 | Logs contain learning content | T71 | Open |
| R4 | Provider keys are paid by the owner | Per-account limits (T43) | Open |
| R5 | Other open PRs and worktrees touch the same files | Do not modify them; rebase deliberately | Open |
| R6 | Laptop sync replaces the whole local DB | Owner-only (T51) | Open |
| R8 | A fresh database seeds "Anki Default" with 9999 new cards per day and steps `11m 10m`; unsuitable for beginners | New accounts get a beginner preset (T62); the owner's presets stay unchanged | Open |
| R9 | An administrator can create a recovery link and so sign in as another member | Audit entry, all sessions revoked, member's old password stops working; owner account excluded. Explain it to the product owner | Open |
| R7 | The repository is public | No personal data or host details beyond what is already published | Open |
