from __future__ import annotations

import logging
from collections.abc import Hashable, Iterable, Mapping, Sequence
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


_ALERT_FIELDS = ", ".join(TAG_ROLE.values())  # 이름에 "·"가 있어 쉼표로 구분한다

GUIDE_TEXT = f"""\
**공모전 레이더 사용 안내**

**① 시작하기** — 이 #안내 글과 #공지를 먼저 읽어 주세요.

**② 공모전 찾기** — 봇이 IT 공모전을 모아 #공모전-게시판에 카드로 올려요. \
태그(분야·지역·방식·마감임박·참가확정)로 골라 볼 수 있어요.
관심 분야 새 공고는 #알림에서 멘션으로 알려 드려요. \
`/알림설정`으로 받고 싶은 분야({_ALERT_FIELDS})를 고르세요. \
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


_BUCKET_LABEL = {"category": "카테고리 순서", "text": "채널 순서", "voice": "음성 채널 순서"}


def plan_reorder(members: Sequence[tuple[int, int, int | None]], target: Sequence[int],
                 want_parent: Mapping[int, int]) -> list[dict[str, Any]]:
    """묶음 일괄 위치 변경에 실을 항목만. `members`=지금 (id, position, 카테고리 id),
    `target`=목표 순서(인덱스가 곧 목표 position), `want_parent`=옮길 카테고리.
    position이 이미 목표 인덱스이고 카테고리도 맞는 항목은 뺀다(그런 항목은 그대로 두면 목표 순서가
    된다). 하나라도 권한이 없는 채널이 있어도 바뀔 것 없는 채널 때문에 전체가 막히지 않는다."""
    cur = {cid: (pos, parent) for cid, pos, parent in members}
    out: list[dict[str, Any]] = []
    for idx, cid in enumerate(target):
        pos, parent = cur[cid]
        moved = cid in want_parent and parent != want_parent[cid]
        if not moved and pos == idx:
            continue
        d: dict[str, Any] = {"id": cid, "position": idx}
        if moved:
            d.update(parent_id=want_parent[cid], lock_permissions=False)
        out.append(d)
    return out


def split_reorder(payload: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """디스코드는 일괄 위치 변경 한 번에 카테고리(parent_id) 변경을 하나만 받는다(40009).
    카테고리를 옮기는 항목은 하나씩 따로, 나머지 위치만 바꾸는 항목은 마지막에 한 번에 보낸다."""
    moves = [[d] for d in payload if "parent_id" in d]
    rest = [d for d in payload if "parent_id" not in d]
    return moves + ([rest] if rest else [])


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
        payload = plan_reorder([(c.id, c.position, c.category_id) for c in members],
                               order or current, want_parent)
        if not payload:
            continue
        try:
            for part in split_reorder(payload):
                await guild._state.http.bulk_channel_update(guild.id, part, reason=_REASON)
        except discord.HTTPException:
            _fail(result, _BUCKET_LABEL[bucket])
            continue
        result.moved += [names[cid] for cid in moves]
        if order is not None:
            result.moved.append(_BUCKET_LABEL[bucket])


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
        if msg is None:
            msg = await ch.send(GUIDE_TEXT, allowed_mentions=discord.AllowedMentions.none())
            repo.kv_set(GUIDE_MSG_KEY, str(msg.id))
            result.updated.append("안내글")
        elif msg.content != GUIDE_TEXT:
            await msg.edit(content=GUIDE_TEXT)
            result.updated.append("안내글")
    except discord.HTTPException:
        _fail(result, "안내글")
        return
    if msg.pinned:
        return
    try:  # 고정 실패는 다음 /설치에서 다시 시도한다(찾은 글이 고정 안 됐으면 항상)
        await msg.pin(reason=_REASON)
        result.updated.append("안내글 고정")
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


# --- 정리(삭제 후보 확인 후 버튼으로만 삭제) ---

OLD_TEXT_CHANNELS = ("마감-임박", "주간-다이제스트")
OLD_VOICE_CHANNELS = ("일반",)
OLD_BACKLOG_PREFIX = "첫 수집 공고 목록"
BACKLOG_THREAD_KEY = "backlog_thread"
NOT_OPERATOR_MSG = "운영자만 쓸 수 있어요"
NOTHING_TO_CLEAN = "정리할 것이 없어요."
CLEANUP_GATHER_FAILED = "정리 후보를 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요."
_KIND_LABEL = {"channel": "채널", "category": "카테고리", "thread": "스레드"}


@dataclass(frozen=True)
class CleanupItem:
    kind: Literal["channel", "category", "thread"]
    id: int
    label: str


def plan_cleanup(channels: Sequence[tuple[int, str, str, int | None]],
                 categories: Sequence[tuple[int, str, int]],
                 threads: Sequence[tuple[int, str]],
                 backlog_thread_id: int | None) -> list[CleanupItem]:
    """삭제 후보. channels=(id, 종류 text/voice/forum, 이름, 부모 카테고리 id),
    categories=(id, 이름, 자식 수; 지워질 후보 자식은 뺀다), threads=포럼 스레드 (id, 이름). 새 레이아웃 이름과
    `backlog_thread_id`는 후보가 아니다."""
    layout_categories = {c.name for c in SERVER_LAYOUT.categories}
    out: list[CleanupItem] = []
    doomed_children: dict[int, int] = {}  # 카테고리 id -> 같이 지울 자식 수
    for cid, kind, name, parent in channels:
        if (kind == "text" and name in OLD_TEXT_CHANNELS) or (
                kind == "voice" and name in OLD_VOICE_CHANNELS):
            out.append(CleanupItem("channel", cid, f"채널 #{name}" if kind == "text"
                                   else f"음성 채널 {name}"))
            if parent is not None:
                doomed_children[parent] = doomed_children.get(parent, 0) + 1
    for cid, name, children in categories:
        # 자식이 모두 같이 지워질 후보뿐이면 같은 번에 비게 되므로 후보다.
        if children - doomed_children.get(cid, 0) <= 0 and name not in layout_categories:
            out.append(CleanupItem("category", cid, f"빈 카테고리 {name}"))
    for tid, name in threads:
        if name.startswith(OLD_BACKLOG_PREFIX) and tid != backlog_thread_id:
            out.append(CleanupItem("thread", tid, f"스레드 {name} <#{tid}>"))
    return out


def is_operator(member_role_ids: Iterable[int], operator_role_id: int | str | None) -> bool:
    """운영자 판별의 유일한 정의. `operator_role_id`는 kv `role:운영자`의 문자열 값도 받는다."""
    return operator_role_id is not None and int(operator_role_id) in set(member_role_ids)


def cleanup_reply(deleted: int, failed: list[str]) -> str:
    text = f"{deleted}개를 지웠어요"
    if failed:
        text += f" (실패 {len(failed)}개: {', '.join(failed)})"
    return text[:2000]


async def run_cleanup(items: Sequence[CleanupItem], objs: Mapping[tuple[str, int], Any],
                      ) -> tuple[int, list[str]]:
    """`items`에 있는 것만 지운다. 하나가 실패해도 나머지를 계속한다."""
    deleted, failed = 0, []
    for it in items:
        try:
            obj = objs[(it.kind, it.id)]
            await obj.delete(reason="contest-radar /정리")
            deleted += 1
        except Exception:
            logger.exception("정리 삭제 실패: %s %s", it.kind, it.id)
            failed.append(it.label)
    return deleted, failed


class _CleanupView(discord.ui.View):
    def __init__(self, repo: Repo, items: list[CleanupItem],
                 objs: Mapping[tuple[str, int], Any]) -> None:
        super().__init__(timeout=300)
        self.repo, self.items, self.objs = repo, items, objs
        self.used = False
        button: discord.ui.Button = discord.ui.Button(label="삭제", style=discord.ButtonStyle.danger)
        button.callback = self._delete  # type: ignore[method-assign]
        self.add_item(button)

    async def _delete(self, interaction: discord.Interaction) -> None:
        roles = [r.id for r in getattr(interaction.user, "roles", [])]
        if not is_operator(roles, self.repo.kv_get(f"role:{OPERATOR_ROLE}")):
            await interaction.response.send_message(NOT_OPERATOR_MSG, ephemeral=True)
            return
        if self.used:
            await interaction.response.send_message("이미 처리했어요", ephemeral=True)
            return
        self.used = True
        await interaction.response.edit_message(content="지우는 중이에요...", view=None)
        deleted, failed = await run_cleanup(self.items, self.objs)
        await interaction.followup.send(cleanup_reply(deleted, failed), ephemeral=True)


CLEANUP_LIMIT = 2000


def cleanup_prompt(items: Sequence[CleanupItem]) -> tuple[list[CleanupItem], str]:
    """확인 메시지와 그 안에 실제로 보이는 항목. 목록이 메시지 한도를 넘으면 보이는 만큼만
    돌려주고(버튼도 이것만 지운다) 나머지 개수를 알린다."""
    def head(n: int) -> str:
        return f"아래 {n}개를 지울까요? 삭제하면 되돌릴 수 없어요."

    def more(rest: int) -> str:
        return f"\n외 {rest}개는 다음 /정리에서"

    full = "\n".join([head(len(items)), *(f"- {i.label}" for i in items)])
    if len(full) <= CLEANUP_LIMIT:
        return list(items), full
    shown: list[CleanupItem] = []
    lines: list[str] = []
    while len(shown) < len(items):
        line = f"- {items[len(shown)].label}"
        n = len(shown) + 1
        used = len(head(n)) + sum(len(x) + 1 for x in lines) + len(line) + 1
        if used + len(more(len(items) - n)) > CLEANUP_LIMIT:
            break
        shown.append(items[len(shown)])
        lines.append(line)
    text = "\n".join([head(len(shown)), *lines]) + more(len(items) - len(shown))
    return shown, text


def _channel_kind(ch: Any) -> str | None:
    if isinstance(ch, discord.ForumChannel):
        return "forum"
    if isinstance(ch, discord.TextChannel):
        return "text"
    if isinstance(ch, discord.VoiceChannel):
        return "voice"
    return None


async def gather_cleanup(guild: discord.Guild, repo: Repo,
                         ) -> tuple[list[CleanupItem], dict[tuple[str, int], Any]]:
    objs: dict[tuple[str, int], Any] = {}
    channels: list[tuple[int, str, str, int | None]] = []
    for ch in guild.channels:
        kind = _channel_kind(ch)
        if kind:
            channels.append((ch.id, kind, ch.name, ch.category_id))
            objs[("channel", ch.id)] = ch
    categories = []
    for cat in guild.categories:
        categories.append((cat.id, cat.name, len(cat.channels)))
        objs[("category", cat.id)] = cat
    threads: list[tuple[int, str]] = []
    forum_id = repo.kv_get(f"ch:{FORUM_NAME}")
    forum = guild.get_channel(int(forum_id)) if forum_id else None
    if isinstance(forum, discord.ForumChannel):
        found = {t.id: t for t in forum.threads}
        async for t in forum.archived_threads(limit=None):
            found.setdefault(t.id, t)
        for t in found.values():
            threads.append((t.id, t.name))
            objs[("thread", t.id)] = t
    raw = repo.kv_get(BACKLOG_THREAD_KEY)
    items = plan_cleanup(channels, categories, threads, int(raw) if raw else None)
    return items, objs


def make_cleanup_command(repo: Repo) -> app_commands.Command:
    @app_commands.command(name="정리", description="옛 채널·빈 카테고리·옛 목록 스레드를 정리합니다(운영자 전용)")
    @app_commands.guild_only()
    async def cleanup(interaction: discord.Interaction) -> None:
        roles = [r.id for r in getattr(interaction.user, "roles", [])]
        if not is_operator(roles, repo.kv_get(f"role:{OPERATOR_ROLE}")):
            await interaction.response.send_message(NOT_OPERATOR_MSG, ephemeral=True)
            return
        assert interaction.guild is not None
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            items, objs = await gather_cleanup(interaction.guild, repo)
        except Exception:
            logger.exception("/정리 후보 수집 실패")
            await interaction.followup.send(CLEANUP_GATHER_FAILED, ephemeral=True)
            return
        if not items:
            await interaction.followup.send(NOTHING_TO_CLEAN, ephemeral=True)
            return
        shown, text = cleanup_prompt(items)
        await interaction.followup.send(text, view=_CleanupView(repo, shown, objs),
                                        ephemeral=True)

    return cleanup
