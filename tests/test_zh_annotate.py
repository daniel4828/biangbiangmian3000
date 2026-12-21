"""
Tests for zh_annotate.py — AI-free vocabulary extraction (#638, #650).

The inline-annotation helpers (annotate_zh_summary, strip_chinese_annotations,
strip_inline_glosses) went away with the podcast/knowledge summaries (#1748);
what is left is extract_new_words / extract_all_words.

No network and no real database: the HSK table, the collection lookup and
Google Translate are all stubbed, so these tests assert the *rules* (what counts
as a new word, what happens when a piece fails) rather than the contents of the
shipped word list. jieba does the real segmentation — it is a pure local
dependency and its behavior is what the module actually relies on.
"""

import pytest

import translator
import zh_annotate

# The autouse fixture below stubs _gloss_de_many for every test in this file;
# the batching tests at the bottom need the real one back.
_REAL_GLOSS_DE_MANY = zh_annotate._gloss_de_many


@pytest.fixture
def collection():
    """The stubbed contents of Daniel's collection — tests add to it."""
    return set()


@pytest.fixture(autouse=True)
def stub_io(monkeypatch, collection):
    """Stub the two things that reach outside the process: the collection
    lookup (SQLite) and Google Translate. The HSK table is NOT stubbed — it
    ships in this repo (static/hsk_levels.json) and is exactly what the rules
    are supposed to be judged against."""
    monkeypatch.setattr(zh_annotate, "_translation_cache", {})
    monkeypatch.setattr(zh_annotate, "_known_words",
                        lambda words: collection & set(words))
    # #1140: the single choke point for word glosses is the BATCH helper —
    # one request for every word of the text, not one request per word.
    monkeypatch.setattr(zh_annotate, "_gloss_de_many",
                        lambda words: {w: f"DE:{w}" for w in words})


# --- extract_new_words (#650) -----------------------------------------------

def test_extract_new_words_picks_up_new_word():
    out = zh_annotate.extract_new_words("这集讨论对就业的影响。")
    words = [w["word"] for w in out]
    assert "就业" in words
    entry = next(w for w in out if w["word"] == "就业")
    assert entry["pinyin"] == "jiùyè"
    assert entry["definition_de"] == "DE:就业"
    assert entry["hsk"] == 6


def test_extract_new_words_excludes_words_in_collection(collection):
    collection.add("就业")
    out = zh_annotate.extract_new_words("这集讨论对就业的影响。")
    assert "就业" not in [w["word"] for w in out]


def test_extract_new_words_excludes_hsk4_and_below():
    out = zh_annotate.extract_new_words("这对公司的影响很大。")
    assert out == []


def test_extract_new_words_excludes_transparent_compounds():
    """"十年" is built entirely from basic (HSK<=4) characters — it is missing
    from the word list but every character appears in an HSK 1-4 word, so it
    must stay clean (#638, the main noise filter)."""
    out = zh_annotate.extract_new_words("过去十年的变化。")
    assert out == []


def test_unlisted_word_with_advanced_characters_is_extracted():
    """"硅谷" is in neither the word list nor the collection, and 硅 appears in
    no basic word."""
    out = zh_annotate.extract_new_words("他在硅谷工作。")
    assert "硅谷" in [w["word"] for w in out]


def test_extract_new_words_empty_input_returns_empty_list():
    assert zh_annotate.extract_new_words("") == []
    assert zh_annotate.extract_new_words(None) == []


def test_extract_new_words_deduplicates_in_first_appearance_order():
    out = zh_annotate.extract_new_words("硅谷很大。硅谷也很贵。他去了就业市场。")
    words = [w["word"] for w in out]
    assert words.count("硅谷") == 1
    assert words.index("硅谷") < words.index("就业")


def test_extract_new_words_reads_chinese_embedded_in_html():
    """extract_new_words must not need pre-stripped HTML — German text ships raw
    HTML with embedded Chinese runs (#650)."""
    out = zh_annotate.extract_new_words("<p>Beschäftigung (就业) ist wichtig.</p>")
    assert "就业" in [w["word"] for w in out]


def test_extract_new_words_segmentation_failure_returns_empty_list(monkeypatch):
    monkeypatch.setattr(zh_annotate, "_segment", lambda text: [])
    assert zh_annotate.extract_new_words("对就业的影响。") == []


def test_person_and_place_names_are_extracted(monkeypatch):
    """Names are not dropped by their jieba POS tag (nr/ns, #961). Stub the
    segmentation to pin the rule down independently of the dictionary."""
    monkeypatch.setattr(zh_annotate, "_segment",
                        lambda text: [("浙江", "ns"), ("的", "uj"), ("瓶颈", "n")])
    words = [w["word"] for w in zh_annotate.extract_new_words("浙江的瓶颈")]
    assert "浙江" in words and "瓶颈" in words


