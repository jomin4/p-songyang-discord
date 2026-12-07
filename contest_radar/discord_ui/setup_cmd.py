from __future__ import annotations

import logging
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import discord
from discord import app_commands

from contest_radar.db import Repo
from contest_radar.models import ALL_FORUM_TAGS, FORUM_TAG_EMOJI, TAG_ROLE

ChannelKind = Literal["text", "forum", "voice"]
ActionKind = Literal["category", "text", "forum", "voice", "role", "forumtag"]

FORUM_NAME = "공모전-게시판"
GUIDE_CHANNEL = "안내"
GUIDE_MSG_KEY = f"msg:{GUIDE_CHANNEL}"
OPERATOR_ROLE = "운영자"


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    kind: ChannelKind = "text"
    readonly: bool = False  # @everyone 쓰기 거부, 봇만 쓰기


@dataclass(frozen=True)
class CategorySpec:
    name: str
    channels: tuple[ChannelSpec, ...] = ()
    private: bool = False  # @everyone 보기 거부, 운영자·봇만


@dataclass(frozen=True)
class ServerLayout:
    categories: tuple[CategorySpec, ...]
    roles: tuple[str, ...]
    forum: str
    forum_tags: tuple[str, ...]


# 사용 흐름 순서(①~④). `#알림`은 포럼에 채널 메시지를 못 보내서 역할 멘션·마감 리마인드·
# 주간 다이제스트를 받는 채널이다.
SERVER_LAYOUT = ServerLayout(
    categories=(
        CategorySpec("① 시작하기", (ChannelSpec(GUIDE_CHANNEL, readonly=True),
                                  ChannelSpec("공지", readonly=True))),
        CategorySpec("② 공모전 찾기", (ChannelSpec(FORUM_NAME, "forum"), ChannelSpec("알림"))),
        CategorySpec("③ 참가·진행", (ChannelSpec("일정"), ChannelSpec("회의록"),
                                   ChannelSpec("회의실", "voice"))),
        CategorySpec("④ 지난 프로젝트"),
        CategorySpec("💬 라운지", (ChannelSpec("잡담"),)),
        CategorySpec("🔒 운영", (ChannelSpec("봇-로그"), ChannelSpec("제외된-공고")), private=True),
    ),
    roles=(OPERATOR_ROLE, *TAG_ROLE.values()),
    forum=FORUM_NAME,
    forum_tags=ALL_FORUM_TAGS,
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


@dataclass(frozen=True)
class Rename:
    kind: ActionKind
    old: str
    new: str

    @property
    def old_key(self) -> str:
        return f"{_KV_PREFIX[self.kind]}:{self.old}"

    @property
    def new_key(self) -> str:
        return f"{_KV_PREFIX[self.kind]}:{self.new}"


# 옛 서버 구조 → 새 이름. 지우지 않고 이름만 바꿔 ID·메시지·스레드를 유지한다.
RENAMES: tuple[Rename, ...] = (
    Rename("forum", "신규-공모전", FORUM_NAME),
    Rename("text", "새-공고-알림", "알림"),
    Rename("text", "일반", "잡담"),  # 기본 텍스트 채널만(음성 `일반`은 그대로)
    Rename("category", "운영", "🔒 운영"),
    Rename("category", "공모전 레이더", "② 공모전 찾기"),
    Rename("category", "진행 중 프로젝트", "③ 참가·진행"),
    Rename("category", "지난 프로젝트", "④ 지난 프로젝트"),
    Rename("role", "보안", "보안·CTF"),
    Rename("role", "웹앱", "웹·앱"),
    Rename("role", "AI", "AI·데이터"),
)


def plan_renames(existing: set[tuple[ActionKind, str]]) -> list[Rename]:
    """`existing`은 서버에 있는 (종류, 이름). 원본이 있고 새 이름 대상이 없을 때만 바꾼다.
    새 이름이 이미 있으면 그대로 두고(옛 것은 `/정리` 후보) 새 것을 기록한다."""
    return [r for r in RENAMES
            if (r.kind, r.old) in existing and (r.kind, r.new) not in existing]


def plan_setup(existing_names: set[str], existing_categories: set[str] | None = None,
               existing_roles: set[str] | None = None,
               existing_tags: set[str] | None = None) -> list[SetupAction]:
    """없는 것만 만드는 작업 목록(멱등). `existing_names`는 채널 이름이다.
    카테고리/역할/포럼 태그는 이름이 채널과 겹칠 수 있어(예: 카테고리·채널 "일정") 따로 받는다.
    따로 주지 않으면 `existing_names`로 판단한다. 역할을 먼저 만든다(비공개 카테고리 권한에
    운영자 역할이 필요)."""
    cats = existing_names if existing_categories is None else existing_categories
    roles = existing_names if existing_roles is None else existing_roles
    tags = existing_names if existing_tags is None else existing_tags

    plan = [SetupAction("role", r) for r in SERVER_LAYOUT.roles if r not in roles]
    for cat in SERVER_LAYOUT.categories:
        if cat.name not in cats:
            plan.append(SetupAction("category", cat.name))
        for ch in cat.channels:
            if ch.name not in existing_names:
                plan.append(SetupAction(ch.kind, ch.name, cat.name))
    plan += [SetupAction("forumtag", t, SERVER_LAYOUT.forum)
             for t in SERVER_LAYOUT.forum_tags if t not in tags]
    return plan


def overwrites_for(spec: ChannelSpec | CategorySpec, guild: Any, operator_role: Any,
                   bot_member: Any) -> dict[Any, discord.PermissionOverwrite]:
    """레이아웃 항목에 필요한 권한 덮어쓰기. 해당 없으면 빈 dict."""
    if isinstance(spec, ChannelSpec) and spec.readonly:
        return {
            guild.default_role: discord.PermissionOverwrite(send_messages=False,
                                                            create_public_threads=False),
            bot_member: discord.PermissionOverwrite(send_messages=True),
        }
    if isinstance(spec, CategorySpec) and spec.private:
        out = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
        for who in (operator_role, bot_member):
            if who is not None:
                out[who] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
        return out
    return {}


def merge_overwrites(current: Mapping[Any, discord.PermissionOverwrite],
                     desired: Mapping[Any, discord.PermissionOverwrite],
                     ) -> dict[Any, discord.PermissionOverwrite] | None:
    """현재 덮어쓰기에 원하는 값(None이 아닌 항목)만 얹는다. 바뀔 것이 없으면 None.
    대상은 `.id`로 맞춘다(캐시에 따라 Role/Member/Object로 올 수 있음)."""
    by_id = {k.id: k for k in current}
    merged = dict(current)
    changed = False
    for target, want in desired.items():
        key = by_id.get(target.id, target)
        have = merged.get(key, discord.PermissionOverwrite())
        new = discord.PermissionOverwrite(**dict(have))
        new.update(**{k: v for k, v in want if v is not None})
        if new != have or key not in merged:
            merged[key] = new
            changed = True
    return merged if changed else None


def same_overwrites(a: Mapping[Any, discord.PermissionOverwrite],
                    b: Mapping[Any, discord.PermissionOverwrite]) -> bool:
    return {k.id: v for k, v in a.items()} == {k.id: v for k, v in b.items()}


def plan_order(current: Sequence[Hashable], wanted: Sequence[Hashable],
               group: Mapping[Hashable, Hashable] | None = None) -> list[Hashable] | None:
    """`current`(지금 순서)를 `wanted`가 앞, 나머지는 지금 순서로 다시 세운 목록.
    이미 `wanted`가 그 순서이고 같은 묶음(카테고리) 안에서 다른 항목보다 앞이면 None."""
    present = set(current)
    want = [w for w in wanted if w in present]
    wanted_set = set(want)
    g = group or {}
    ok = [c for c in current if c in wanted_set] == want
    seen_other: set[Hashable] = set()  # 레이아웃 밖 항목이 나온 묶음
    for c in current:
        if c in wanted_set:
            if g.get(c) in seen_other:
                ok = False
        else:
            seen_other.add(g.get(c))
    if ok:
        return None
    return [*want, *(c for c in current if c not in wanted_set)]


def _norm_emoji(e: str | None) -> str | None:
    return e.replace("️", "") if e else None


def forum_tags_plan(existing: Sequence[tuple[str, str | None]], wanted: Sequence[str],
                    emoji: Mapping[str, str]) -> list[tuple[str, str | None]] | None:
    """포럼 태그 전체 목록(이름, 아이콘). 기존 태그는 자리·ID 유지하고 아이콘만 맞추며,
    없는 태그는 뒤에 붙인다. 레이아웃 밖 태그는 그대로 둔다. 바뀔 것이 없으면 None."""
    names = {n for n, _ in existing}
    want = set(wanted)
    out: list[tuple[str, str | None]] = []
    changed = False
    for n, e in existing:
        if n in want and _norm_emoji(e) != _norm_emoji(emoji.get(n)):
            out.append((n, emoji.get(n)))
            changed = True
        else:
            out.append((n, e))
    for n in wanted:
        if n not in names:
            out.append((n, emoji.get(n)))
            changed = True
    return out if changed else None


GUIDE_TEXT = """\
**공모전 레이더 사용 안내**

**① 시작하기** — 이 #안내 글과 #공지를 먼저 읽어 주세요.

**② 공모전 찾기** — 봇이 IT 공모전을 모아 #공모전-게시판에 카드로 올려요. \
태그(분야·지역·방식·마감임박·참가확정)로 골라 볼 수 있어요.
관심 분야 새 공고는 #알림에서 멘션으로 알려 드려요. \
`/알림설정`으로 받고 싶은 분야(해커톤·보안·CTF·게임·웹·앱·AI·데이터)를 고르세요. \
마감 리마인드와 주간 다이제스트도 #알림에 올라와요.

**③ 참가·진행** — 카드 아래 **참여 희망**(참가) / **거절**(불참) 버튼으로 의사를 남겨 주세요. \
운영자가 참가를 확정하면 #일정에 일정이 잡히고 이 카테고리에 프로젝트 채널이 생겨요. \
회의는 #회의록과 🔊회의실을 써 주세요.

**④ 지난 프로젝트** — 끝난 프로젝트 채널은 여기로 옮겨져 보관돼요.

💬 **라운지** — #잡담에서 편하게 이야기해요.

운영자: 게시판에 아직 안 올라온 저장 공고는 `/공모전 게시 <id>`로 올릴 수 있어요."""


@dataclass
class SetupResult:
    renamed: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)  # 권한·포럼 태그·안내글
    failed: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.renamed or self.created or self.moved or self.updated)


