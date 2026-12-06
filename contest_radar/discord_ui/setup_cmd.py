from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

import discord
from discord import app_commands

from contest_radar.db import Repo
from contest_radar.models import REGION_LABELS, TAG_LABELS, TAG_ROLE

ChannelKind = Literal["text", "forum", "voice"]
ActionKind = Literal["category", "text", "forum", "voice", "role", "forumtag"]

FORUM_NAME = "신규-공모전"
OPERATOR_ROLE = "운영자"


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    kind: ChannelKind = "text"


@dataclass(frozen=True)
class CategorySpec:
    name: str
    channels: tuple[ChannelSpec, ...] = ()


@dataclass(frozen=True)
class ServerLayout:
    categories: tuple[CategorySpec, ...]
    roles: tuple[str, ...]
    forum: str
    forum_tags: tuple[str, ...]


# 스펙 5절. `#새-공고-알림`은 포럼에 채널 메시지를 못 보내서 역할 멘션 묶음을 받는 채널이다.
SERVER_LAYOUT = ServerLayout(
    categories=(
        CategorySpec("운영", (ChannelSpec("공지"), ChannelSpec("봇-로그"))),
        CategorySpec("공모전 레이더", (
            ChannelSpec(FORUM_NAME, "forum"), ChannelSpec("새-공고-알림"),
            ChannelSpec("마감-임박"), ChannelSpec("주간-다이제스트"), ChannelSpec("제외된-공고"),
        )),
        CategorySpec("일정", (ChannelSpec("일정"),)),
        CategorySpec("회의", (ChannelSpec("회의록"), ChannelSpec("회의실", "voice"))),
        CategorySpec("진행 중 프로젝트"),
        CategorySpec("지난 프로젝트"),
    ),
    roles=(OPERATOR_ROLE, *TAG_ROLE.values()),
    forum=FORUM_NAME,
    forum_tags=(*TAG_LABELS.values(), *REGION_LABELS.values()),
)

_KV_PREFIX: dict[ActionKind, str] = {
    "category": "cat", "text": "ch", "forum": "ch", "voice": "ch",
    "role": "role", "forumtag": "forumtag",
}


@dataclass(frozen=True)
class SetupAction:
    kind: ActionKind
    name: str
    parent: str | None = None  # 채널은 카테고리 이름, 포럼 태그는 포럼 이름

    @property
    def kv_key(self) -> str:
        return f"{_KV_PREFIX[self.kind]}:{self.name}"


def plan_setup(existing_names: set[str], existing_categories: set[str] | None = None,
               existing_roles: set[str] | None = None,
               existing_tags: set[str] | None = None) -> list[SetupAction]:
    """없는 것만 만드는 작업 목록(멱등). `existing_names`는 채널 이름이다.
    카테고리/역할/포럼 태그는 이름이 채널과 겹칠 수 있어(예: 카테고리·채널 "일정") 따로 받는다.
    따로 주지 않으면 `existing_names`로 판단한다."""
    cats = existing_names if existing_categories is None else existing_categories
    roles = existing_names if existing_roles is None else existing_roles
    tags = existing_names if existing_tags is None else existing_tags

    plan: list[SetupAction] = []
    for cat in SERVER_LAYOUT.categories:
        if cat.name not in cats:
            plan.append(SetupAction("category", cat.name))
        for ch in cat.channels:
            if ch.name not in existing_names:
                plan.append(SetupAction(ch.kind, ch.name, cat.name))
    plan += [SetupAction("forumtag", t, SERVER_LAYOUT.forum)
             for t in SERVER_LAYOUT.forum_tags if t not in tags]
    plan += [SetupAction("role", r) for r in SERVER_LAYOUT.roles if r not in roles]
    return plan


# --- 디스코드 어댑터 (수동 확인 대상) ---
# 생성 API가 돌려준 객체는 게이트웨이 이벤트가 오기 전까지 guild 캐시에 없을 수 있어,
# 방금 만든 것은 `created`에 담아 두고 캐시보다 먼저 찾는다.
Created = dict[tuple[str, str], discord.abc.Snowflake]


def _find(guild: discord.Guild, kind: ActionKind, name: str,
          created: Created) -> discord.abc.Snowflake | None:
    if (kind, name) in created:
        return created[(kind, name)]
    if kind == "category":
        return discord.utils.get(guild.categories, name=name)
    if kind == "role":
        return discord.utils.get(guild.roles, name=name)
    if kind == "forumtag":
        forum = _find(guild, "forum", SERVER_LAYOUT.forum, created)
        if isinstance(forum, discord.ForumChannel):
            return discord.utils.get(forum.available_tags, name=name)
        return None
    want = {"forum": discord.ForumChannel, "voice": discord.VoiceChannel,
            "text": discord.TextChannel}[kind]
    return next((c for c in guild.channels if c.name == name and isinstance(c, want)), None)


_REASON = "contest-radar /설치"


async def _add_forum_tags(guild: discord.Guild, names: list[str], created: Created) -> None:
    # ForumChannel.create_tag는 객체에 캐시된 태그 목록을 덮어쓰는 방식이라 연달아 부르면
    # 앞서 만든 태그가 사라질 수 있다. 한 번의 edit로 모두 붙이고, 돌려받은 포럼을 기록한다.
    forum = _find(guild, "forum", SERVER_LAYOUT.forum, created)
    if not isinstance(forum, discord.ForumChannel):
        raise RuntimeError(f"포럼 #{SERVER_LAYOUT.forum}을 찾지 못했어요")
    tags = [*forum.available_tags, *(discord.ForumTag(name=n) for n in names)]
    updated = await forum.edit(available_tags=tags, reason=_REASON)
    if updated is not None:
        created[("forum", SERVER_LAYOUT.forum)] = updated


