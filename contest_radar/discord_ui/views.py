from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from datetime import date
from typing import Any, Literal, Protocol, cast

import discord

from contest_radar.core.dates import today_kst
from contest_radar.db import Repo, Response
from contest_radar.discord_ui.cards import build_contest_embed, card_files
from contest_radar.discord_ui.schedule import (
    F_DEADLINE,
    F_END,
    F_LOCATION,
    F_START,
    F_SUBMISSION,
    MODAL_FIELDS,
    ProjectDates,
    parse_modal_dates,
)
from contest_radar.discord_ui.setup_cmd import OPERATOR_ROLE
from contest_radar.models import Contest, effective_deadline

logger = logging.getLogger(__name__)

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


def is_operator(member_role_ids: Iterable[int], operator_role_id: int | str | None) -> bool:
    """`operator_role_id`는 운영자 역할 ID(kv `role:운영자`의 문자열 값도 받는다)."""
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
    c = repo.get(contest_id)
    embed = build_contest_embed(c, repo.responses(contest_id), today_kst())
    kw = {"attachments": files} if (files := card_files(c)) else {}  # 없으면 첨부를 건드리지 않는다
    await message.edit(embed=embed, allowed_mentions=_NO_MENTIONS, **kw)


def _repo(interaction: discord.Interaction) -> Repo:
    return cast("Repo", interaction.client.repo)  # type: ignore[attr-defined]


async def _refresh_card_safely(interaction: discord.Interaction, message: _Editable | None,
                               contest_id: int) -> None:
    """응답을 보낸 뒤 카드를 갱신한다. 실패해도 기록만 하고 예외를 올리지 않는다.
    포럼 스레드는 며칠 지나면 자동 보관되고, 보관된 스레드의 메시지는 고칠 수 없어 먼저 푼다."""
    from contest_radar.discord_ui.projects import _unarchive  # projects가 이 모듈을 쓴다
    if message is None:
        return
    try:
        await _unarchive(getattr(interaction, "channel", None))
        await refresh_card(_repo(interaction), message, contest_id)
    except Exception as e:
        logger.exception("카드 갱신 실패: %s", contest_id)
        try:
            await interaction.client.log(  # type: ignore[attr-defined]
                f"공고 #{contest_id} 카드 갱신 실패: {e!r}")
        except Exception:
            logger.exception("카드 갱신 실패 기록 실패")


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
        await interaction.response.edit_message(
            content=f"참여 희망으로 등록했어요 ({role})", view=None)
        await _refresh_card_safely(interaction, self.card, self.contest_id)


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
    await interaction.response.send_message("거절로 등록했어요", ephemeral=True)
    await _refresh_card_safely(interaction, interaction.message, contest_id)


# --- 확정 ---
CONFIRM_DENIED = "확정은 운영자만 할 수 있어요"
MAX_TEAM = 4


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def modal_defaults(c: Contest) -> dict[str, str | None]:
    """모달 기본값: 공고 날짜, 없으면 분류 결과(YYYY-MM-DD)."""
    cl = c.classification
    return {
        F_DEADLINE: _iso(effective_deadline(c)),
        F_START: _iso(c.event_start or (cl.event_date if cl else None)),
        F_END: _iso(c.event_end),
        F_SUBMISSION: _iso(cl.submission_date if cl else None),
        F_LOCATION: None,
    }


async def _run_confirm(interaction: discord.Interaction, contest_id: int,
                       member_ids: list[int], dates: ProjectDates) -> None:
    """이미 defer된 interaction에서 확정을 실행하고 결과를 본인에게 알린다."""
    from contest_radar.discord_ui.projects import confirm_project  # projects가 이 모듈을 쓴다
    try:
        channel_id = await confirm_project(interaction.client, contest_id,  # type: ignore[arg-type]
                                           member_ids, dates)
    except Exception:  # confirm_project가 #봇-로그에 남긴다
        await interaction.followup.send(
            "확정 중 오류가 났어요. #봇-로그를 확인한 뒤 다시 [확정]을 누르면 이어서 진행해요",
            ephemeral=True)
        return
    await interaction.followup.send(f"확정했어요! 프로젝트 채널: <#{channel_id}>", ephemeral=True)


