from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import NamedTuple

import discord

from contest_radar.core.dates import dday, today_kst
from contest_radar.core.text import truncate
from contest_radar.db import Response
from contest_radar.models import (
    CONFIRMED_LABEL,
    ETC_LABEL,
    EVENT_LABEL,
    FORMAT_TAG_LABELS,
    REGION_LABELS,
    SOON_DAYS,
    SOON_LABEL,
    TAG_COLOR,
    TAG_LABELS,
    Contest,
    Tag,
    effective_deadline,
)

SOURCE_NAMES = {
    "dev_event": "Dev-Event", "devpost": "Devpost", "ctftime": "CTFtime",
    "linkareer": "링커리어", "wevity": "위비티", "thinkgood": "씽굿",
    "contestkorea": "콘테스트코리아", "itchio": "itch.io", "mlh": "MLH",
}
FORMAT_LABELS = {"online": "온라인", "offline": "오프라인", "hybrid": "온·오프라인"}
EMBED_TOTAL = 6000
MSG_LIMIT = 2000
PLACEHOLDER_DIR = Path(__file__).resolve().parent.parent / "assets" / "placeholders"


def placeholder_name(c: Contest) -> str | None:
    """포스터 이미지가 없을 때 쓰는 예시 이미지 파일 이름(있으면 None)."""
    if c.image_url:
        return None
    tags = c.classification.tags if c.classification else []
    return f"{tags[0].value}.png" if tags else "etc.png"


def placeholder_file(name: str) -> discord.File:
    """호출마다 새 객체를 만든다(File은 한 번만 보낼 수 있다)."""
    return discord.File(PLACEHOLDER_DIR / name, filename=name)


def card_files(c: Contest) -> list[discord.File]:
    """카드 게시·편집 때 함께 보낼 첨부(예시 이미지가 필요 없으면 빈 목록)."""
    name = placeholder_name(c)
    return [placeholder_file(name)] if name else []


def _set_thumbnail(embed: discord.Embed, c: Contest) -> None:
    name = placeholder_name(c)
    embed.set_thumbnail(url=c.image_url if name is None else f"attachment://{name}")


def _fmt_date(d: date | None) -> str:
    return d.strftime("%m.%d") if d else "-"


def _event_text(c: Contest) -> str:
    cl = c.classification
    start = c.event_start or (cl.event_date if cl else None)
    if start is None:
        return "-"
    if c.event_end and c.event_end != start:
        return f"{_fmt_date(start)} ~ {_fmt_date(c.event_end)}"
    return _fmt_date(start)


def _is_event(c: Contest) -> bool:
    return c.classification is not None and c.classification.kind == "event"


def _prize(c: Contest) -> str | None:
    return (c.classification.prize if c.classification else None) or c.prize_text


def _place(c: Contest) -> str | None:
    """장소가 있으면 장소, 없으면 진행 방식 라벨."""
    cl = c.classification
    return c.location or (FORMAT_LABELS.get(cl.format) if cl and cl.format else None)


def _build(c: Contest, responses: list[Response], today: date, channel_id: int | None,
           desc_limit: int, field_limit: int) -> discord.Embed:
    cl = c.classification
    tags = cl.tags if cl else []
    deadline = effective_deadline(c)
    labels = " · ".join(TAG_LABELS[t] for t in tags) or ETC_LABEL
    event = _is_event(c)
    head_parts = ([f"🎤 {EVENT_LABEL}"] if event else []) + [labels, dday(deadline, today)]
    desc = " · ".join(p for p in head_parts if p)
    color = TAG_COLOR[tags[0]] if tags else discord.Color.default().value
    embed = discord.Embed(
        title=truncate(c.title, 256), url=c.source_url,
        description=truncate(desc, desc_limit), color=color,
    )
    region = REGION_LABELS.get(c.region, c.region)
    embed.set_author(name=truncate(f"{SOURCE_NAMES.get(c.source, c.source)} · {region}", 256))

    def val(s: str | None) -> str:
        return truncate(s, field_limit) or "-"

    # 값이 있는 칸만, 이 순서로 보여 준다(빈 칸 '-'는 읽는 데 방해만 된다).
    event_text = _event_text(c)
    fields = [
        ("접수 마감", _fmt_date(deadline) if deadline else None),
        ("행사일" if event else "대회일", event_text if event_text != "-" else None),
        ("상금", _prize(c)),
        ("장소", _place(c)),
        ("주최", c.organizer),
        ("인기", c.popularity),
    ]
    for name, value in fields:
        if value:
            embed.add_field(name=name, value=val(value), inline=True)
    _set_thumbnail(embed, c)

    joined = [r for r in responses if r.choice == "join"]
    lines = [f"<@{r.user_id}> ({r.role})" if r.role else f"<@{r.user_id}>" for r in joined]
    embed.add_field(
        name=f"참여 희망 ({len(joined)}명)",
        value=truncate("\n".join(lines), field_limit) or "아직 없음",
        inline=False,
    )
    if channel_id is not None:
        embed.add_field(name="확정", value=f"프로젝트 채널 <#{channel_id}>", inline=False)
    embed.set_footer(text=f"#{c.id} · {SOURCE_NAMES.get(c.source, c.source)}")
    return embed


