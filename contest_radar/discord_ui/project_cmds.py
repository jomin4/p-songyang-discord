"""프로젝트 채널 안의 `/팀 추가`, `/팀 제외`, `/프로젝트 종료`.

디스코드와는 `ProjectEditHost` 어댑터로만 이야기해서, 순서와 부작용을 가짜 객체로 테스트한다.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Protocol

import discord
from discord import app_commands

from contest_radar.core.dates import KST, today_kst
from contest_radar.core.text import truncate
from contest_radar.db import Project
from contest_radar.discord_ui.cards import EMBED_TOTAL, build_contest_embed, card_files
from contest_radar.discord_ui.projects import (
    ProjectHost,
    event_description,
    kickoff_message,
    refresh_schedule_board,
)
from contest_radar.discord_ui.schedule import ProjectDates
from contest_radar.discord_ui.setup_cmd import OPERATOR_ROLE
from contest_radar.discord_ui.views import MAX_TEAM, contest_view, is_operator
from contest_radar.models import Contest

__all__ = ["CAT_ARCHIVE", "MAX_TEAM", "ProjectEditHost", "can_post_manually", "change_members",
           "change_team", "close_project", "make_contest_group", "make_project_group",
           "make_team_group"]

logger = logging.getLogger(__name__)

CAT_ARCHIVE = "④ 지난 프로젝트"
_KICKOFF_KEY = "_kickoff_msg"
RESULT_FIELD = "결과"
NOT_OPERATOR = "운영자만 쓸 수 있어요"
NOT_PROJECT = "프로젝트 채널 안에서만 쓸 수 있어요"
ALREADY_CLOSED = "이미 종료된 프로젝트예요"


class ProjectEditHost(ProjectHost, Protocol):
    async def set_member_access(self, channel_id: int, user_id: int, allow: bool) -> None: ...
    async def edit_event_description(self, event_id: int, description: str) -> None: ...
    async def move_channel(self, channel_id: int, category_id: int) -> None: ...


def _now() -> datetime:
    return datetime.now(KST)


def change_members(current: list[int], add: int | None, remove: int | None) -> list[int]:
    """중복 없이 멤버를 더하거나 뺀다. 최대 4명."""
    out = list(dict.fromkeys(current))
    if remove is not None:
        out = [m for m in out if m != remove]
    if add is not None and add not in out:
        out.append(add)
    if len(out) > MAX_TEAM:
        raise ValueError("팀은 최대 4명")
    return out


_locks: dict[int, asyncio.Lock] = {}


def _editable(host: ProjectEditHost, contest_id: int) -> Project:
    p = host.repo.get_project(contest_id)
    if p is None:
        raise ValueError("프로젝트가 없어요")
    if p.archived_at:
        raise ValueError(ALREADY_CLOSED)
    return p


async def change_team(host: ProjectEditHost, contest_id: int, *, add: int | None = None,
                      remove: int | None = None) -> list[int]:
    """멤버 목록과 채널 권한, 킥오프 메시지, 이벤트 설명, `#일정` 보드를 함께 고친다.
    중간에 실패해도 같은 명령을 다시 실행하면 이어서 맞춰진다(모두 멱등)."""
    async with _locks.setdefault(contest_id, asyncio.Lock()):
        repo = host.repo
        p = _editable(host, contest_id)
        members = change_members(p.member_ids, add, remove)
        if not members:
            raise ValueError("팀에는 최소 1명이 있어야 해요")
        repo.update_project(contest_id, member_ids=members)
        if remove is not None:
            await host.set_member_access(p.channel_id, remove, False)
        if add is not None:
            await host.set_member_access(p.channel_id, add, True)

        c = repo.get(contest_id)
        kickoff = p.dates.get(_KICKOFF_KEY)
        if kickoff:
            roles = {r.user_id: r.role for r in repo.responses(contest_id) if r.choice == "join"}
            await host.edit_message(p.channel_id, int(kickoff), kickoff_message(
                c, ProjectDates.from_json(p.dates), members, roles))
        desc = event_description(c, members, p.channel_id)
        for eid in p.event_ids:
            try:
                await host.edit_event_description(eid, desc)
            except Exception as e:  # 이벤트 하나가 막혀도 나머지는 고친다
                logger.exception("이벤트 설명 수정 실패: %s", eid)
                await host.log(f"공고 #{contest_id} 이벤트({eid}) 설명 수정 실패: {e!r}")
        await refresh_schedule_board(host)
        return members


def _with_result(embed: discord.Embed, result: str) -> discord.Embed:
    value = truncate(result, 300)
    embed.add_field(name=RESULT_FIELD, value=value, inline=False)
    excess = len(embed) - EMBED_TOTAL
    if excess > 0 and embed.description:  # 6000자를 넘으면 설명을 줄인다
        embed.description = truncate(embed.description, max(1, len(embed.description) - excess))
    return embed


async def close_project(host: ProjectEditHost, contest_id: int, result: str,
                        retrospective: str | None) -> None:
    """결과를 기록하고 채널을 보관 카테고리로 옮기며 공고를 closed로 바꾼다.
    `archived_at`은 마지막에 기록하므로, 중간에 실패하면 같은 입력으로 다시 실행할 수 있다."""
    async with _locks.setdefault(contest_id, asyncio.Lock()):
        repo = host.repo
        p = _editable(host, contest_id)
        retro = (retrospective or "").strip() or None
        repo.update_project(contest_id, result=result, retrospective=retro)

        raw_cat = repo.kv_get(f"cat:{CAT_ARCHIVE}")
        if raw_cat:
            await host.move_channel(p.channel_id, int(raw_cat))
        else:
            await host.log(f"'{CAT_ARCHIVE}' 카테고리 ID가 없어 채널을 옮기지 못했어요. "
                           "/설치를 다시 실행해 주세요")
        repo.set_status(contest_id, "closed")

        c = repo.get(contest_id)
        if c.forum_thread_id and c.card_message_id:
            embed = _with_result(build_contest_embed(
                c, repo.responses(contest_id), _now().date(),
                project_channel_id=p.channel_id), result)
            await host.edit_card(c.forum_thread_id, c.card_message_id, embed=embed,
                                 view=contest_view(contest_id, locked=True),
                                 attachments=card_files(c) or None)
        await refresh_schedule_board(host)
        repo.update_project(contest_id, archived_at=_now().isoformat(timespec="seconds"))


# --- 디스코드 명령 (수동 확인 대상) ---
def _check(bot: Any, interaction: discord.Interaction) -> tuple[Project | None, str | None]:
    """(프로젝트, 거절 사유). 운영자가 아니거나 프로젝트 채널이 아니면 사유를 돌려준다."""
    roles = [r.id for r in getattr(interaction.user, "roles", [])]
    if not is_operator(roles, bot.repo.kv_get(f"role:{OPERATOR_ROLE}")):
        return None, NOT_OPERATOR
    p = (bot.repo.get_project_by_channel(interaction.channel_id)
         if interaction.channel_id else None)
    if p is None:
        return None, NOT_PROJECT
    if p.archived_at:
        return None, ALREADY_CLOSED
    return p, None


async def _team_command(bot: Any, interaction: discord.Interaction, user: discord.Member,
                        *, add: bool) -> None:
    p, err = _check(bot, interaction)
    if err or p is None:
        await interaction.response.send_message(err, ephemeral=True)
        return
    if user.bot:
        await interaction.response.send_message("봇은 팀원이 될 수 없어요", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        members = await change_team(bot, p.contest_id, add=user.id if add else None,
                                    remove=None if add else user.id)
    except ValueError as e:
        await interaction.followup.send(str(e), ephemeral=True)
        return
    except Exception as e:  # 다시 실행하면 이어서 맞춰진다
        logger.exception("팀 변경 실패: %s", p.contest_id)
        await bot.log(f"공고 #{p.contest_id} 팀 변경 중 실패: {e!r}")
        await interaction.followup.send(
            "처리 중 오류가 났어요. #봇-로그를 확인하고 같은 명령을 다시 실행해 주세요",
            ephemeral=True)
        return
    verb = "추가" if add else "제외"
    await interaction.followup.send(f"{user.mention}님을 {verb}했어요 (현재 {len(members)}명)",
                                    ephemeral=True,
                                    allowed_mentions=discord.AllowedMentions.none())


def make_team_group(bot: Any) -> app_commands.Group:
    group = app_commands.Group(name="팀", description="프로젝트 팀원 관리", guild_only=True)

    @group.command(name="추가", description="팀원을 추가합니다(운영자 전용, 프로젝트 채널)")
    @app_commands.describe(user="추가할 멤버")
    async def add_member(interaction: discord.Interaction, user: discord.Member) -> None:
        await _team_command(bot, interaction, user, add=True)

    @group.command(name="제외", description="팀원을 제외합니다(운영자 전용, 프로젝트 채널)")
    @app_commands.describe(user="제외할 멤버")
    async def remove_member(interaction: discord.Interaction, user: discord.Member) -> None:
        await _team_command(bot, interaction, user, add=False)

    return group


class _CloseModal(discord.ui.Modal, title="프로젝트 종료"):
    def __init__(self, bot: Any, contest_id: int) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.contest_id = contest_id
        self.result: discord.ui.TextInput = discord.ui.TextInput(
            required=True, max_length=100, placeholder="수상 / 참가 / 미제출")
        self.retro: discord.ui.TextInput = discord.ui.TextInput(
            required=False, max_length=200, style=discord.TextStyle.paragraph)
        # discord.py 2.6+: TextInput의 label 대신 Label로 감싼다.
        self.add_item(discord.ui.Label(text="결과", component=self.result))
        self.add_item(discord.ui.Label(text="한 줄 회고", component=self.retro))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        p = self.bot.repo.get_project(self.contest_id)
        if p is None or p.archived_at:
            await interaction.followup.send(ALREADY_CLOSED, ephemeral=True)
            return
        try:
            await close_project(self.bot, self.contest_id, self.result.value.strip(),
                                self.retro.value)
        except ValueError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        except Exception as e:  # 같은 입력으로 다시 종료하면 이어서 진행한다
            logger.exception("프로젝트 종료 실패: %s", self.contest_id)
            await self.bot.log(f"공고 #{self.contest_id} 종료 중 실패: {e!r}")
            await interaction.followup.send(
                "종료 중 오류가 났어요. #봇-로그를 확인한 뒤 다시 [/프로젝트 종료]를 실행해 주세요",
                ephemeral=True)
            return
        await interaction.followup.send("프로젝트를 종료했어요. 수고했어요!", ephemeral=True)


ALREADY_POSTED = "이미 게시된 공고예요"
_NOT_POSTABLE = {
    "posted": ALREADY_POSTED, "confirmed": ALREADY_POSTED,
    "closed": ALREADY_POSTED, "excluded": "제외된 공고예요",
    "pending_classification": "아직 분류되지 않은 공고예요",
}
NO_SUCH_CONTEST = "없는 공고 번호예요"


POSTABLE_STATUSES = ("stored", "ready")


def can_post_manually(c: Contest) -> tuple[bool, str | None]:
    """카드가 없는 `stored`(백로그)·`ready`(자동 게시 대기) 공고만 수동 게시할 수 있다.
    아니면 (False, 이유)."""
    if c.forum_thread_id is not None:
        return False, ALREADY_POSTED
    if c.status in POSTABLE_STATUSES:
        return True, None
    return False, _NOT_POSTABLE.get(c.status, "게시할 수 없는 공고예요")


def make_contest_group(bot: Any) -> app_commands.Group:
    group = app_commands.Group(name="공모전", description="공고 관리", guild_only=True)

    @group.command(name="게시", description="저장된 공고를 직접 게시합니다(운영자 전용)")
    @app_commands.describe(id="공고 번호(#번호)")
    async def post(interaction: discord.Interaction, id: int) -> None:
        roles = [r.id for r in getattr(interaction.user, "roles", [])]
        if not is_operator(roles, bot.repo.kv_get(f"role:{OPERATOR_ROLE}")):
            await interaction.response.send_message(NOT_OPERATOR, ephemeral=True)
            return
        try:
            c = bot.repo.get(id)
        except KeyError:
            await interaction.response.send_message(NO_SUCH_CONTEST, ephemeral=True)
            return
        ok, reason = can_post_manually(c)
        if not ok:
            await interaction.response.send_message(reason, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            posted = await bot.publish_manually(id)
        except Exception as e:  # 게시 전에 실패하면 상태가 그대로라 다시 시도할 수 있다
            logger.exception("수동 게시 실패: %s", id)
            await bot.log(f"공고 #{id} 수동 게시 실패: {e!r}")
            await interaction.followup.send("게시 중 오류가 났어요. #봇-로그를 확인해 주세요",
                                            ephemeral=True)
            return
        if not posted:  # 동시에 들어온 다른 게시(수동·자동)가 먼저 올렸다
            await interaction.followup.send(ALREADY_POSTED, ephemeral=True)
            return
        await interaction.followup.send("게시했어요", ephemeral=True)

    @group.command(name="목록", description="전체 공고 카드 목록을 새 스레드로 다시 올립니다(운영자 전용)")
    async def relist(interaction: discord.Interaction) -> None:
        roles = [r.id for r in getattr(interaction.user, "roles", [])]
        if not is_operator(roles, bot.repo.kv_get(f"role:{OPERATOR_ROLE}")):
            await interaction.response.send_message(NOT_OPERATOR, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            thread_id = await bot.post_backlog_list(today_kst())
        except Exception as e:
            logger.exception("목록 게시 실패")
            await bot.log(f"공고 목록 게시 실패: {e!r}")
            await interaction.followup.send("목록을 올리지 못했어요. #봇-로그를 확인해 주세요",
                                            ephemeral=True)
            return
        await interaction.followup.send(f"새 목록을 올렸어요: <#{thread_id}>", ephemeral=True)

    return group


def make_project_group(bot: Any) -> app_commands.Group:
    group = app_commands.Group(name="프로젝트", description="프로젝트 관리", guild_only=True)

    @group.command(name="종료", description="프로젝트를 종료하고 보관합니다(운영자 전용)")
    async def close(interaction: discord.Interaction) -> None:
        p, err = _check(bot, interaction)
        if err or p is None:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await interaction.response.send_modal(_CloseModal(bot, p.contest_id))

    return group