def setup_reply(r: SetupResult) -> str:
    if not r.changed and not r.failed:
        return "이미 모두 설치되어 있어요."
    text = (f"설치 완료: 이름 변경 {len(r.renamed)}개, 새로 만듦 {len(r.created)}개, "
            f"이동·순서 {len(r.moved)}개, 권한·태그·안내글 {len(r.updated)}개를 처리했어요.")
    if r.failed:
        text += ("\n처리하지 못한 항목(봇 역할 순서·권한을 확인한 뒤 `/설치`를 다시 실행해 주세요): "
                 + ", ".join(r.failed))
    return text[:2000]


# --- 디스코드 어댑터 (수동 확인 대상) ---
# 생성·수정 API가 돌려준 객체는 게이트웨이 이벤트가 오기 전까지 guild 캐시에 없거나 옛 이름일 수
# 있어, 방금 만들거나 이름을 바꾼 것은 `created`에 담아 두고 캐시보다 먼저 찾는다.
Created = dict[tuple[str, str], Any]

_CHANNEL_TYPE: dict[str, type] = {
    "category": discord.CategoryChannel, "forum": discord.ForumChannel,
    "voice": discord.VoiceChannel, "text": discord.TextChannel,
}


def _find(guild: discord.Guild, kind: ActionKind, name: str, created: Created) -> Any:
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
    want = _CHANNEL_TYPE[kind]
    return next((c for c in guild.channels if c.name == name and isinstance(c, want)), None)


