from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import anthropic
import pytest

from contest_radar.models import Tag
from contest_radar.pipeline.classify import ClassificationError, ClaudeClassifier

GOOD = {"is_it": True, "tags": ["security"], "summary": ["a", "b"], "fit_score": 90, "reason": "CTF"}


async def test_parses_tool_output(repo, raw, fake_anthropic):
    fake_anthropic.reply_tool(GOOD, usage=(1200, 150))
    c = await ClaudeClassifier(fake_anthropic, repo).classify(raw)
    assert c.tags == [Tag.SECURITY] and c.fit_score == 90
    assert repo.llm_usage_since(datetime(2000, 1, 1)) == (1200, 150)


async def test_invalid_output_raises(repo, raw, fake_anthropic):
    fake_anthropic.reply_tool({"is_it": "maybe"}, usage=(10, 1))
    with pytest.raises(ClassificationError):
        await ClaudeClassifier(fake_anthropic, repo).classify(raw)
    assert repo.llm_usage_since(datetime(2000, 1, 1)) == (10, 1)  # 실패해도 토큰은 기록


async def test_api_error_raises(repo, raw, fake_anthropic):
    fake_anthropic.raise_error(anthropic.RateLimitError)
    with pytest.raises(ClassificationError):
        await ClaudeClassifier(fake_anthropic, repo).classify(raw)


async def test_missing_tool_use_block_raises(repo, raw, fake_anthropic):
    fake_anthropic.reply_blocks([SimpleNamespace(type="text", text="hi")], usage=(5, 2))
    with pytest.raises(ClassificationError):
        await ClaudeClassifier(fake_anthropic, repo).classify(raw)


async def test_request_shape(repo, raw, fake_anthropic):
    fake_anthropic.reply_tool(GOOD, usage=(1, 1))
    long_raw = SimpleNamespace(**{**vars(raw), "description": "x" * 10000})
    clf = ClaudeClassifier(fake_anthropic, repo, today=lambda: date(2026, 12, 5))
    await clf.classify(long_raw)
    call = fake_anthropic.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["tool_choice"] == {"type": "tool", "name": "record_classification"}
    tool = call["tools"][0]
    assert tool["name"] == "record_classification"
    assert "$ref" not in str(tool["input_schema"])
    assert "2026-12-05" in call["system"]
    for needle in ("is_it", "fit_score", "해커톤"):
        assert needle in call["system"]
    user = call["messages"][0]["content"]
    assert raw.title in user and "대상 500만원" in user and "2026-12-17" in user
    assert user.count("x") <= 4000
