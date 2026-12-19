"""Prompt side of the per-call material split (issue #1038), used by book mode.

Background: every chunk used to get the **whole** source text, while prompt
rule 6 demands facts spread across the beginning, middle and end — so N calls
each covered the opening again. A call that receives only a slice carries a
`section_label`, and the prompt then says "cover only this part".

The route-level tests that created knowledge-base episodes were removed with
the knowledge base (#1748); what stays is the prompt contract of
ai.generate_podcast_sentences, which book mode still uses.

AI is stubbed on ai._call_api (stubbing a provider client silently rots when
the default model changes).
"""
import json

import pytest
from unittest.mock import patch

import ai

_PARAGRAPHS = [f"第{i}段的正文内容，讲的是一件具体的事情。" for i in range(1, 9)]
_MATERIAL = "\n\n".join(_PARAGRAPHS)


def _prompt_for(source):
    """跑一次 generate_podcast_sentences，返回实际发出去的提示词。"""
    cards = [{"word_id": 1, "word_zh": "苹果", "pinyin": "píng guǒ",
              "definition": "apple"}]
    reply = json.dumps([{"reasoning_zh": "", "sentence_zh": "苹果很好吃。",
                         "target_word": "苹果"}], ensure_ascii=False)
    with patch("ai._call_api", return_value=reply):
        _, prompt = ai.generate_podcast_sentences(cards, source)
    return prompt


def test_prompt_names_the_section_when_material_is_a_slice():
    prompt = _prompt_for({"title": "素材甲", "material": _PARAGRAPHS[0],
                          "url": "u", "section_label": "·第2/4段"})
    assert "只是原素材的其中一段" in prompt
    assert "·第2/4段" in prompt


def test_prompt_unchanged_without_section_label():
    prompt = _prompt_for({"title": "素材甲", "material": _MATERIAL, "url": "u"})
    assert "只是原素材的其中一段" not in prompt
