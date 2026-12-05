from __future__ import annotations

from types import SimpleNamespace

import httpx2
import pytest


class FakeAnthropic:
    """`client.messages.create(...)`만 흉내 내는 가짜 AsyncAnthropic. 실제 호출은 하지 않는다."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._reply = None
        self._error: Exception | None = None
        self.messages = SimpleNamespace(create=self._create)

    def reply_tool(self, tool_input: dict, usage: tuple[int, int] = (0, 0),
                   name: str = "record_classification") -> None:
        block = SimpleNamespace(type="tool_use", name=name, input=tool_input)
        self._reply = SimpleNamespace(
            content=[block], stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]))
        self._error = None

    def reply_blocks(self, blocks: list, usage: tuple[int, int] = (0, 0)) -> None:
        self._reply = SimpleNamespace(
            content=blocks, stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]))
        self._error = None

    def raise_error(self, exc_cls: type, status: int = 429) -> None:
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        response = httpx2.Response(status, request=request)
        self._error = exc_cls("fake error", response=response, body=None)

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._reply


@pytest.fixture
def fake_anthropic() -> FakeAnthropic:
    return FakeAnthropic()