def _by_kv(guild: discord.Guild, kind: ActionKind, raw: str | None) -> Any:
    if not raw:
        return None
    if kind == "role":
        return guild.get_role(int(raw))
    ch = guild.get_channel(int(raw))
    return ch if isinstance(ch, _CHANNEL_TYPE[kind]) else None


_REASON = "contest-radar /설치"


def _fail(result: SetupResult, what: str) -> None:
    logger.exception("/설치 실패: %s", what)
    result.failed.append(what)


async def _apply_renames(guild: discord.Guild, repo: Repo, created: Created,
                         result: SetupResult) -> None:
    """원본은 kv 옛 키 ID → 옛 이름(같은 종류) 순으로, 대상은 새 이름 → kv 새 키 ID로 찾는다.
    바꾸지 못하면(권한 부족 등) 옛 것을 새 이름 자리에 기록해 중복 생성을 막고 다음 실행에 다시 시도한다."""
    sources: dict[Rename, Any] = {}
    existing: set[tuple[ActionKind, str]] = set()
    for r in RENAMES:
        src = _by_kv(guild, r.kind, repo.kv_get(r.old_key)) or _find(guild, r.kind, r.old, {})
        if src is not None:
            sources[r] = src
            existing.add((r.kind, r.old))
        tgt = _find(guild, r.kind, r.new, {})
        if tgt is None:
            tgt = _by_kv(guild, r.kind, repo.kv_get(r.new_key))
            if tgt is not None and src is not None and tgt.id == src.id:
                tgt = None  # 지난번 이름 변경 실패 때 기록해 둔 같은 원본
        if tgt is not None:
            existing.add((r.kind, r.new))
    for r in plan_renames(existing):
        obj = sources[r]
        try:
            updated = await obj.edit(name=r.new, reason=_REASON)
        except discord.HTTPException:
            _fail(result, f"{r.old}→{r.new} 이름 변경")
            created[(r.kind, r.new)] = obj
        else:
            created[(r.kind, r.new)] = updated or obj
            result.renamed.append(f"{r.old}→{r.new}")
        repo.kv_set(r.new_key, str(obj.id))
    for r in RENAMES:  # 코드는 새 이름 키만 읽는다
        repo.kv_delete(r.old_key)


