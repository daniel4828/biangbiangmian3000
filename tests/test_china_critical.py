"""gpt-5.1 全应用停用（#731）。

china-kritisch 标记随播客/知识库一起在 #1748 移除；这里只保留 gpt-5.1 停用的断言。
"""
import ai


def test_gpt_51_not_in_briefing_fallback_chain():
    assert "gpt-5.1" not in ai.BRIEFING_MODEL_FALLBACKS
    assert ai.BRIEFING_MODEL_FALLBACKS[0] == "gpt-6-luna"


def test_gpt_51_not_whitelisted_for_stories():
    from routes.story import ALLOWED_MODELS
    assert "gpt-5.1" not in ALLOWED_MODELS


def test_gpt_51_pricing_row_kept():
    """价格表条目必须留着：历史成本记录和旧故事的 gen_params 仍然引用
    gpt-5.1，删掉它们会在成本页显示为未知模型。"""
    from database.stats import _lookup_pricing
    assert _lookup_pricing("gpt-5.1") is not None
