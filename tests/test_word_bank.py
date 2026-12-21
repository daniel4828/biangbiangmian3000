"""Word bank (Reconstruct the sentence) target-word placement — #699.

`buildWordBankOrder()` lives in static/app.js and has no build step, so the
test extracts that one pure function from the source and runs it in node.
Skipped when node isn't installed (it is on ubuntu-latest, where CI runs).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

APP_JS = Path(__file__).resolve().parent.parent / "static" / "app.js"
FN = "function buildWordBankOrder("
# resolveTargetSurfaces() (issue #903) and its private helpers sit contiguously
# just above buildWordBankOrder — start of the block is the const it opens with,
# end is the closing brace of resolveTargetSurfaces itself (found via brace
# matching on that function's header, same as buildWordBankOrder below).
HELPERS_START = "const _ROMANCE_ARTICLE_PREFIXES = {"
HELPERS_END_FN = "function resolveTargetSurfaces("

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _extract_fn(source: str, header: str) -> str:
    """Return the full text of a top-level function, by brace matching."""
    start = source.index(header)
    depth = 0
    for i in range(source.index("{", start), len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
    raise AssertionError(f"unbalanced braces after {header}")


def _extract_helpers(source: str) -> str:
    """resolveTargetSurfaces() plus the private helpers it calls (issue #903) —
    buildWordBankOrder and renderClozeSentence both depend on it now, so tests
    need the whole contiguous block, not just buildWordBankOrder itself."""
    start = source.index(HELPERS_START)
    end_fn = _extract_fn(source, HELPERS_END_FN)
    end = source.index(end_fn) + len(end_fn)
    return source[start:end]


def build_order(zh, tokens, target, forms=None, lang="zh"):
    from frontend_source import app_js_source
    source = app_js_source()
    fn = _extract_helpers(source) + "\n" + _extract_fn(source, FN)
    script = (
        fn
        + "\nconst [zh, tokens, target, forms, lang] = JSON.parse(process.argv[1]);"
        + "\nprocess.stdout.write(JSON.stringify(buildWordBankOrder(zh, tokens, target, forms, lang)));"
    )
    out = subprocess.run(
        ["node", "-e", script, json.dumps([zh, tokens, target, forms or [], lang])],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def rejoined(order):
    """The order must always reproduce the sentence exactly."""
    return "".join(it.get("char") or it.get("word") for it in order)


def targets(order):
    return [it["word"] for it in order if it["type"] == "target"]


def toks(*texts):
    return [[t, None] for t in texts]


def test_target_across_token_boundary():
    """#699: jieba cuts 活下 into 中活/下来 — offsets must still find it."""
    zh = "TÜV在严格监管中活下来。"
    tokens = toks("T", "Ü", "V", "在", "严格", "监管", "中活", "下来", "。")
    order = build_order(zh, tokens, "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh


def test_target_as_suffix_of_previous_token():
    zh = "他一定能活下。"
    order = build_order(zh, toks("他", "一定", "能活", "下", "。"), "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh


def test_whole_token_match():
    zh = "我告诉自己一定要冷静活下。"
    order = build_order(zh, toks("我", "告诉", "自己", "一定", "要", "冷静", "活下", "。"), "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh


def test_target_embedded_in_larger_token():
    zh = "他怎么可能知道。"
    order = build_order(zh, toks("他", "怎么可能", "知道", "。"), "怎么")
    assert targets(order) == ["怎么"]
    assert rejoined(order) == zh


def test_target_spanning_several_whole_tokens():
    zh = "他怎么可能知道。"
    order = build_order(zh, toks("他", "怎么", "可能", "知道", "。"), "怎么可能")
    assert targets(order) == ["怎么可能"]
    assert rejoined(order) == zh


def test_separable_word_both_parts():
    zh = "水由氢和氧组成。"
    order = build_order(zh, toks("水", "由", "氢", "和", "氧", "组成", "。"), "由...组成")
    assert targets(order) == ["由", "组成"]
    assert rejoined(order) == zh


def test_missing_target_appended_as_blank():
    """Word absent from the sentence: still ask for it, at the end."""
    zh = "今天天气很好。"
    order = build_order(zh, toks("今天", "天气", "很", "好", "。"), "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh + "活下"


def test_missing_separable_part_appended():
    zh = "水由氢和氧构成。"
    order = build_order(zh, toks("水", "由", "氢", "和", "氧", "构成", "。"), "由...组成")
    assert targets(order) == ["由", "组成"]
    assert rejoined(order) == zh + "组成"


def test_no_tokens_falls_back_to_characters():
    zh = "TÜV在严格监管中活下来。"
    order = build_order(zh, [], "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh


def test_malformed_tokens_fall_back_to_characters():
    """AI tokens that don't rejoin into the sentence must not shift offsets."""
    zh = "他一定能活下。"
    order = build_order(zh, toks("他", "一定"), "活下")
    assert targets(order) == ["活下"]
    assert rejoined(order) == zh


def test_french_space_separated_tokens_preserved():
    zh = "Il faut survivre ici."
    order = build_order(zh, toks("Il", " ", "faut", " ", "survivre", " ", "ici."), "survivre")
    assert targets(order) == ["survivre"]
    assert rejoined(order) == zh
    # Whitespace stays its own token so it can never become an empty tile
    assert {"type": "char", "char": " "} in order


# ── resolveTargetSurfaces() — issue #903 (non-zh target matching) ──────────

def test_fr_article_dropped():
    """Dictionary form 'la bourse' appears in the sentence as bare 'bourse'."""
    zh = "Macron offre une bourse en or à Merz."
    order = build_order(zh, [], "la bourse", forms=[], lang="fr")
    assert targets(order) == ["bourse"]
    assert rejoined(order) == zh


def test_fr_stored_conjugated_form_wins():
    """Longest matching stored form ('a réduit') beats the bare headword."""
    zh = "Le gouvernement a réduit les impôts."
    order = build_order(zh, [], "réduire", forms=["a réduit", "réduit"], lang="fr")
    assert targets(order) == ["a réduit"]
    assert rejoined(order) == zh


def test_fr_word_boundary_not_substring():
    """Target 'or' must not match inside 'Macron' — only the standalone word."""
    zh = "Macron offre une bourse en or à Merz."
    order = build_order(zh, [], "or", forms=[], lang="fr")
    assert targets(order) == ["or"]
    assert rejoined(order) == zh


def test_fr_elision_before_target():
    """Issue #1836: apostrophe before the word (l'ancien) is a valid boundary."""
    zh = "Paul visite l'ancien moulin avec Léa."
    order = build_order(zh, [], "ancien", forms=[], lang="fr")
    assert targets(order) == ["ancien"]
    assert rejoined(order) == zh


def test_fr_elision_typographic_apostrophe():
    zh = "Paul visite l’ancien moulin avec Léa."
    order = build_order(zh, [], "ancien", forms=[], lang="fr")
    assert targets(order) == ["ancien"]
    assert rejoined(order) == zh


def test_fr_straight_form_matches_typographic_sentence():
    zh = "Je m’appelle Paul."
    order = build_order(zh, [], "s'appeler", forms=["m'appelle"], lang="fr")
    assert targets(order) == ["m’appelle"]
    assert rejoined(order) == zh


def test_fr_standalone_or_after_article():
    zh = "Un collier en or."
    order = build_order(zh, [], "or", forms=[], lang="fr")
    assert targets(order) == ["or"]
    assert rejoined(order) == zh


def test_es_plural_without_stored_forms():
    zh = "Los niños están cansados."
    order = build_order(zh, [], "cansado", forms=[], lang="es")
    assert targets(order) == ["cansados"]
    assert rejoined(order) == zh


def test_es_contracted_article_del():
    zh = "Hablé del problema."
    order = build_order(zh, [], "el problema", forms=[], lang="es")
    assert targets(order) == ["problema"]
    assert rejoined(order) == zh


def test_fr_capitalized_sentence_start():
    """Match is case-insensitive but returns the sentence's own capitalization."""
    zh = "Le chat dort."
    order = build_order(zh, [], "le chat", forms=[], lang="fr")
    assert targets(order) == ["Le chat"]
    assert rejoined(order) == zh


def test_fr_no_match_appends_blank():
    zh = "Il fait beau aujourd'hui."
    order = build_order(zh, [], "la voiture", forms=[], lang="fr")
    assert targets(order) == ["la voiture"]
    assert rejoined(order) == zh + "la voiture"


@pytest.mark.parametrize("lang,target,forms,text,highlight", [
    ("es", "cualquiera", [], "Cualquiera puede llevar flores a la fiesta.", "Cualquiera"),
    ("es", "aportar", ["aportara"], "Lucía quería que Tomás aportara una canción a la fiesta.", "aportara"),
    ("fr", "réduire", ["a réduit"], "Elle a réduit le prix.", "a réduit"),
    ("es", "el", [], "El papel es blanco.", "El"),
])
def test_review_sentence_highlight(lang, target, forms, text, highlight):
    from frontend_source import app_js_source
    source = app_js_source()
    script = (
        _extract_helpers(source)
        + "\n" + _extract_fn(source, "function _escHtml(")
        + "\n" + _extract_fn(source, "function renderSentence(")
        + "\nconst [lang, card, sentence] = JSON.parse(process.argv[1]);"
        + "\nconst currentCardLang = () => lang;"
        + "\nprocess.stdout.write(renderSentence());"
    )
    out = subprocess.run(
        ["node", "-e", script, json.dumps([
            lang, {"word_zh": target, "word_forms": forms},
            {"sentence_zh": text},
        ])],
        capture_output=True, text=True, check=True,
    )
    assert out.stdout == "<span>" + text.replace(
        highlight, f'<span class="hl">{highlight}</span>', 1,
    ) + "</span>"


@pytest.mark.parametrize(("sentence", "answer"), [
    ("Cada noche, Lucía se acuesta temprano.", "se acuesta"),
    ("Lucía se ha acostado temprano.", "se ha acostado"),
])
def test_spanish_reflexive_target_without_stored_forms(sentence, answer, monkeypatch):
    import database

    monkeypatch.setattr("database.entries.get_entry_forms", lambda word_id: {})
    forms = database.surface_forms(999, "acostarse", "es")
    order = build_order(sentence, [], "acostarse", forms=forms, lang="es")
    assert targets(order) == [answer]
    assert rejoined(order) == sentence