def _layout_category(name: str) -> CategorySpec:
    return next(c for c in SERVER_LAYOUT.categories if c.name == name)


async def _execute(guild: discord.Guild, a: SetupAction, created: Created) -> None:
    obj: Any
    operator = _find(guild, "role", OPERATOR_ROLE, created)
    if a.kind == "category":
        ow = overwrites_for(_layout_category(a.name), guild, operator, guild.me)
        obj = await guild.create_category(a.name, overwrites=ow, reason=_REASON)
    elif a.kind == "role":
        obj = await guild.create_role(name=a.name, mentionable=a.name != OPERATOR_ROLE,
                                      reason=_REASON)
    else:
        spec = _layout_category(a.parent or "")
        category = _find(guild, "category", spec.name, created)
        cat = category if isinstance(category, discord.CategoryChannel) else None
        ch_spec = next(c for c in spec.channels if c.name == a.name)
        ow = (overwrites_for(spec, guild, operator, guild.me) if spec.private
              else overwrites_for(ch_spec, guild, operator, guild.me))
        if a.kind == "forum":
            obj = await guild.create_forum(a.name, category=cat, overwrites=ow, reason=_REASON)
        elif a.kind == "voice":
            obj = await guild.create_voice_channel(a.name, category=cat, overwrites=ow,
                                                   reason=_REASON)
        else:
            obj = await guild.create_text_channel(a.name, category=cat, overwrites=ow,
                                                  reason=_REASON)
    created[(a.kind, a.name)] = obj


def _bucket(ch: Any) -> str:
    if isinstance(ch, discord.CategoryChannel):
        return "category"
    return "voice" if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)) else "text"


