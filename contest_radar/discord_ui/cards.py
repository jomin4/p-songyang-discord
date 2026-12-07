from __future__ import annotations

from datetime import date
from typing import NamedTuple

import discord

from contest_radar.core.dates import dday, today_kst
from contest_radar.core.text import truncate
from contest_radar.db import Response
from contest_radar.models import (
    CONFIRMED_LABEL,
    ETC_LABEL,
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


def _build(c: Contest, responses: list[Response], today: date, channel_id: int | None,
           desc_limit: int, field_limit: int) -> discord.Embed:
    cl = c.classification
    tags = cl.tags if cl else []
    deadline = effective_deadline(c)
    labels = " · ".join(TAG_LABELS[t] for t in tags)
    head = " · ".join(p for p in (labels, dday(deadline, today)) if p)
    summary = "\n".join(f"• {s}" for s in (cl.summary if cl else []))
    desc = f"{head}\n\n{summary}" if summary else head
    color = TAG_COLOR[tags[0]] if tags else discord.Color.default().value
    embed = discord.Embed(
        title=truncate(c.title, 256), url=c.source_url,
        description=truncate(desc, desc_limit), color=color,
    )
    region = REGION_LABELS.get(c.region, c.region)
    embed.set_author(name=truncate(f"{SOURCE_NAMES.get(c.source, c.source)} · {region}", 256))

    def val(s: str | None) -> str:
        return truncate(s, field_limit) or "-"

    fields = [
        ("접수 마감", _fmt_date(deadline)),
        ("대회일", _event_text(c)),
        ("총 상금", val((cl.prize if cl else None) or c.prize_text)),
        ("팀 구성", val(cl.team_size if cl else None)),
        ("참가 대상", val(cl.eligibility if cl else None)),
        ("방식", FORMAT_LABELS.get(cl.format, "-") if cl and cl.format else "-"),
    ]
    for name, value in fields:
        embed.add_field(name=name, value=value, inline=True)
    if c.popularity:
        embed.add_field(name="인기", value=val(c.popularity), inline=True)
    if c.location:
        embed.add_field(name="장소", value=val(c.location), inline=True)
    if c.image_url:
        embed.set_thumbnail(url=c.image_url)

    joined = [r for r in responses if r.choice == "join"]
    lines = [f"<@{r.user_id}> ({r.role})" if r.role else f"<@{r.user_id}>" for r in joined]
    embed.add_field(
        name=f"참여 희망 ({len(joined)}명)",
        value=truncate("\n".join(lines), field_limit) or "아직 없음",
        inline=False,
    )
    if channel_id is not None:
        embed.add_field(name="확정", value=f"프로젝트 채널 <#{channel_id}>", inline=False)
    if cl:
        embed.set_footer(text=truncate(f"AI 적합도 {cl.fit_score} · {cl.reason}", 2048))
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
    """상태 -> 분야(없으면 기타) -> 방식 -> 지역 순, 앞에서 5개."""
    names: list[str] = []
    if c.status == "confirmed":
        names.append(CONFIRMED_LABEL)
    elif c.status == "posted":
        deadline = effective_deadline(c)
        if deadline is not None and 0 <= (deadline - today).days <= SOON_DAYS:
            names.append(SOON_LABEL)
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


def _fit(c: Contest) -> int:
    return c.classification.fit_score if c.classification else 0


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


CARDS_PER_POST = 10
CARD_LIMIT = 20
BACKLOG_HEADER = "관심 있는 공고는 `/공모전 게시 <id>`로 카드를 올릴 수 있어요."


def build_poster_card(c: Contest, today: date) -> discord.Embed:
    cl = c.classification
    tags = cl.tags if cl else []
    color = TAG_COLOR[tags[0]] if tags else discord.Color.default().value
    parts = [f"마감 {dday(effective_deadline(c), today)}"]
    prize = (cl.prize if cl else None) or c.prize_text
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
    if c.image_url:
        embed.set_thumbnail(url=c.image_url)
    embed.set_footer(text=f"적합도 {_fit(c)} · #{c.id} · /공모전 게시 {c.id}")
    return embed


def _list_line(c: Contest, today: date) -> str:
    tags = c.classification.tags if c.classification else []
    tag = TAG_LABELS[tags[0]] if tags else "-"
    return (f"`#{c.id}` [{tag}] {truncate(c.title, 80)} · "
            f"마감 {dday(effective_deadline(c), today)} · 적합도 {_fit(c)}")


def build_backlog_posts(contests: list[Contest], today: date, min_days: int) -> list[BacklogPost]:
    keep = [c for c in contests
            if (d := effective_deadline(c)) is not None and (d - today).days >= min_days]
    keep.sort(key=_fit, reverse=True)
    if not keep:
        return [BacklogPost(BACKLOG_HEADER, [])]
    groups: list[list[discord.Embed]] = []
    lines: list[list[str]] = []
    cur: list[discord.Embed] = []
    cur_lines: list[str] = []
    total = 0
    for c in keep[:CARD_LIMIT]:
        card = build_poster_card(c, today)
        if cur and (len(cur) >= CARDS_PER_POST or total + len(card) > EMBED_TOTAL):
            groups.append(cur)
            lines.append(cur_lines)
            cur, cur_lines, total = [], [], 0
        cur.append(card)
        cur_lines.append(_list_line(c, today))
        total += len(card)
    groups.append(cur)
    lines.append(cur_lines)
    posts = [BacklogPost(BACKLOG_HEADER if i == 0 else None, g,
                         truncate("\n".join(([BACKLOG_HEADER] if i == 0 else []) + ls), MSG_LIMIT))
             for i, (g, ls) in enumerate(zip(groups, lines))]
    rest = [_list_line(c, today) for c in keep[CARD_LIMIT:]]
    posts += [BacklogPost(text, []) for text in chunk_text(rest)]
    return posts


def build_mention_batches(contests: list[Contest], role_ids: dict[Tag, int], min_fit: int) -> list[str]:
    out: list[str] = []
    for tag in Tag:
        role = role_ids.get(tag)
        if role is None:
            continue
        titles = [
            truncate(c.title, 100) for c in contests
            if c.classification and tag in c.classification.tags and c.classification.fit_score >= min_fit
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
