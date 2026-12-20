"""#1759: the story call streams and reports how many sentences are written."""
import pytest

import ai


def _deltas(text, size=7):
    for i in range(0, len(text), size):
        yield text[i:i + size]


def test_live_count_reaches_total_and_returns_same_text(monkeypatch):
    text = "1. 我们去学校。\n2. 他很认真。\n3. 今天天气很好。\n"
    monkeypatch.setattr(ai, "_stream_story_deltas", lambda *a, **k: _deltas(text))
    seen = []
    monkeypatch.setattr(ai, "_set_progress", lambda key, **kw: seen.append(kw))
    raw = ai._story_call_live("m", [{"role": "user", "content": "x"}], 100, "k", expected=3)
    assert raw == text.strip()
    counts = [s["sentences_done"] for s in seen if s.get("phase") == "writing"]
    assert counts == sorted(counts) and counts[-1] == 3
    assert seen[-1]["sentences_total"] == 3 and seen[-1]["percent"] == 85
    assert seen[-1]["msg"] == "Writing sentences… 3/3"


def test_stream_failure_before_first_token_falls_back_to_plain_call(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no streaming here")
        yield  # pragma: no cover

    monkeypatch.setattr(ai, "_stream_story_deltas", boom)
    monkeypatch.setattr(ai, "_call_api", lambda *a, **k: "1. 好。")
    assert ai._story_call_live("m", [], 10, None, expected=1) == "1. 好。"


def test_stream_failure_after_text_is_raised(monkeypatch):
    def half(*a, **k):
        yield "1. 一半"
        raise RuntimeError("connection lost")

    monkeypatch.setattr(ai, "_stream_story_deltas", half)
    monkeypatch.setattr(ai, "_call_api", lambda *a, **k: pytest.fail("must not call again"))
    with pytest.raises(RuntimeError):
        ai._story_call_live("m", [], 10, None, expected=1)


def test_cancel_stops_the_stream(monkeypatch):
    monkeypatch.setattr(ai, "_stream_story_deltas", lambda *a, **k: _deltas("1. 一。\n2. 二。\n", 2))
    ai.request_cancel("cancel-key")
    try:
        with pytest.raises(ai.StoryCancelled):
            ai._story_call_live("m", [], 10, "cancel-key", expected=2)
    finally:
        ai.clear_cancel("cancel-key")
