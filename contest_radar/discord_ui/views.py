from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal, cast

import discord

Action = Literal["join", "decline", "confirm"]
ACTIONS: tuple[Action, ...] = ("join", "decline", "confirm")
CUSTOM_ID_TEMPLATE = r"contest:(?P<id>\d+):(?P<action>join|decline|confirm)"
_CUSTOM_ID_RE = re.compile(CUSTOM_ID_TEMPLATE)

_LABELS: dict[Action, str] = {"join": "참여 희망", "decline": "거절", "confirm": "확정(운영자)"}
_STYLES: dict[Action, discord.ButtonStyle] = {
    "join": discord.ButtonStyle.success,
    "decline": discord.ButtonStyle.secondary,
    "confirm": discord.ButtonStyle.primary,
}


def custom_id(contest_id: int, action: Action) -> str:
    return f"contest:{contest_id}:{action}"


def parse_custom_id(cid: str) -> tuple[int, Action] | None:
    m = _CUSTOM_ID_RE.fullmatch(cid)
    if m is None:
        return None
    return int(m["id"]), cast(Action, m["action"])


def is_operator(member_role_ids: Iterable[int], operator_role_id: str | None) -> bool:
    """`operator_role_id`는 kv의 `role:운영자` 값(문자열)이다."""
    return operator_role_id is not None and int(operator_role_id) in set(member_role_ids)


# --- 버튼 처리: Task 11(join/decline), Task 12(confirm)이 본문을 채운다 ---
async def on_join(interaction: discord.Interaction, contest_id: int) -> None:
    await interaction.response.send_message("준비 중이에요", ephemeral=True)


async def on_decline(interaction: discord.Interaction, contest_id: int) -> None:
    await interaction.response.send_message("준비 중이에요", ephemeral=True)


async def on_confirm(interaction: discord.Interaction, contest_id: int) -> None:
    await interaction.response.send_message("준비 중이에요", ephemeral=True)


class ContestButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID_TEMPLATE):
    """custom_id에 공고 ID를 담은 동적 버튼. `bot.add_dynamic_items(ContestButton)` 한 번이면
    재시작 전에 올린 카드의 버튼도 동작한다."""

    def __init__(self, contest_id: int, action: Action, *, disabled: bool = False) -> None:
        super().__init__(discord.ui.Button(
            label=_LABELS[action], style=_STYLES[action],
            custom_id=custom_id(contest_id, action), disabled=disabled))
        self.contest_id = contest_id
        self.action: Action = action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button,
                             match: re.Match[str], /) -> ContestButton:
        return cls(int(match["id"]), cast(Action, match["action"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        # 호출 시점에 모듈 함수를 찾아, 이후 태스크가 바꾼 처리 함수를 그대로 쓴다.
        handler = {"join": on_join, "decline": on_decline, "confirm": on_confirm}[self.action]
        await handler(interaction, self.contest_id)


def contest_view(contest_id: int, locked: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for action in ACTIONS:
        view.add_item(ContestButton(contest_id, action, disabled=locked))
    return view