async def _execute(guild: discord.Guild, a: SetupAction, created: Created) -> None:
    obj: discord.abc.Snowflake
    if a.kind == "category":
        obj = await guild.create_category(a.name, reason=_REASON)
    elif a.kind == "role":
        obj = await guild.create_role(name=a.name, mentionable=a.name != OPERATOR_ROLE,
                                      reason=_REASON)
    else:
        category = _find(guild, "category", a.parent or "", created)
        cat = category if isinstance(category, discord.CategoryChannel) else None
        if a.kind == "forum":
            obj = await guild.create_forum(a.name, category=cat, reason=_REASON)
        elif a.kind == "voice":
            obj = await guild.create_voice_channel(a.name, category=cat, reason=_REASON)
        else:
            obj = await guild.create_text_channel(a.name, category=cat, reason=_REASON)
    created[(a.kind, a.name)] = obj


def record_ids(guild: discord.Guild, repo: Repo, created: Created | None = None) -> None:
    """레이아웃의 모든 항목 ID를 kv에 기록한다(이미 있던 것도 갱신)."""
    for a in plan_setup(set(), set(), set(), set()):
        obj = _find(guild, a.kind, a.name, created or {})
        if obj is not None:
            repo.kv_set(a.kv_key, str(obj.id))


async def run_setup(guild: discord.Guild, repo: Repo) -> list[SetupAction]:
    forum = _find(guild, "forum", SERVER_LAYOUT.forum, {})
    plan = plan_setup(
        {c.name for c in guild.channels if not isinstance(c, discord.CategoryChannel)},
        existing_categories={c.name for c in guild.categories},
        existing_roles={r.name for r in guild.roles},
        existing_tags=({t.name for t in forum.available_tags}
                       if isinstance(forum, discord.ForumChannel) else set()),
    )
    created: Created = {}
    for a in plan:
        if a.kind != "forumtag":
            await _execute(guild, a, created)
    new_tags = [a.name for a in plan if a.kind == "forumtag"]
    if new_tags:
        await _add_forum_tags(guild, new_tags, created)
    record_ids(guild, repo, created)
    return plan


logger = logging.getLogger(__name__)
ALERT_FAILED = "역할을 바꿀 수 없어요. 운영자에게 알려 주세요."
ALERT_ROLES: tuple[str, ...] = tuple(TAG_ROLE.values())  # 해커톤, 보안, 게임, 웹앱, AI


def role_changes(selected: set[str], current: set[str]) -> tuple[set[str], set[str]]:
    """(부여할 역할, 회수할 역할). 알림 역할 다섯 개만 다룬다."""
    wanted = selected & set(ALERT_ROLES)
    owned = current & set(ALERT_ROLES)
    return wanted - owned, owned - wanted


class _AlertSelect(discord.ui.Select):
    def __init__(self, repo: Repo, member: discord.Member) -> None:
        owned = {r.id for r in member.roles}
        options = [discord.SelectOption(
            label=name, value=name,
            default=(rid := repo.kv_get(f"role:{name}")) is not None and int(rid) in owned)
            for name in ALERT_ROLES]
        super().__init__(placeholder="받고 싶은 알림을 고르세요", min_values=0,
                         max_values=len(options), options=options)
        self.repo = repo

    async def callback(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        guild = interaction.guild
        if not isinstance(member, discord.Member) or guild is None:
            return
        have = {name for name in ALERT_ROLES
                if (rid := self.repo.kv_get(f"role:{name}")) and int(rid) in
                {r.id for r in member.roles}}
        add, remove = role_changes(set(self.values), have)

        def roles_of(names: set[str]) -> list[discord.Role]:
            out = []
            for n in sorted(names):
                rid = self.repo.kv_get(f"role:{n}")
                role = guild.get_role(int(rid)) if rid else None
                if role is not None:
                    out.append(role)
            return out

        try:
            if add:
                await member.add_roles(*roles_of(add), reason=_ALERT_REASON)
            if remove:
                await member.remove_roles(*roles_of(remove), reason=_ALERT_REASON)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("알림 역할 변경 실패: user=%s", member.id)
            await interaction.response.edit_message(content=ALERT_FAILED, view=None)
            return
        chosen = ", ".join(n for n in ALERT_ROLES if n in set(self.values)) or "없음"
        await interaction.response.edit_message(content=f"알림 설정을 저장했어요: {chosen}",
                                                view=None)


_ALERT_REASON = "contest-radar /알림설정"


def make_alert_command(repo: Repo) -> app_commands.Command:
    @app_commands.command(name="알림설정", description="받고 싶은 공고 알림 역할을 고릅니다")
    @app_commands.guild_only()
    async def alerts(interaction: discord.Interaction) -> None:
        member = interaction.user
        if not isinstance(member, discord.Member):
            return
        view = discord.ui.View(timeout=300)
        view.add_item(_AlertSelect(repo, member))
        await interaction.response.send_message("알림 받을 분야를 고르세요", view=view,
                                                ephemeral=True)

    return alerts


def make_setup_command(repo: Repo) -> app_commands.Command:
    @app_commands.command(name="설치", description="공모전 레이더 채널·역할·포럼 태그를 만듭니다")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup(interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await interaction.response.defer(ephemeral=True, thinking=True)
        plan = await run_setup(interaction.guild, repo)
        if plan:
            await interaction.followup.send(f"설치 완료: {len(plan)}개 항목을 만들었어요.",
                                            ephemeral=True)
        else:
            await interaction.followup.send("이미 모두 설치되어 있어요.", ephemeral=True)

    return setup
