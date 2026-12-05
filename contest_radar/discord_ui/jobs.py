"""예약 작업: 마감 리마인드(매일 09:05), 주간 다이제스트(월요일 09:00)."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from contest_radar.core.dates import dday
from contest_radar.core.text import truncate
from contest_radar.discord_ui.cards import MSG_LIMIT, chunk_text
from contest_radar.discord_ui.projects import schedule_items
from contest_radar.models import Contest

logger = logging.getLogger(__name__)

CH_REMIND = "마감-임박"
CH_DIGEST = "주간-다이제스트"
QUIET_WEEK = "이번 주는 조용하네요"
_KIND = {7: "d7", 3: "d3"}
_WEEKDAYS = "월화수목금토일"


def thread_link(guild_id: int, thread_id: int) -> str:
    return f"https://discord.com/channels/{guild_id}/{thread_id}"


def build_reminder(c: Contest, days: int, joiner_ids: list[int], link: str = "") -> str:
    mentions = " ".join(f"<@{u}>" for u in joiner_ids)
    msg = f"⏰ D-{days} · {truncate(c.title, 100)} — {mentions} 아직 확정 전이에요."
    return f"{msg} 카드: {link}" if link else msg


def build_digest(deadlines_this_week: list[Contest],
                 schedule_items: list[tuple[date, str, list[int]]], today: date,
                 join_counts: dict[int, int] | None = None) -> str:
    """이번 주(월~일) 마감 공고와 진행 중 프로젝트 일정. 멘션은 보여 주기만 하고 알림은 가지 않는다."""
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    counts = join_counts or {}
    due = sorted((c for c in deadlines_this_week
                  if c.deadline and monday <= c.deadline <= sunday),
                 key=lambda c: (c.deadline, c.id))
    items = sorted((it for it in schedule_items if monday <= it[0] <= sunday),
                   key=lambda it: (it[0], it[1]))
    if not due and not items:
        return QUIET_WEEK
    lines = [f"📅 이번 주 ({monday:%m.%d} ~ {sunday:%m.%d})"]
    if due:
        lines.append("**마감 공고**")
        lines += [f"- {dday(c.deadline, today)} · {truncate(c.title, 80)}"
                  f" · 참여 희망 {counts.get(c.id, 0)}명" for c in due]
    if items:
        lines.append("**진행 중 프로젝트 일정**")
        for day, label, members in items:
            line = f"- {day:%m.%d} ({_WEEKDAYS[day.weekday()]}) {label}"
            if members:
                line += " — " + " ".join(f"<@{m}>" for m in members)
            lines.append(line)
    return "\n".join(lines)


async def run_reminders(bot: Any, today: date) -> None:
    for c, days in bot.repo.reminder_candidates(today):
        joiners = [r.user_id for r in bot.repo.responses(c.id) if r.choice == "join"]
        if not joiners or c.forum_thread_id is None:
            continue
        link = thread_link(bot.settings.guild_id, c.forum_thread_id)
        parts = chunk_text([build_reminder(c, days, joiners, link)])
        try:
            for part in parts:
                await bot.send_to_channel(CH_REMIND, part, ping_users=True)
        except Exception as e:  # 한 건 실패가 다른 리마인드를 막지 않는다. 표시 안 했으니 다음에 재시도.
            logger.exception("리마인드 전송 실패: %s", c.id)
            await bot.log(f"리마인드 #{c.id} 전송 실패: {e!r}")
            continue
        bot.repo.mark_reminder(c.id, _KIND[days])


async def run_digest(bot: Any, today: date) -> None:
    repo = bot.repo
    posted = repo.contests_with_status("posted")
    counts = {c.id: sum(r.choice == "join" for r in repo.responses(c.id)) for c in posted}
    text = build_digest(posted, schedule_items(repo), today, counts)
    for part in chunk_text([truncate(line, MSG_LIMIT) for line in text.splitlines()]):
        await bot.send_to_channel(CH_DIGEST, part)
