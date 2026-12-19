"""整句语言漂移的判定（issue #912）。

背景：素材几乎从来不是牌组的目标语言（德语书、英语播客），模型会跟着素材
语言走，写出一句德语、只把法语目标词塞进去。

这里守：`lang_detect.looks_like_language()` 认得出整句漂移，也不误杀正常句子。
（用它丢弃漂移句子的 `ai.generate_podcast_sentences()` 已随书籍模式移除，#1748。）
"""
import pytest

import lang_detect


GERMAN_WITH_FRENCH_WORD = [
    "Jonathan Haidt vergleicht das Bewusstsein mit la bourse, nicht mit dem Oval Office.",
    "Der Körper kann zur Seite springen, bevor das Bewusstsein die Gefahr versteht, ohne sauver.",
    "Eine Person muss boire, bevor sie bewusst den herannahenden Bus bemerkt.",
]

REAL_FRENCH = [
    "Jonathan Haidt compare la conscience à la bourse, pas au Bureau ovale.",
    "Le PIB a augmenté de 3 % en 2024 selon Sutherland.",
    "On peut sauter de côté avant que la conscience comprenne le danger.",
    "Une personne doit boire avant de remarquer le bus qui arrive.",
]


@pytest.mark.parametrize("sentence", GERMAN_WITH_FRENCH_WORD)
def test_german_sentence_with_french_word_is_rejected(sentence):
    assert lang_detect.looks_like_language(sentence, "fr") is False


@pytest.mark.parametrize("sentence", REAL_FRENCH)
def test_real_french_is_accepted(sentence):
    assert lang_detect.looks_like_language(sentence, "fr") is True


def test_real_spanish_is_accepted():
    assert lang_detect.looks_like_language(
        "El PIB creció un 3 % en 2024 según Sutherland.", "es") is True


def test_chinese_sentence_rejected_for_french_deck():
    # 中文路径本身不走这道关卡，但判定本身要认得出来（罗曼语句里出现汉字）。
    assert lang_detect.looks_like_language("他把意识比作股市。", "fr") is False


def test_chinese_check_is_script_based():
    assert lang_detect.looks_like_language("他把意识比作股市。", "zh") is True
    assert lang_detect.looks_like_language("Das ist die Börse.", "zh") is False


def test_no_evidence_is_accepted():
    # 短句/专有名词堆：没有功能词证据就不许否决（误杀比误留贵）。
    assert lang_detect.looks_like_language("Sutherland, Haidt, 2024.", "fr") is True
    assert lang_detect.looks_like_language("", "fr") is True
