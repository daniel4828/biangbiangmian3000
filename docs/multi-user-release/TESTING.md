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