async def _arrange(guild: discord.Guild, created: Created, result: SetupResult) -> None:
    """카테고리 순서, 레이아웃 채널의 카테고리·순서를 맞춘다. 묶음(카테고리/텍스트/음성)마다 한 번의
    일괄 위치 변경으로 보내 캐시가 늦어도 순서가 꼬이지 않게 한다."""
    channels: dict[int, Any] = {c.id: c for c in guild.channels}
    channels.update({o.id: o for (k, _), o in created.items() if k in _CHANNEL_TYPE})
    want_parent: dict[int, int] = {}
    wanted: dict[str, list[int]] = {"category": [], "text": [], "voice": []}
    names: dict[int, str] = {}
    for spec in SERVER_LAYOUT.categories:
        cat = _find(guild, "category", spec.name, created)
        if cat is None:
            continue
        wanted["category"].append(cat.id)
        for ch_spec in spec.channels:
            ch = _find(guild, ch_spec.kind, ch_spec.name, created)
            if ch is None:
                continue
            want_parent[ch.id] = cat.id
            wanted[_bucket(ch)].append(ch.id)
            names[ch.id] = ch_spec.name
    for bucket, want in wanted.items():
        members = sorted((c for c in channels.values() if _bucket(c) == bucket),
                         key=lambda c: (c.position, c.id))
        current = [c.id for c in members]
        group = {c.id: want_parent.get(c.id, c.category_id) for c in members}
        order = plan_order(current, want, None if bucket == "category" else group)
        moves = [c.id for c in members
                 if c.id in want_parent and c.category_id != want_parent[c.id]]
        if order is None and not moves:
            continue
        payload = []
        for pos, cid in enumerate(order or current):
            d: dict[str, Any] = {"id": cid, "position": pos}
            if cid in moves:
                d.update(parent_id=want_parent[cid], lock_permissions=False)
            payload.append(d)
        try:
            await guild._state.http.bulk_channel_update(guild.id, payload, reason=_REASON)
        except discord.HTTPException:
            _fail(result, f"{bucket} 위치 정리")
            continue
        result.moved += [names[cid] for cid in moves]
        if order is not None:
            result.moved.append({"category": "카테고리 순서", "text": "채널 순서",
                                 "voice": "음성 채널 순서"}[bucket])


async def _apply_permissions(guild: discord.Guild, created: Created,
                             result: SetupResult) -> None:
    operator = _find(guild, "role", OPERATOR_ROLE, created)
    for spec in SERVER_LAYOUT.categories:
        cat = _find(guild, "category", spec.name, created)
        if cat is None:
            continue
        cat_ow = dict(cat.overwrites)
        if spec.private:
            merged = merge_overwrites(cat_ow, overwrites_for(spec, guild, operator, guild.me))
            if merged is not None:
                try:
                    await cat.edit(overwrites=merged, reason=_REASON)
                    result.updated.append(f"{spec.name} 권한")
                except discord.HTTPException:
                    _fail(result, f"{spec.name} 권한")
                    continue
                cat_ow = merged
        for ch_spec in spec.channels:
            ch = _find(guild, ch_spec.kind, ch_spec.name, created)
            if ch is None:
                continue
            if spec.private:  # 비공개 카테고리 채널은 카테고리와 같게(동기화)
                new = None if same_overwrites(ch.overwrites, cat_ow) else cat_ow
            else:
                new = merge_overwrites(ch.overwrites,
                                       overwrites_for(ch_spec, guild, operator, guild.me))
            if new is None:
                continue
            try:
                await ch.edit(overwrites=new, reason=_REASON)
                result.updated.append(f"#{ch_spec.name} 권한")
            except discord.HTTPException:
                _fail(result, f"#{ch_spec.name} 권한")


async def _rewrite_forum_tags(guild: discord.Guild, created: Created,
                              result: SetupResult) -> None:
    # ForumChannel.create_tag는 캐시된 태그 목록을 덮어쓰는 방식이라 연달아 부르면 앞서 만든 태그가
    # 사라질 수 있다. 태그 전체를 한 번의 edit로 다시 쓴다(기존 태그는 같은 ID로 → 스레드 태그 유지).
    forum = _find(guild, "forum", SERVER_LAYOUT.forum, created)
    if not isinstance(forum, discord.ForumChannel):
        result.failed.append(f"#{SERVER_LAYOUT.forum} 포럼 태그(포럼 없음)")
        return
    by_name = {t.name: t for t in forum.available_tags}
    plan = forum_tags_plan([(t.name, t.emoji.name if t.emoji else None)
                            for t in forum.available_tags],
                           SERVER_LAYOUT.forum_tags, FORUM_TAG_EMOJI)
    if plan is None:
        return
    tags: list[discord.ForumTag] = []
    for name, emoji in plan:
        old = by_name.get(name)
        if old is not None and name not in SERVER_LAYOUT.forum_tags:
            tags.append(old)
            continue
        tag = discord.ForumTag(name=name, emoji=emoji,
                               moderated=old.moderated if old is not None else False)
        if old is not None:
            tag.id = old.id
        tags.append(tag)
    try:
        updated = await forum.edit(available_tags=tags, reason=_REASON)
    except discord.HTTPException:
        _fail(result, "포럼 태그")
        return
    if updated is not None:
        created[("forum", SERVER_LAYOUT.forum)] = updated
    result.created += [f"태그 {n}" for n, _ in plan if n not in by_name]
    if any(_norm_emoji(by_name[n].emoji.name if by_name[n].emoji else None) != _norm_emoji(e)
           for n, e in plan if n in by_name):
        result.updated.append("포럼 태그 아이콘")