# --- segmentation only (#1838) -----------------------------------------------

def test_segment_words_returns_bare_words_without_translating(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("segment_words must not call the translator")
    monkeypatch.setattr(zh_annotate, "_gloss_de_many", boom)

    result = zh_annotate.segment_words("我们今天去学校。")
    assert result
    assert all(set(d) == {"word"} for d in result)
    words = [d["word"] for d in result]
    assert "学校" in words
    assert "。" not in words
    assert zh_annotate.segment_words("  ") == []


# --- one batched request, no negative caching (#1140) ------------------------
# Regression: a FULL text sent to /api/new-words fired one Google request per
# new word. Hundreds of sequential requests get throttled, every gloss comes
# back empty — and the "" was cached for the life of the process, so the words
# stayed untranslated until the next deploy.

def test_glosses_are_fetched_in_one_batched_request(monkeypatch):
    calls = []

    def fake_batch(texts, **kwargs):
        calls.append(list(texts))
        return [f"DE:{t}" for t in texts]

    monkeypatch.setattr(zh_annotate, "_gloss_de_many", _REAL_GLOSS_DE_MANY)
    monkeypatch.setattr(zh_annotate, "_translation_cache", {})
    monkeypatch.setattr(translator, "translate_batch", fake_batch)

    out = zh_annotate.extract_new_words("这集讨论对就业的影响，也说到硅谷和量子计算。")

    assert len(out) > 1, "本测试需要不止一个生词才有意义"
    assert len(calls) == 1, f"每个生词一次请求正是 #1140 的病根，实际发了 {len(calls)} 次"
    assert all(w["definition_de"] == f"DE:{w['word']}" for w in out)


def test_failed_gloss_lookup_is_not_cached(monkeypatch):
    """一次被限流不能把这个词永久标成"没有释义"——进程要到下次部署才重启。"""
    monkeypatch.setattr(zh_annotate, "_gloss_de_many", _REAL_GLOSS_DE_MANY)
    monkeypatch.setattr(zh_annotate, "_translation_cache", {})
    # translate_batch 的失败契约是原样返回输入
    monkeypatch.setattr(translator, "translate_batch", lambda texts, **kw: list(texts))

    first = zh_annotate.extract_new_words("这集讨论对就业的影响。")
    assert [w["definition_de"] for w in first] == [""] * len(first)

    monkeypatch.setattr(translator, "translate_batch",
                        lambda texts, **kw: [f"DE:{t}" for t in texts])
    second = zh_annotate.extract_new_words("这集讨论对就业的影响。")
    assert [w["definition_de"] for w in second] == [f"DE:{w['word']}" for w in second]


def test_successful_gloss_is_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(zh_annotate, "_gloss_de_many", _REAL_GLOSS_DE_MANY)
    monkeypatch.setattr(zh_annotate, "_translation_cache", {})

    def fake_batch(texts, **kwargs):
        calls.append(list(texts))
        return [f"DE:{t}" for t in texts]

    monkeypatch.setattr(translator, "translate_batch", fake_batch)
    zh_annotate.extract_new_words("这集讨论对就业的影响。")
    zh_annotate.extract_new_words("这集讨论对就业的影响。")
    assert len(calls) == 1, "成功的答案要记住，不能每次重问"


def test_all_words_carries_hsk_for_hint_thresholds(monkeypatch):
    monkeypatch.setattr(zh_annotate, '_segment', lambda _: [('你好', 'n'), ('就业', 'n'), ('表外词', 'n')])
    monkeypatch.setattr(zh_annotate, '_hsk_levels', lambda: {'你好': 1, '就业': 5})
    words = zh_annotate.extract_all_words('你好就业表外词')
    assert [(w['word'], w['hsk']) for w in words] == [('你好', 1), ('就业', 5), ('表外词', None)]


@pytest.mark.parametrize('word, level', [
    ('他们', 1), ('她们', 1), ('它们', 2), ('你们', 1),
    ('交给', 4), ('看到', 2), ('看过', 4),
])
def test_all_words_estimates_only_hint_level_for_grammar_combinations(word, level):
    words = zh_annotate.extract_all_words(word)
    entry = next(w for w in words if w['word'] == word)
    assert entry['hsk'] is None  # Do not invent an official vocabulary level.
    assert entry['hint_hsk'] == level


def test_split_verb_complement_still_has_basic_hint_levels():
    words = zh_annotate.extract_all_words('看完')
    assert ''.join(w['word'] for w in words) == '看完'
    assert max(w['hint_hsk'] for w in words) == 2


@pytest.mark.parametrize('word', ['就业', '马虎', '量子纠缠', '鸡给'])
def test_hint_level_keeps_official_difficulty_and_unknown_words(word):
    hsk = zh_annotate._hsk_levels()
    assert zh_annotate._hint_hsk_level(word, hsk) == hsk.get(word)
