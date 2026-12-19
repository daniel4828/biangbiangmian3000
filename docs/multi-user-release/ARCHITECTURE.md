# Architecture

## Current (verified by reading revision 28421dac)
- FastAPI app built in `main.py`; 250+ routes in `routes/`; persistence in `database/`; vanilla JS in `static/`; no service worker.
- `database.core.get_db()` opens `DB_PATH` on each call. Exceptions: `scripts/fsrs_optimize.py`, `scripts/offline_sync_server.py`, `scripts/offline_tts_manifest.py` open files directly.
- Auth: optional single user from `AUTH_USERNAME`/`AUTH_PASSWORD`, signed one-year cookie, Basic Auth fallback for scripts.

### Confirmed single-user assumptions
Historical (before #1748). books.py, podcast.py, audio.py, knowledge/mailbox.py were removed in T06/T09.

| State | Where | Consequence with two people |
|---|---|---|
| Undo stack | `routes/review.py` `_undo_stack` (unbounded, lost on restart) | Undo reverses the latest review of anybody |
| Review queues | `routes/utils.py` `queue_mgr`, keyed by deck ID | IDs collide between accounts |
| Day cutoff | `database/core.py` `_day_cutoff_hour` | One person's setting applies to all |
| Locked decks cache | `database/decks.py` `_locked_deck_cache` | Wrong deck lists |
| Story generation, progress, log, sources, cancel | `ai.py`, `routes/story.py` | Status and text leak |
| Jobs | `routes/imports.py`, `books.py`, `podcast.py`, `audio.py`, `tasks.py`, `review.py` | Status, errors and results leak |
| Mail sender cache | `knowledge/mailbox.py` | Private mail metadata leaks |
| Log buffer | `main.py` `/api/logs` | Contains studied words of everybody |
| Files | `data/books`, `data/audio/source` | Uploads share one folder |
| Browser | `localStorage` (about 40 keys) | Preferences and queue survive an account switch |

### Review write path
`POST /api/review` performs, each with its own commit: note, leech mark, `update_card`, `insert_review`, conjugation record, sibling repulsion, burying. A crash in between leaves a partial review, and a retried request reviews twice. `undo_review` also does not restore `learning_again_count` or `is_leech`, nor due dates moved by sibling repulsion (to confirm with tests).

## Target
```
request -> session cookie -> accounts.db -> ContextVar(account)
                                             |-> get_db() -> that account's SQLite file
                                             |-> AccountScoped memory (queues, jobs, caches)
                                             |-> account file root (books, uploads)
                                             `-> background helper copies the context
```

## Ownership matrix (target)
| Class | Resources |
|---|---|
| Private to one account | Everything in the learning DB: decks, cards, entries, reviews, stories, presets, settings, knowledge, books, audio tracks; uploaded files |
| Shared, immutable | Lexicons, HSK and frequency lists, static files, TTS files addressed by text hash |
| Application-wide | Environment variables, provider keys, resource limits |
| Administrative | Accounts, invitations, sessions, audit entries |
| Temporary, per account | Queues, jobs, progress |
