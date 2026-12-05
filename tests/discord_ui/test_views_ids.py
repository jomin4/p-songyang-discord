from __future__ import annotations

import re

import discord

from contest_radar.discord_ui import views
from contest_radar.discord_ui.views import (
    ContestButton,
    contest_view,
    custom_id,
    is_operator,
    parse_custom_id,
)


def test_parse_custom_id():
    assert parse_custom_id("contest:42:join") == (42, "join")
    assert parse_custom_id("contest:7:decline") == (7, "decline")
    assert parse_custom_id("contest:7:confirm") == (7, "confirm")
    assert parse_custom_id("contest:x:join") is None and parse_custom_id("other") is None
    assert parse_custom_id("contest:42:join:extra") is None
    assert parse_custom_id("contest:42:delete") is None


def test_custom_id_roundtrip():
    assert custom_id(42, "confirm") == "contest:42:confirm"
    assert parse_custom_id(custom_id(42, "confirm")) == (42, "confirm")


def test_template_matches_custom_id():
    # 재시작 후 discord.py는 이 템플릿으로 예전 카드의 custom_id를 찾아 버튼을 되살린다.
    template = ContestButton.__discord_ui_compiled_template__
    m = template.fullmatch("contest:99:decline")
    assert m and m["id"] == "99" and m["action"] == "decline"
    assert template.fullmatch("contest:abc:join") is None


async def test_from_custom_id_rebuilds_button():
    template: re.Pattern = ContestButton.__discord_ui_compiled_template__
    match = template.fullmatch("contest:5:join")
    btn = await ContestButton.from_custom_id(None, None, match)  # type: ignore[arg-type]
    assert btn.contest_id == 5 and btn.action == "join"
    assert btn.item.custom_id == "contest:5:join"


async def test_contest_view_buttons():
    view = contest_view(3)
    assert view.timeout is None
    ids = [c.custom_id for c in view.children]
    assert ids == ["contest:3:join", "contest:3:decline", "contest:3:confirm"]
    assert not any(c.item.disabled for c in view.children)
    labels = [c.item.label for c in view.children]
    assert labels == ["참여 희망", "거절", "확정(운영자)"]


async def test_locked_view_disables_buttons():
    view = contest_view(3, locked=True)
    assert all(c.item.disabled for c in view.children)


class _Resp:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bool]] = []

    async def send_message(self, content: str, *, ephemeral: bool = False) -> None:
        self.sent.append((content, ephemeral))


class _Interaction:
    def __init__(self) -> None:
        self.response = _Resp()


async def test_callback_routes_to_module_handler(monkeypatch):
    calls = []

    async def fake_confirm(interaction, contest_id):
        calls.append(contest_id)

    monkeypatch.setattr(views, "on_confirm", fake_confirm)
    await ContestButton(8, "confirm").callback(_Interaction())  # type: ignore[arg-type]
    assert calls == [8]


async def test_default_handlers_reply_ephemeral():
    for action in ("join", "decline", "confirm"):
        it = _Interaction()
        await ContestButton(1, action).callback(it)  # type: ignore[arg-type]
        assert it.response.sent == [("준비 중이에요", True)]


def test_is_operator():
    assert is_operator([1, 2, 3], "2")
    assert not is_operator([1, 3], "2")
    assert not is_operator([1, 2], None)


def test_button_is_dynamic_item():
    assert issubclass(ContestButton, discord.ui.DynamicItem)
