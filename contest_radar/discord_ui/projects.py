"""확정된 공고의 프로젝트 채널·이벤트·일정 보드.

`confirm_project`는 `ProjectHost`(작은 어댑터 인터페이스)로만 디스코드와 이야기한다.
실제 구현은 `DiscordProjectOps`(RadarBot이 상속), 테스트는 가짜 객체를 쓴다.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from typing import Any, Protocol

import discord

from contest_radar.core.dates import KST
from contest_radar.core.text import slugify_short, truncate
from contest_radar.db import Project, Repo
from contest_radar.discord_ui.cards import (
    FORMAT_LABELS, MSG_LIMIT, build_contest_embed, card_files)
from contest_radar.discord_ui.schedule import (
    EventSpec,
    ProjectDates,
    board_items,
    build_event_specs,
    render_schedule_board,
)
from contest_radar.discord_ui.setup_cmd import OPERATOR_ROLE
from contest_radar.models import TAG_SLUG, Contest

__all__ = ["PROJECT_THREADS", "ProjectDates", "ProjectHost", "DiscordProjectOps",
           "channel_marker", "channel_overwrites_plan", "confirm_project", "kickoff_message",
           "event_description", "project_channel_name", "refresh_schedule_board",
           "schedule_items"]

logger = logging.getLogger(__name__)

PROJECT_THREADS = ["아이디어", "기술 스택", "회의록"]
CH_SCHEDULE = "일정"
CAT_ACTIVE = "③ 참가·진행"
KV_BOARD = "msg:schedule_board"
CHANNEL_NAME_LIMIT = 100
_STEPS_KEY = "_steps"
_KICKOFF_KEY = "_kickoff_msg"
_EVENTS_KEY = "_events_done"
# 스레드 단계는 이름이 아닌 고정 키(thread:0..)로 기록해, 이름을 바꿔도 다시 만들지 않는다.
_STEP_ORDER = ["kickoff", "pin", *(f"thread:{i}" for i in range(len(PROJECT_THREADS))),
               "events", "card", "status", "board"]

OverwritePlan = dict[str, Any]


def _now() -> datetime:
    return datetime.now(KST)


# --- 순수 함수 ---
def project_channel_name(c: Contest, today: date) -> str:
    """`{yy}-{태그역할명}-{짧은이름}`, 소문자, 100자 이하."""
    tags = c.classification.tags if c.classification else []
    role = TAG_SLUG[tags[0]] if tags else "프로젝트"
    short = slugify_short(c.title) or "프로젝트"
    return f"{today.year % 100:02d}-{role}-{short}".lower()[:CHANNEL_NAME_LIMIT]


def channel_marker(contest_id: int) -> str:
    """프로젝트 채널 토픽에 넣는 표식. 크래시 후 재시도 때 채널을 찾는 데 쓴다."""
    return f"contest-radar:{contest_id}"


def channel_overwrites_plan(member_ids: list[int], operator_role_id: int | None) -> OverwritePlan:
    """@everyone은 보기 거부, 멤버와 운영자 역할은 보기·쓰기 허용."""
    return {"deny_everyone": True, "allow_members": list(member_ids),
            "allow_roles": [int(operator_role_id)] if operator_role_id is not None else []}


def _fmt(d: date | None) -> str:
    return d.strftime("%m.%d") if d else "미정"


def kickoff_message(c: Contest, d: ProjectDates, member_ids: list[int],
                    roles: dict[int, str | None] | None = None) -> str:
    """공고 요약, 일정, 역할 분담표, 제출물 체크리스트. 값마다 길이를 잘라 2000자 안에 든다."""
    cl = c.classification
    roles = roles or {}
    lines = [f"**{truncate(c.title, 150)}** 프로젝트를 시작해요!", truncate(c.source_url, 300)]
    meta = [f"주최 {truncate(c.organizer, 80)}" if c.organizer else "",
            f"상금 {truncate((cl.prize if cl else None) or c.prize_text, 80)}"
            if (cl and cl.prize) or c.prize_text else "",
            FORMAT_LABELS.get(cl.format, "") if cl and cl.format else ""]
    if any(meta):
        lines.append(" · ".join(m for m in meta if m))
    lines += [f"• {truncate(s, 150)}" for s in (cl.summary if cl else [])]

    event = _fmt(d.event_start)
    if d.event_start and d.event_end and d.event_end != d.event_start:
        event = f"{event} ~ {_fmt(d.event_end)}"
    lines += ["", "**일정**", f"- 접수 마감: {_fmt(d.deadline)}", f"- 대회: {event}",
              f"- 제출일: {_fmt(d.submission)}",
              f"- 장소/URL: {truncate(d.location, 200) or '온라인'}"]

    lines += ["", "**역할 분담**"]
    lines += [f"- <@{m}>: {truncate(roles.get(m), 30) or '미정'}" for m in member_ids]

    lines += ["", "**제출물 체크리스트**", "- [ ] 참가 신청", "- [ ] 팀 구성 확정",
              "- [ ] 최종 제출"]
    return "\n".join(lines)


def event_description(c: Contest, member_ids: list[int], channel_id: int) -> str:
    """서버 이벤트 설명(팀원 멘션 줄 포함). 확정과 팀원 변경이 같은 문구를 쓴다."""
    mentions = " ".join(f"<@{m}>" for m in member_ids)
    return truncate(f"팀원: {mentions}\n프로젝트 채널: <#{channel_id}>\n{c.source_url}", 1000)


# --- 어댑터 인터페이스 ---
class ProjectHost(Protocol):
    repo: Repo

    async def log(self, msg: str) -> None: ...
    async def create_project_channel(self, contest_id: int, name: str,
                                     plan: OverwritePlan) -> int:
        """채널 토픽 `channel_marker(contest_id)`인 채널이 이미 있으면 그 ID를 돌려준다."""
    async def send_message(self, channel_id: int, content: str, *,
                           ping_users: bool = False) -> int: ...
    async def edit_message(self, channel_id: int, message_id: int, content: str) -> bool: ...
    async def pin_message(self, channel_id: int, message_id: int) -> None: ...
    async def create_thread(self, channel_id: int, name: str) -> int: ...
    async def create_event(self, spec: EventSpec, description: str) -> int: ...
    async def edit_card(self, thread_id: int, message_id: int, *, embed: discord.Embed,
                        view: discord.ui.View,
                        attachments: list[discord.File] | None = None) -> None: ...
    async def sync_thread_tags(self, contest_id: int) -> None: ...


# --- 확정 ---
_locks: dict[int, asyncio.Lock] = {}


def _steps(p: Project) -> list[str]:
    return list(p.dates.get(_STEPS_KEY, []))


def _done(p: Project) -> bool:
    return all(s in _steps(p) for s in _STEP_ORDER)


def is_complete(repo: Repo, contest_id: int) -> bool:
    p = repo.get_project(contest_id)
    return p is not None and _done(p)


def _save(repo: Repo, contest_id: int, step: str | None = None, **extra: Any) -> Project:
    """`projects.dates`에 값과 완료 단계를 기록하고 최신 행을 돌려준다."""
    p = repo.get_project(contest_id)
    assert p is not None
    steps = [*_steps(p), step] if step else _steps(p)
    repo.update_project(contest_id, dates={**p.dates, **extra, _STEPS_KEY: steps})
    p = repo.get_project(contest_id)
    assert p is not None
    return p


async def confirm_project(bot: ProjectHost, contest_id: int, member_ids: list[int],
                          dates: ProjectDates) -> int:
    """프로젝트 채널을 만들고 확정 처리한다. 멱등이며, 중간 실패 후 다시 부르면 남은 단계만 한다.
    이미 프로젝트가 있으면 저장된 멤버·날짜를 쓰고 인자는 무시한다."""
    async with _locks.setdefault(contest_id, asyncio.Lock()):
        step = "channel"
        try:
            channel_id = await _confirm(bot, contest_id, member_ids, dates)
        except Exception as e:
            p = bot.repo.get_project(contest_id)
            if p is not None:
                step = next((s for s in _STEP_ORDER if s not in _steps(p)), "?")
            logger.exception("확정 실패: %s", contest_id)
            await bot.log(f"공고 #{contest_id} 확정 중 실패({step}): {e!r}. "
                          "다시 확정을 누르면 이어서 진행해요.")
            raise
        try:  # 꾸미기 단계: 실패해도 확정 결과는 그대로
            await bot.sync_thread_tags(contest_id)
        except Exception as e:
            logger.exception("참가확정 태그 반영 실패: %s", contest_id)
            await bot.log(f"공고 #{contest_id} 참가확정 태그 반영 실패: {e!r}")
        return channel_id


async def _confirm(bot: ProjectHost, contest_id: int, member_ids: list[int],
                   dates: ProjectDates) -> int:
    repo = bot.repo
    c = repo.get(contest_id)
    p = repo.get_project(contest_id)
    if p is None:
        role_id = repo.kv_get(f"role:{OPERATOR_ROLE}")
        plan = channel_overwrites_plan(member_ids, int(role_id) if role_id else None)
        channel_id = await bot.create_project_channel(
            contest_id, project_channel_name(c, _now().date()), plan)
        repo.create_project(contest_id, channel_id, list(member_ids),
                            {**dates.to_json(), _STEPS_KEY: ["channel"]})
        p = repo.get_project(contest_id)
        assert p is not None
    if _done(p):
        return p.channel_id

    ch, members, d = p.channel_id, p.member_ids, ProjectDates.from_json(p.dates)

    if "kickoff" not in _steps(p):
        roles = {r.user_id: r.role for r in repo.responses(contest_id) if r.choice == "join"}
        mid = await bot.send_message(ch, kickoff_message(c, d, members, roles), ping_users=True)
        p = _save(repo, contest_id, "kickoff", **{_KICKOFF_KEY: mid})
    if "pin" not in _steps(p):
        await bot.pin_message(ch, int(p.dates[_KICKOFF_KEY]))
        p = _save(repo, contest_id, "pin")
    for i, name in enumerate(PROJECT_THREADS):
        if f"thread:{i}" not in _steps(p):
            await bot.create_thread(ch, name)
            p = _save(repo, contest_id, f"thread:{i}")

    if "events" not in _steps(p):
        desc = event_description(c, members, ch)
        for spec in build_event_specs(c.title, d, _now()):
            made = list(p.dates.get(_EVENTS_KEY, []))
            if spec.name in made:
                continue
            eid = await bot.create_event(spec, desc)
            repo.update_project(contest_id, event_ids=[*p.event_ids, eid])
            p = _save(repo, contest_id, **{_EVENTS_KEY: [*made, spec.name]})
        p = _save(repo, contest_id, "events")

    if "card" not in _steps(p):
        if c.forum_thread_id and c.card_message_id:
            from contest_radar.discord_ui.views import contest_view  # views가 이 모듈을 쓴다
            embed = build_contest_embed(c, repo.responses(contest_id), _now().date(),
                                        project_channel_id=ch)
            await bot.edit_card(c.forum_thread_id, c.card_message_id, embed=embed,
                                view=contest_view(contest_id, locked=True),
                                attachments=card_files(c) or None)
        p = _save(repo, contest_id, "card")
    if "status" not in _steps(p):
        repo.set_status(contest_id, "confirmed")
        p = _save(repo, contest_id, "status")
    if "board" not in _steps(p):
        await refresh_schedule_board(bot)
        _save(repo, contest_id, "board")
    return ch


def schedule_items(repo: Repo) -> list[tuple[date, str, list[int]]]:
    """확정된 프로젝트들의 일정 항목. `#일정` 보드와 주간 다이제스트가 함께 쓴다."""
    items: list[tuple[date, str, list[int]]] = []
    for c in repo.contests_with_status("confirmed"):
        p = repo.get_project(c.id)
        if p is not None:
            items += board_items(truncate(c.title, 80), ProjectDates.from_json(p.dates),
                                 p.member_ids)
    return items


async def refresh_schedule_board(bot: ProjectHost) -> None:
    """확정된 프로젝트들로 `#일정` 보드를 다시 그린다. 보드 메시지가 없으면 새로 보내고 고정한다."""
    repo = bot.repo
    items = schedule_items(repo)
    content = truncate(render_schedule_board(items, _now().date()), MSG_LIMIT)
    raw_ch = repo.kv_get(f"ch:{CH_SCHEDULE}")
    if raw_ch is None:
        raise RuntimeError(f"#{CH_SCHEDULE} 채널 ID가 없어요. /설치를 먼저 실행해 주세요")
    ch = int(raw_ch)
    raw_msg = repo.kv_get(KV_BOARD)
    if raw_msg and await bot.edit_message(ch, int(raw_msg), content):
        return
    mid = await bot.send_message(ch, content)
    repo.kv_set(KV_BOARD, str(mid))
    await bot.pin_message(ch, mid)


# --- 실제 디스코드 어댑터 (수동 확인 대상) ---
_REASON = "contest-radar 확정"
_TEAM_REASON = "contest-radar 팀 변경/종료"
_UPDATE_REASON = "contest-radar 공고 변경"
_NO_MENTIONS = discord.AllowedMentions.none()
_USER_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True)
_MEMBER_PERMS = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                            read_message_history=True,
                                            send_messages_in_threads=True)
# 봇은 자기에게 없는 권한을 overwrite로 줄 수 없다. 여기서 허용하는 권한은 README 2절에 모두 있어야 한다.
# 고정은 서버 권한 Pin Messages로 하므로 Manage Messages는 주지 않는다.
_BOT_PERMS = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                         read_message_history=True,
                                         create_public_threads=True,
                                         send_messages_in_threads=True)


async def _unarchive(thread: Any) -> None:
    """보관된 스레드는 수정·댓글이 막히므로 먼저 푼다."""
    if getattr(thread, "archived", False):
        await thread.edit(archived=False)


class DiscordProjectOps:
    """`ProjectHost`의 디스코드 구현. `RadarBot`이 상속한다(self는 commands.Bot)."""

    repo: Repo
    settings: Any

    async def _guild(self) -> discord.Guild:
        client: Any = self
        gid = self.settings.guild_id
        return client.get_guild(gid) or await client.fetch_guild(gid)

    async def _messageable(self, channel_id: int) -> Any:
        client: Any = self
        return client.get_channel(channel_id) or await client.fetch_channel(channel_id)

    async def create_project_channel(self, contest_id: int, name: str,
                                     plan: OverwritePlan) -> int:
        guild = await self._guild()
        client: Any = self
        raw_cat = self.repo.kv_get(f"cat:{CAT_ACTIVE}")
        found = guild.get_channel(int(raw_cat)) if raw_cat else None
        category = found if isinstance(found, discord.CategoryChannel) else None
        marker = channel_marker(contest_id)
        # 채널을 만든 뒤 DB 기록 전에 죽었으면, 표식이 있는 채널을 다시 쓴다.
        for existing in (category.text_channels if category else guild.text_channels):
            if existing.topic == marker:
                return existing.id
        overwrites: dict[Any, discord.PermissionOverwrite] = {}
        if plan["deny_everyone"]:
            overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        for rid in plan["allow_roles"]:
            # create_text_channel은 discord.Object를 멤버로 취급하므로 실제 Role이 필요하다.
            role = guild.get_role(rid)
            if role is None:
                await client.log(f"운영자 역할({rid})을 찾지 못해 프로젝트 채널 #{name}에 "
                                 "권한을 주지 못했어요. 운영자는 이 채널을 볼 수 없어요. "
                                 "/설치를 다시 실행해 주세요")
                continue
            overwrites[role] = _MEMBER_PERMS
        for uid in plan["allow_members"]:
            overwrites[discord.Object(id=uid, type=discord.Member)] = _MEMBER_PERMS
        # 봇 자신도 채널을 볼 수 있어야 킥오프·스레드를 만들 수 있다.
        overwrites[discord.Object(id=client.user.id, type=discord.Member)] = _BOT_PERMS
        channel = await guild.create_text_channel(
            name, overwrites=overwrites, category=category, topic=marker, reason=_REASON)
        return channel.id

    async def send_message(self, channel_id: int, content: str, *,
                           ping_users: bool = False) -> int:
        ch = await self._messageable(channel_id)
        msg = await ch.send(content, allowed_mentions=_USER_MENTIONS if ping_users
                            else _NO_MENTIONS)
        return msg.id

    async def edit_message(self, channel_id: int, message_id: int, content: str) -> bool:
        ch = await self._messageable(channel_id)
        try:
            await ch.get_partial_message(message_id).edit(content=content,
                                                          allowed_mentions=_NO_MENTIONS)
        except discord.NotFound:
            return False
        return True

    async def pin_message(self, channel_id: int, message_id: int) -> None:
        ch = await self._messageable(channel_id)
        await ch.get_partial_message(message_id).pin(reason=_REASON)

    async def create_thread(self, channel_id: int, name: str) -> int:
        ch = await self._messageable(channel_id)
        thread = await ch.create_thread(name=name, type=discord.ChannelType.public_thread,
                                        reason=_REASON)
        return thread.id

    async def create_event(self, spec: EventSpec, description: str) -> int:
        guild = await self._guild()
        event = await guild.create_scheduled_event(
            name=spec.name, start_time=spec.start, end_time=spec.end,
            entity_type=discord.EntityType.external,
            privacy_level=discord.PrivacyLevel.guild_only,
            location=spec.location, description=description, reason=_REASON)
        return event.id

    async def edit_card(self, thread_id: int, message_id: int, *, embed: discord.Embed,
                        view: discord.ui.View,
                        attachments: list[discord.File] | None = None) -> None:
        thread = await self._messageable(thread_id)
        await _unarchive(thread)
        kw = {} if attachments is None else {"attachments": attachments}  # None이면 첨부 유지
        try:
            await thread.get_partial_message(message_id).edit(embed=embed, view=view,
                                                              allowed_mentions=_NO_MENTIONS, **kw)
        except discord.NotFound:  # 카드가 지워졌으면 확정을 막지 않고 기록만 한다
            logger.warning("카드 메시지 없음: thread=%s message=%s", thread_id, message_id)

    # --- 공고 변경 반영(jobs.apply_updates) ---
    async def rename_thread(self, thread_id: int, name: str) -> None:
        thread = await self._messageable(thread_id)
        await _unarchive(thread)
        await thread.edit(name=name)

    async def edit_event(self, event_id: int, spec: EventSpec) -> None:
        guild = await self._guild()
        try:
            event = guild.get_scheduled_event(event_id) or await guild.fetch_scheduled_event(
                event_id)
            await event.edit(start_time=spec.start, end_time=spec.end, reason=_UPDATE_REASON)
        except discord.NotFound:  # 이미 끝나서 지워진 이벤트
            logger.warning("서버 이벤트 없음: %s", event_id)

    # --- 팀 변경·종료(project_cmds) ---
    async def set_member_access(self, channel_id: int, user_id: int, allow: bool) -> None:
        ch = await self._messageable(channel_id)
        if allow:
            guild = await self._guild()
            member = guild.get_member(user_id) or await guild.fetch_member(user_id)
            await ch.set_permissions(member, overwrite=_MEMBER_PERMS, reason=_TEAM_REASON)
            return
        client: Any = self
        try:
            await client.http.delete_channel_permissions(channel_id, user_id,
                                                         reason=_TEAM_REASON)
        except discord.NotFound:  # 이미 권한이 없다
            pass

    async def edit_event_description(self, event_id: int, description: str) -> None:
        guild = await self._guild()
        try:
            event = guild.get_scheduled_event(event_id) or await guild.fetch_scheduled_event(
                event_id)
            await event.edit(description=description, reason=_TEAM_REASON)
        except discord.NotFound:  # 이미 끝나서 지워진 이벤트
            logger.warning("서버 이벤트 없음: %s", event_id)

    async def move_channel(self, channel_id: int, category_id: int) -> None:
        ch = await self._messageable(channel_id)
        guild = await self._guild()
        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            raise RuntimeError(f"카테고리({category_id})를 찾지 못했어요")
        await ch.edit(category=category, sync_permissions=False, reason=_TEAM_REASON)