class _DatesModal(discord.ui.Modal, title="일정 확인"):
    def __init__(self, contest_id: int, member_ids: list[int],
                 defaults: dict[str, str | None]) -> None:
        super().__init__(timeout=600)
        self.contest_id = contest_id
        self.member_ids = member_ids
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for label in MODAL_FIELDS:
            is_location = label == F_LOCATION
            ti: discord.ui.TextInput = discord.ui.TextInput(
                required=False, default=defaults.get(label),
                placeholder="온라인 또는 장소/URL" if is_location else "YYYY-MM-DD 또는 MM-DD",
                max_length=100 if is_location else 10)
            self.inputs[label] = ti
            # discord.py 2.6+: TextInput의 label 대신 Label로 감싼다.
            self.add_item(discord.ui.Label(text=label, component=ti))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        values = {label: ti.value for label, ti in self.inputs.items()}
        try:
            dates = parse_modal_dates(values, today_kst())
        except ValueError as e:
            await interaction.response.send_message(
                f"'{e}' 값을 확인해 주세요 (YYYY-MM-DD 또는 MM-DD). 다시 [확정]을 눌러 입력해 주세요",
                ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await _run_confirm(interaction, self.contest_id, self.member_ids, dates)


class _ConfirmView(discord.ui.View):
    def __init__(self, contest_id: int, default_ids: list[int],
                 defaults: dict[str, str | None]) -> None:
        super().__init__(timeout=600)
        self.contest_id = contest_id
        self.default_ids = default_ids
        self.defaults = defaults
        self.members: discord.ui.UserSelect = discord.ui.UserSelect(
            placeholder="팀원을 골라 주세요(최대 4명)", min_values=1, max_values=MAX_TEAM,
            default_values=[discord.Object(id=i) for i in default_ids])
        self.members.callback = self._on_select  # type: ignore[method-assign]
        self.add_item(self.members)
        nxt: discord.ui.Button = discord.ui.Button(label="다음",
                                                   style=discord.ButtonStyle.primary)
        nxt.callback = self._on_next  # type: ignore[method-assign]
        self.add_item(nxt)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()

    async def _on_next(self, interaction: discord.Interaction) -> None:
        picked = [u.id for u in self.members.values] or self.default_ids
        if not picked:
            await interaction.response.send_message("팀원을 한 명 이상 골라 주세요", ephemeral=True)
            return
        # 모달은 이 버튼 interaction의 첫 응답이어야 한다.
        await interaction.response.send_modal(
            _DatesModal(self.contest_id, picked[:MAX_TEAM], self.defaults))


async def on_confirm(interaction: discord.Interaction, contest_id: int) -> None:
    from contest_radar.discord_ui.projects import is_complete
    repo = _repo(interaction)
    roles = [r.id for r in getattr(interaction.user, "roles", [])]
    if not is_operator(roles, repo.kv_get(f"role:{OPERATOR_ROLE}")):
        await interaction.response.send_message(CONFIRM_DENIED, ephemeral=True)
        return
    project = repo.get_project(contest_id)
    if project is not None and is_complete(repo, contest_id):
        await interaction.response.send_message(
            f"이미 확정된 공고예요. 프로젝트 채널: <#{project.channel_id}>", ephemeral=True)
        return
    if project is not None:  # 중간에 실패한 확정: 저장된 팀원·일정으로 이어서 진행한다
        await interaction.response.defer(ephemeral=True, thinking=True)
        await _run_confirm(interaction, contest_id, project.member_ids,
                           ProjectDates.from_json(project.dates))
        return
    c = repo.get(contest_id)
    joined = [r.user_id for r in repo.responses(contest_id) if r.choice == "join"][:MAX_TEAM]
    await interaction.response.send_message(
        "팀원을 확인하고 [다음]을 눌러 일정을 입력해 주세요", ephemeral=True,
        view=_ConfirmView(contest_id, joined, modal_defaults(c)))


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
