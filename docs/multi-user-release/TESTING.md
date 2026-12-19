# Testing

Python: `<repo>/.venv/bin/python -m pytest tests/ -q -p no:cacheprovider`. Node: `node --test tests/*.test.cjs`.
Only synthetic data. `tests/conftest.py` redirects `DB_PATH`. Never use port 8000.

## Baseline, revision 28421dac, 2026-12-18 (Python 3.12.15, inside the agent sandbox)
| Suite | Result | Notes |
|---|---|---|
| pytest | 2442 passed, 6 failed, 4 skipped, 216 s | The 6 are `test_backup_retention.py::test_install_cron_*`: the sandbox refuses `mktemp`; outside the sandbox the file passes (19/19). The 4 skips need a live AI key |
| Node | 85 passed, 18 failed; after T02: 103 passed | Already failing on `main`: test harnesses lack `_targetParts`, `_hasFrequencyRanks`, `_wordGrammarHtml`, `document.querySelector`; one assertion about a `disabled` input |

CI runs neither suite: only syntax, import and a startup check.
Network attempts (all Google Translate, 19 tests): 8 in `test_podcast_sentences`, 6 in `test_briefing`, 2 in `test_knowledge_material_split`, 1 each in `test_knowledge_multi_source`, `test_known_words`, `test_knowledge_rendition`. Find them with a plugin that blocks `socket.getaddrinfo`, with the proxy variables unset: the sandbox proxy is on 127.0.0.1 and otherwise hides them.

## Coverage gaps
Concurrency, failure in the middle of a review, retries, Undo after restart, ownership, restore.

## After T06/T07 step B (2026-12-19, Python 3.13, cloud container)
| Suite | Result |
|---|---|
| pytest `-n 8` | 1782 passed, 6 skipped, 6 xfailed, ~90 s (twice) |
| Node | 80 passed |
| Headless smoke (Playwright, synthetic Alice DB, port 8011) | 0 console errors, 0 failed requests, 390/1280 px no horizontal scroll |
Known intermittent: `test_api.py::TestGetStory::test_reuses_existing_story_without_calling_ai_again` failed once in a parallel run ("no such table: decks" from a background top-up thread outliving its test DB). Passed in isolation and in two further full runs. Root cause class: raw background threads; addressed by T11.
Remaining network attempts in tests: translate.google.com, www.google.com, api.openai.com (blocked by the sandbox, tests still pass). To be made hermetic in T02 part 2.

## 2026-12-19 (later)
| Suite | Result |
|---|---|
| pytest `-n 8` | 1892 passed, 4 skipped, 0 failed (~100 s); network blocked in `conftest.py` |
| Node | 93 passed |
| Browser (Chromium, iPhone 13 profile, MULTI_USER=1, synthetic data) | invitation accept, Scenario J logout/switch, account page: 0 console errors |
The `TestGetStory` flake is fixed (autouse fixture in `tests/test_api.py` disables the background top-up there).
