# Performance (T70)

Measured with `scripts/bench_journeys.py` (run from the repo root:
`.venv/bin/python scripts/bench_journeys.py --sizes small,large --repeat 20 --concurrency 3 --out bench.json`).
Same machine (cloud sandbox container), same data, before and after, 2026-12-19. FastAPI `TestClient`, so
no network time; single-user mode for the journeys, three accounts with own databases for the concurrency run.

Data: `small` = the synthetic legacy database of `tests/legacy_fixtures.py` (90 words, 270 cards, 1,186 reviews).
`large` = the same multiplied ×74 (6,660 words, ≈20,000 cards, ≈88,000 reviews, 2,368 cards due in the measured deck).

## Results (warm median ms / SQL statements per request)

| Journey | size | before ms | before SQL | after ms | after SQL |
|---|---|---|---|---|---|
| decks | small | 92.23 | 198 | 81.31 | 158 |
| review_start | small | 32.95 | 106 | 28.04 | 66 |
| review_rating | small | 34.92 | 85 | 27.9 | 85 |
| review_next_card | small | 36.24 | 93 | 28.41 | 67 |
| search_words | small | 8.8 | 2 | 7.39 | 2 |
| browse_words | small | 22.91 | 1 | 18.46 | 1 |
| browse_big_deck | small | 8.93 | 1 | 7.27 | 1 |
| stats | small | 10.82 | 6 | 8.52 | 6 |
| story_fetch | small | 9.2 | 1 | 7.27 | 1 |
| decks | large | 313.47 | 3261 | 275.83 | 155 |
| review_start | large | 168.98 | 3169 | 155.57 | 63 |
| review_rating | large | 67.78 | 82 | 62.55 | 82 |
| review_next_card | large | 170.89 | 3123 | 155.74 | 63 |
| search_words | large | 15.83 | 2 | 13.24 | 2 |
| browse_words | large | 666.82 | 1 | 639.66 | 1 |
| browse_big_deck | large | 7.51 | 1 | 6.98 | 1 |
| stats | large | 169.87 | 6 | 162.94 | 6 |
| story_fetch | large | 8.29 | 1 | 6.82 | 1 |

Startup (fresh process): `import main` ≈1.4–1.9 s, `init_db()` on an existing database 4–8 ms.

Concurrency, three accounts each doing 20 ratings + next card at the same time (small data):
wall 3.9 s, rating median ≈87 ms / p95 ≈94 ms, next card median ≈97 ms / p95 ≈110 ms,
0 `database is locked` errors (before: 4.1 s, rating ≈96 ms). Separate databases per account
mean no write lock is shared between learners.

## Fixed

- **N+1 in the daily target fill** (`database/daily_target.py`, `ensure_daily_target._limit`): the
  preset override was read once per candidate card, 3,108 statements per "next card" request on the
  large data. Cached per call → 63 statements. Guarded by `tests/test_query_counts.py` (fails with
  the old code: 42 lookups for 270 cards).

## Measured and left as is (documented limitations)

- **`ensure_daily_target` runs on every `GET /api/today/...`** and loads all cards of the language
  in Python inside `BEGIN IMMEDIATE`: ≈75 ms of the ≈156 ms "next card" time at 20,000 cards. It is
  scheduling logic (daily target, sibling bury, Saved/leech pulls); changing when it runs needs a
  product decision and its own characterization tests, so it was not touched. On the owner's real
  data size this is the first candidate if review feels slow. Members start with small databases.
- **`GET /api/browse-words` returns the whole word list** (5.8 MB raw for 6,660 words, ≈640 ms
  server time; the Words screen filters in the browser). On the wire it is gzip-compressed to
  **122 KB** (`GZipMiddleware` in `main.py`), so the phone downloads little; the cost is server
  JSON building and browser parsing. Paging would mean rewriting `static/js/browse.js` filtering;
  not done in this release.
- `GET /api/decks` ≈280 ms on the large data (155 statements); `GET /api/stats` ≈160 ms. Acceptable;
  no N+1 left (the script reports N+1 suspects automatically: none after the fix).
- Measurements are from a simulated environment (TestClient, no TLS, no phone). Real-device timing
  is listed separately in T64.

## Follow-up #1753 (2026-12-20)

- `ensure_daily_target` no longer loads every card of the language: only queue cards
  (due before the end of the Anki day, not suspended), leeches, Saved cards and today's
  added cards (`_fill_rows`). Today's newly introduced cards are counted from today's
  `review_log` rows. Measured on the large data with 95 % of review cards moved into the
  future (more like real use): fill 65 → 24 ms, `GET /api/today/...` 104 → 61 ms.
- All → "Use existing sentences" looks up the newest sentence of every due card in one
  query (`get_latest_sentences_for_words`) instead of one connection + query per card:
  222 → 73 ms warm.
