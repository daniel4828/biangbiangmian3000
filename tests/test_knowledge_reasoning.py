"""The "knowledge" prompt templates' reasoning_zh contract (issue #931).

The templates survive the removal of the knowledge base (#1748) because book
mode renders its chapter material through them. reasoning_zh must ask for BOTH
the fact and the why. The fact is not decoration: the prompt uses it as a
self-check ("no two sentences may carry the same one"), so a future edit that
drops it to "just explain why" would quietly bring duplicate sentences back.

(The frontend half of the original test inspected knowledge-base code in
static/app.js and was removed with it.)
"""
import ai


def test_zh_knowledge_prompt_asks_for_fact_and_why():
    """The Chinese knowledge template keeps its reasoning in Chinese (Daniel
    reads these cards in Chinese), so the two labels are Chinese too."""
    tpl = ai.DEFAULT_PROMPT_TEMPLATES["knowledge"]
    assert "事实：" in tpl
    assert "为什么：" in tpl
    # The self-check that depends on the fact half must survive.
    assert "任何两句的「事实：」都不许相同" in tpl


def test_non_zh_knowledge_prompt_asks_for_fact_and_why():
    """The non-Chinese template's reasoning_zh has always been German (it is
    the one field not in the target language), so the labels are German."""
    tpl = ai._KNOWLEDGE_PROMPT_NON_ZH
    assert '"Fakt: "' in tpl
    assert '"Warum: "' in tpl
    assert "no\ntwo sentences may carry the same one" in tpl or \
           "no two sentences may carry the same one" in tpl.replace("\n", " ")


def test_both_knowledge_prompts_show_two_parts_in_the_json_example():
    """The JSON example is what the model actually copies — a rule in prose
    with a one-part example underneath gets the one-part answer."""
    assert "事实：… 为什么：…" in ai.DEFAULT_PROMPT_TEMPLATES["knowledge"]
    assert "Fakt: … Warum: …" in ai._KNOWLEDGE_PROMPT_NON_ZH