async def _post_guide(guild: discord.Guild, repo: Repo, created: Created,
                      result: SetupResult) -> None:
    ch = _find(guild, "text", GUIDE_CHANNEL, created)
    if not isinstance(ch, discord.TextChannel):
        return
    try:
        raw = repo.kv_get(GUIDE_MSG_KEY)
        msg = None
        if raw:
            try:
                msg = await ch.fetch_message(int(raw))
            except discord.NotFound:
                msg = None
        if msg is not None:
            if msg.content != GUIDE_TEXT:
                await msg.edit(content=GUIDE_TEXT)
                result.updated.append("안내글")
            return
        msg = await ch.send(GUIDE_TEXT, allowed_mentions=discord.AllowedMentions.none())
        repo.kv_set(GUIDE_MSG_KEY, str(msg.id))
        result.updated.append("안내글")
    except discord.HTTPException:
        _fail(result, "안내글")
        return
    try:
        await msg.pin(reason=_REASON)
    except discord.HTTPException:
        _fail(result, "안내글 고정")


def record_ids(guild: discord.Guild, repo: Repo, created: Created | None = None) -> None:
    """레이아웃의 모든 항목 ID를 kv에 기록한다(이미 있던 것도 갱신)."""
    for a in plan_setup(set(), set(), set(), set()):
        obj = _find(guild, a.kind, a.name, created or {})
        if obj is not None:
            repo.kv_set(a.kv_key, str(obj.id))


async def run_setup(guild: discord.Guild, repo: Repo) -> SetupResult:
    """이름 변경 → 생성(역할 먼저) → 이동·순서 → 권한 → 포럼 태그 → ID 기록 → 안내글. 멱등."""
    result = SetupResult()
    created: Created = {}
    await _apply_renames(guild, repo, created, result)

    known = {(k, n) for (k, n) in created}
    forum = _find(guild, "forum", SERVER_LAYOUT.forum, created)
    plan = plan_setup(
        {c.name for c in guild.channels if not isinstance(c, discord.CategoryChannel)}
        | {n for k, n in known if k in ("text", "forum", "voice")},
        existing_categories={c.name for c in guild.categories}
        | {n for k, n in known if k == "category"},
        existing_roles={r.name for r in guild.roles} | {n for k, n in known if k == "role"},
        existing_tags=({t.name for t in forum.available_tags}
                       if isinstance(forum, discord.ForumChannel) else set()),
    )
    for a in plan:
        if a.kind == "forumtag":
            continue
        try:
            await _execute(guild, a, created)
        except discord.HTTPException:
            _fail(result, f"{a.name} 만들기")
        else:
            result.created.append(a.name)

    await _arrange(guild, created, result)
    await _apply_permissions(guild, created, result)
    await _rewrite_forum_tags(guild, created, result)
    record_ids(guild, repo, created)
    await _post_guide(guild, repo, created, result)
    return result


logger = logging.getLogger(__name__)
ALERT_FAILED = "역할을 바꿀 수 없어요. 운영자에게 알려 주세요."
ALERT_ROLES: tuple[str, ...] = tuple(TAG_ROLE.values())  # 해커톤, 보안·CTF, 게임, 웹·앱, AI·데이터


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
        result = await run_setup(interaction.guild, repo)
        await interaction.followup.send(setup_reply(result), ephemeral=True)

    return setup