def build_contest_embed(c: Contest, responses: list[Response], today: date,
                        project_channel_id: int | None = None) -> discord.Embed:
    desc_limit, field_limit = 4096, 1024
    embed = _build(c, responses, today, project_channel_id, desc_limit, field_limit)
    # 전체 6000자 초과 시 설명 -> 필드 값 순으로 줄인다.
    excess = len(embed) - EMBED_TOTAL
    if excess > 0:
        desc_limit = max(1, len(embed.description or "") - excess - 1)
        embed = _build(c, responses, today, project_channel_id, desc_limit, field_limit)
    while len(embed) > EMBED_TOTAL and field_limit > 16:
        field_limit = max(16, field_limit - max(1, (len(embed) - EMBED_TOTAL) // 4 + 1))
        embed = _build(c, responses, today, project_channel_id, desc_limit, field_limit)
    return embed


def forum_tag_names(c: Contest, today: date) -> list[str]:
    """상태 -> 행사 -> 분야(없으면 기타) -> 방식 -> 지역 순, 앞에서 5개."""
    names: list[str] = []
    if c.status == "confirmed":
        names.append(CONFIRMED_LABEL)
    elif c.status == "posted":
        deadline = effective_deadline(c)
        if deadline is not None and 0 <= (deadline - today).days <= SOON_DAYS:
            names.append(SOON_LABEL)
    if _is_event(c):
        names.append(EVENT_LABEL)
    cl = c.classification
    fields = [TAG_LABELS[t] for t in (cl.tags if cl else [])]
    names.extend(fields or [ETC_LABEL])
    if cl and cl.format in FORMAT_TAG_LABELS:
        names.append(FORMAT_TAG_LABELS[cl.format])
    names.append(REGION_LABELS.get(c.region, c.region))
    return names[:5]


def thread_title(c: Contest) -> str:
    prefix = f"[{dday(effective_deadline(c), today_kst())}] "
    return prefix + truncate(c.title, 100 - len(prefix))


def _backlog_order(c: Contest) -> tuple[date, int]:
    """마감 가까운 순, 같으면 id 순. 백로그에는 마감이 있는 공고만 들어온다."""
    return (effective_deadline(c) or date.max, c.id)


def chunk_text(lines: list[str], header: str = "") -> list[str]:
    out: list[str] = []
    cur = header
    for line in lines:
        if cur and len(cur) + 1 + len(line) > MSG_LIMIT:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


class BacklogPost(NamedTuple):
    content: str | None
    embeds: list[discord.Embed]
    fallback: str | None = None  # 임베드가 거절될 때 대신 보내는 한 줄 텍스트 형식
    files: tuple[str, ...] = ()  # 이 글의 카드들이 쓰는 예시 이미지 이름(중복 없음, 등장 순서)


CARDS_PER_POST = 10
BACKLOG_HEADER = "관심 있는 공고는 `/공모전 게시 <id>`로 카드를 올릴 수 있어요."


def build_poster_card(c: Contest, today: date) -> discord.Embed:
    cl = c.classification
    tags = cl.tags if cl else []
    color = TAG_COLOR[tags[0]] if tags else discord.Color.default().value
    parts = [f"마감 {dday(effective_deadline(c), today)}"]
    prize = _prize(c)
    if prize:
        parts.append(f"상금 {truncate(prize, 100)}")
    if c.popularity:
        parts.append(truncate(c.popularity, 60))
    if c.location:
        parts.append(truncate(c.location, 60))
    embed = discord.Embed(
        title=truncate(c.title, 256), url=c.source_url,
        description=" · ".join(parts), color=color,
    )
    source = SOURCE_NAMES.get(c.source, c.source)
    embed.set_author(name=truncate(f"{TAG_LABELS[tags[0]]} · {source}" if tags else source, 256))
    _set_thumbnail(embed, c)
    embed.set_footer(text=f"#{c.id} · /공모전 게시 {c.id}")
    return embed


def _list_line(c: Contest, today: date) -> str:
    tags = c.classification.tags if c.classification else []
    tag = TAG_LABELS[tags[0]] if tags else "-"
    return (f"`#{c.id}` [{tag}] {truncate(c.title, 80)} · "
            f"마감 {dday(effective_deadline(c), today)}")


def build_backlog_posts(contests: list[Contest], today: date, min_days: int) -> list[BacklogPost]:
    keep = [c for c in contests
            if (d := effective_deadline(c)) is not None and (d - today).days >= min_days]
    keep.sort(key=_backlog_order)
    if not keep:
        return [BacklogPost(BACKLOG_HEADER, [])]
    # 모든 공고를 카드로. 글당 10장·합계 6000자를 넘으면 새 글로 나눈다.
    groups: list[tuple[list[discord.Embed], list[str], list[str]]] = []
    cur: tuple[list[discord.Embed], list[str], list[str]] = ([], [], [])
    total = 0
    for c in keep:
        card = build_poster_card(c, today)
        if cur[0] and (len(cur[0]) >= CARDS_PER_POST or total + len(card) > EMBED_TOTAL):
            groups.append(cur)
            cur, total = ([], [], []), 0
        cur[0].append(card)
        cur[1].append(_list_line(c, today))
        if (name := placeholder_name(c)) and name not in cur[2]:
            cur[2].append(name)
        total += len(card)
    groups.append(cur)
    return [BacklogPost(BACKLOG_HEADER if i == 0 else None, embeds,
                        truncate("\n".join(([BACKLOG_HEADER] if i == 0 else []) + ls), MSG_LIMIT),
                        tuple(names))
            for i, (embeds, ls, names) in enumerate(groups)]


def build_mention_batches(contests: list[Contest], role_ids: dict[Tag, int]) -> list[str]:
    """분야 태그마다 그 역할을 멘션한다. 태그가 없는 공고(기타)는 멘션하지 않는다."""
    out: list[str] = []
    for tag in Tag:
        role = role_ids.get(tag)
        if role is None:
            continue
        titles = [
            truncate(c.title, 100) for c in contests
            if c.classification and tag in c.classification.tags
        ]
        i = 0
        while i < len(titles):
            # 2000자 안에 들어가는 만큼 한 메시지에 담는다.
            j = i
            while j < len(titles):
                msg = f"<@&{role}> 새 공고 {j - i + 1}건: " + ", ".join(titles[i:j + 1])
                if len(msg) > MSG_LIMIT and j > i:
                    break
                j += 1
            out.append(f"<@&{role}> 새 공고 {j - i}건: " + ", ".join(titles[i:j]))
            i = j
    return out


_CHANGE_LABELS = {"deadline": "마감", "event_start": "대회일", "prize_text": "상금"}


def _fmt_val(v) -> str:
    if v is None:
        return "-"
    return _fmt_date(v) if isinstance(v, date) else str(v)


def build_change_note(changes: dict[str, tuple]) -> str:
    parts = []
    for key, (old, new) in changes.items():
        label = _CHANGE_LABELS.get(key, key)
        verb = "변경"
        if key == "deadline" and isinstance(old, date) and isinstance(new, date) and new > old:
            verb = "연장"
        parts.append(f"{label} {verb} {_fmt_val(old)} → {_fmt_val(new)}")
    return ", ".join(parts)
