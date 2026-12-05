from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Literal, Protocol, cast

import discord

from contest_radar.core.dates import today_kst
from contest_radar.db import Repo, Response
from contest_radar.discord_ui.cards import build_contest_embed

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


# --- 응답(참여 희망/거절) ---
ROLE_CHOICES = ["프론트엔드", "백엔드", "보안", "기획/디자인", "AI", "아직 모름"]
LOCKED_MSG = "이미 확정된 공고예요"
_LOCKED_STATUSES = ("confirmed", "closed")
_NO_MENTIONS = discord.AllowedMentions.none()


class ResponseLocked(Exception):
    """확정/마감된 공고에는 응답을 바꿀 수 없다."""


def apply_response(repo: Repo, contest_id: int, user_id: int,
                   choice: Literal["join", "decline"], role: str | None) -> list[Response]:
    if repo.get(contest_id).status in _LOCKED_STATUSES:
        raise ResponseLocked(contest_id)
    repo.upsert_response(contest_id, user_id, choice, role if choice == "join" else None)
    return repo.responses(contest_id)


class _Editable(Protocol):
    async def edit(self, **kwargs: Any) -> Any: ...


async def refresh_card(repo: Repo, message: _Editable, contest_id: int) -> None:
    """카드 메시지의 임베드만 다시 그린다(버튼 view는 그대로)."""
    embed = build_contest_embed(repo.get(contest_id), repo.responses(contest_id), today_kst())
    await message.edit(embed=embed, allowed_mentions=_NO_MENTIONS)


def _repo(interaction: discord.Interaction) -> Repo:
    return cast("Repo", interaction.client.repo)  # type: ignore[attr-defined]


class _RoleSelect(discord.ui.Select):
    def __init__(self, contest_id: int, card: discord.Message | None) -> None:
        super().__init__(placeholder="맡고 싶은 역할을 골라 주세요",
                         options=[discord.SelectOption(label=r) for r in ROLE_CHOICES])
        self.contest_id = contest_id
        self.card = card

    async def callback(self, interaction: discord.Interaction) -> None:
        repo, role = _repo(interaction), self.values[0]
        try:
            apply_response(repo, self.contest_id, interaction.user.id, "join", role)
        except ResponseLocked:
            await interaction.response.edit_message(content=LOCKED_MSG, view=None)
            return
        if self.card is not None:
            await refresh_card(repo, self.card, self.contest_id)
        await interaction.response.edit_message(
            content=f"참여 희망으로 등록했어요 ({role})", view=None)


async def on_join(interaction: discord.Interaction, contest_id: int) -> None:
    if _repo(interaction).get(contest_id).status in _LOCKED_STATUSES:
        await interaction.response.send_message(LOCKED_MSG, ephemeral=True)
        return
    view = discord.ui.View(timeout=180)
    view.add_item(_RoleSelect(contest_id, interaction.message))
    await interaction.response.send_message("어떤 역할로 참여하고 싶으세요?", view=view,
                                            ephemeral=True)


async def on_decline(interaction: discord.Interaction, contest_id: int) -> None:
    repo = _repo(interaction)
    try:
        apply_response(repo, contest_id, interaction.user.id, "decline", None)
    except ResponseLocked:
        await interaction.response.send_message(LOCKED_MSG, ephemeral=True)
        return
    if interaction.message is not None:
        await refresh_card(repo, interaction.message, contest_id)
    await interaction.response.send_message("거절로 등록했어요", ephemeral=True)


# --- 확정: Task 12가 본문을 채운다 ---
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
