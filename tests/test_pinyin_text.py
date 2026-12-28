"""POST /api/pinyin (#1991): pinyin under Chinese text in the translate window."""
import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from fastapi.testclient import TestClient

import main
import zh_annotate

client = TestClient(main.app)


@pytest.mark.parametrize("text,expected", [
    ("今天天气很好。", "jīntiān tiānqì hěn hǎo."),
    ("我在银行工作，他在行走。", "wǒ zài yínháng gōngzuò, tā zài xíngzǒu."),
    ("他说：“你好！”", "tā shuō: “nǐhǎo!”"),
    ("我用Python写代码", "wǒ yòng Python xiě dàimǎ"),
    ("你好\n\n再见", "nǐhǎo\n\nzàijiàn"),
    ("Hallo Welt, 3.5 kg", "Hallo Welt, 3.5 kg"),
    ("你得去银行，他跑得很快。", "nǐ děi qù yínháng, tā pǎo de hěnkuài."),
    ("慢慢地走，这条路很长。", "mànmàn de zǒu, zhè tiáo lù hěn cháng."),
    ("他长得很高", "tā zhǎng de hěn gāo"),
    ("1.5元😀好", "1.5 yuán 😀 hǎo"),
    ("", ""),
])
def test_pinyin_text(text, expected):
    assert zh_annotate.pinyin_text(text) == expected


def test_endpoint():
    r = client.post("/api/pinyin", json={"text": "你好"})
    assert r.status_code == 200, r.text
    assert r.json() == {"pinyin": "nǐhǎo"}
    assert client.post("/api/pinyin", json={"text": "好" * 20001}).status_code == 422
