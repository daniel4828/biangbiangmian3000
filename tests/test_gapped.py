"""Gapped structures "tanto ... como" (#1674)."""
import json
import shutil
import subprocess

import pytest

import ai
import gapped

from test_word_bank import _extract_helpers


def test_parts():
    assert gapped.parts("tanto ... como") == ["tanto", "como"]
    assert gapped.parts("tanto...como") == ["tanto", "como"]
    assert gapped.parts("ne … pas") == ["ne", "pas"]
    assert gapped.parts("no solo ... sino también") == ["no solo", "sino también"]
    assert gapped.parts("hablar") == []
    assert gapped.parts("") == []
    assert gapped.parts("... como") == []


def test_is_gapped():
    assert gapped.is_gapped("ni ... ni")
    assert not gapped.is_gapped("tener prisa")


def test_matches_basic():
    assert gapped.matches("Tanto ella como yo vamos.", "tanto ... como", "es")
    assert gapped.matches("No bebo ni café ni té.", "ni ... ni", "es")
    assert gapped.matches("Je ne mange pas.", "ne ... pas", "fr")


def test_matches_inflected_part():
    assert gapped.matches("Tengo tantos libros como tú.", "tanto ... como", "es")


def test_matches_rejects():
    assert not gapped.matches("Como ella tanto.", "tanto ... como", "es")  # wrong order
    assert not gapped.matches("Je nepas.", "ne ... pas", "fr")             # no boundary
    assert not gapped.matches("Tanto como yo.", "tanto ... como", "es")    # no real gap
    assert not gapped.matches("Tanto " + "x" * 100 + " como yo.", "tanto ... como", "es")
    assert not gapped.matches("Hola.", "hablar", "es")                     # not gapped


def test_match_span():
    assert gapped.match_span("Tanto ella como yo vamos.", "tanto ... como", "es") == [(0, 5), (11, 15)]


def test_ai_word_match():
    assert ai._word_match("tanto ... como", "Tanto ella como yo.", "es")
    assert not ai._word_match("tanto ... como", "Ella come.", "es")
    assert ai._word_match("由...组成", "这个队由五个人组成。")


def test_gap_rule_exists():
    assert "tanto" in ai._GAP_RULE
    assert "..." in ai._GAP_RULE


def _resolve(zh, target, forms, lang):
    from frontend_source import app_js_source
    script = (
        _extract_helpers(app_js_source())
        + "\nconst [zh, target, forms, lang] = JSON.parse(process.argv[1]);"
        + "\nprocess.stdout.write(JSON.stringify(resolveTargetSurfaces(zh, target, forms, lang)));"
    )
    out = subprocess.run(["node", "-e", script, json.dumps([zh, target, forms, lang])],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_gapped_es():
    assert _resolve("Tanto ella como yo vamos.", "tanto ... como", [], "es") == [[0, 5], [11, 15]]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_gapped_inflected_forms_do_not_cross():
    forms = ["tanta", "tantos", "como", "cómo"]
    assert _resolve("Tengo tantos libros como tú.", "tanto ... como", forms, "es") == [[6, 12], [20, 24]]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_zh_unchanged():
    assert _resolve("水由氢和氧组成。", "由...组成", [], "zh") == [[1, 2], [5, 7]]
