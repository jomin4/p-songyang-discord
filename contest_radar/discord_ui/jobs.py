"""예약 작업: 마감 리마인드(매일 09:05), 주간 다이제스트(월요일 09:00), 사용량 보고(월요일 09:10),
공고 변경 반영."""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from contest_radar.core.dates import KST, dday, today_kst
from contest_radar.core.text import truncate
from contest_radar.discord_ui.cards import (
    MSG_LIMIT,
    build_change_note,
    build_contest_embed,
    card_files,
    chunk_text,
    thread_title,
)
from contest_radar.discord_ui.projects import refresh_schedule_board, schedule_items
from contest_radar.discord_ui.schedule import ProjectDates, build_event_specs
from contest_radar.models import SOON_DAYS, Contest, effective_deadline

logger = logging.getLogger(__name__)

CH_LOG = "봇-로그"
CH_REMIND = "알림"
CH_DIGEST = "알림"
QUIET_WEEK = "이번 주는 조용하네요"
_WEEKDAYS = "월화수목금토일"


def thread_link(guild_id: int, thread_id: int) -> str:
    return f"https://discord.com/channels/{guild_id}/{thread_id}"


def build_reminder(c: Contest, days: int, joiner_ids: list[int], link: str = "") -> str:
    mentions = " ".join(f"<@{u}>" for u in joiner_ids)
    label = "D-DAY" if days == 0 else f"D-{days}"
    msg = f"⏰ {label} · {truncate(c.title, 100)} — {mentions} 아직 확정 전이에요."
    return f"{msg} 카드: {link}" if link else msg


def build_digest(deadlines_this_week: list[Contest],
                 schedule_items: list[tuple[date, str, list[int]]], today: date,
                 join_counts: dict[int, int] | None = None) -> str:
    """이번 주(월~일) 마감 공고와 진행 중 프로젝트 일정. 멘션은 보여 주기만 하고 알림은 가지 않는다."""
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    counts = join_counts or {}
    due = sorted((c for c in deadlines_this_week
                  if (d := effective_deadline(c)) and monday <= d <= sunday),
                 key=lambda c: (effective_deadline(c), c.id))
    items = sorted((it for it in schedule_items if monday <= it[0] <= sunday),
                   key=lambda it: (it[0], it[1]))
    if not due and not items:
        return QUIET_WEEK
    lines = [f"📅 이번 주 ({monday:%m.%d} ~ {sunday:%m.%d})"]
    if due:
        lines.append("**마감 공고**")
        lines += [f"- {dday(effective_deadline(c), today)} · {truncate(c.title, 80)}"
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
    for c, days, kind in bot.repo.reminder_candidates(today):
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
        bot.repo.mark_reminder(c.id, kind)


async def run_status_tags(bot: Any, today: date) -> None:
    """마감이 임박한 게시 공고의 스레드 태그에 `마감임박`을 반영한다. 한 건 실패가 다른 건을 막지 않는다."""
    for c in bot.repo.contests_with_status("posted"):
        d = effective_deadline(c)
        if c.forum_thread_id is None or d is None or not 0 <= (d - today).days <= SOON_DAYS:
            continue
        try:
            await bot.sync_thread_tags(c.id)
        except Exception as e:
            logger.exception("상태 태그 반영 실패: %s", c.id)
            await bot.log(f"공고 #{c.id} 상태 태그 반영 실패: {e!r}")


async def refresh_board_daily(bot: Any) -> None:
    """`#일정` 보드는 이번 달·다음 달만 보여 주므로 달이 바뀌면 다시 그려야 한다. 매일 갱신한다."""
    try:
        await refresh_schedule_board(bot)
    except Exception as e:  # 보드 실패가 예약 작업을 죽이지 않게 기록만 한다
        logger.exception("#일정 보드 갱신 실패")
        await bot.log(f"#일정 보드 갱신 실패: {e!r}")


def build_usage_report(input_tokens: int, output_tokens: int) -> str:
    """요금은 계산하지 않는다(단가가 바뀔 수 있다)."""
    return f"지난 7일 LLM 사용량: 입력 {input_tokens} / 출력 {output_tokens} 토큰"


async def run_usage_report(bot: Any, now: datetime) -> None:
    used_in, used_out = bot.repo.llm_usage_since(now - timedelta(days=7))
    await bot.send_to_channel(CH_LOG, build_usage_report(used_in, used_out))


# --- 공고 변경 반영 ---
_CARD_STATUSES = ("posted", "confirmed", "closed")
_DATE_KEYS = ("deadline", "event_start")
_EVENT_PREFIX = {"deadline": "[접수 마감]", "event_start": "[대회]"}
_EVENTS_KEY = "_events_done"  # projects.py가 기록하는 이벤트 이름 목록(event_ids와 같은 순서)


def _now() -> datetime:
    return datetime.now(KST)


async def _update_card(bot: Any, c: Contest, project_channel_id: int | None,
                       changes: dict[str, tuple]) -> None:
    """스레드 제목과 카드 수정. 꾸미기 단계라 서로, 그리고 이후 단계와 독립적으로 실패를 삼킨다."""
    from contest_radar.discord_ui.views import contest_view  # views가 projects를 쓴다
    if c.forum_thread_id is None or c.card_message_id is None:
        return
    old = replace(c, deadline=changes["deadline"][0]) if "deadline" in changes else c
    title = thread_title(c)
    if title != thread_title(old):
        try:
            await bot.rename_thread(c.forum_thread_id, title)
        except Exception as e:
            logger.exception("스레드 제목 수정 실패: %s", c.id)
            await bot.log(f"공고 #{c.id} 스레드 제목 수정 실패: {e!r}")
    embed = build_contest_embed(c, bot.repo.responses(c.id), today_kst(),
                                project_channel_id=project_channel_id)
    try:
        await bot.edit_card(c.forum_thread_id, c.card_message_id, embed=embed,
                            view=contest_view(c.id, locked=c.status != "posted"),
                            attachments=card_files(c) or None)
    except Exception as e:
        logger.exception("카드 수정 실패: %s", c.id)
        await bot.log(f"공고 #{c.id} 카드 수정 실패: {e!r}")


async def _move_events(bot: Any, c: Contest, changes: dict[str, tuple]) -> None:
    """확정된 공고의 서버 이벤트 시간과 projects.dates를 고치고 `#일정` 보드를 갱신한다."""
    repo = bot.repo
    p = repo.get_project(c.id)
    if p is None:
        return
    new = {k: changes[k][1] for k in _DATE_KEYS
           if k in changes and isinstance(changes[k][1], date)}
    if not new:
        return
    dates = {**p.dates, **{k: v.isoformat() for k, v in new.items()}}
    d = ProjectDates.from_json(dates)
    if d.event_start and d.event_end and d.event_end < d.event_start:
        d.event_end = d.event_start  # 대회 시작이 종료보다 늦어지면 하루짜리로 둔다
        dates["event_end"] = d.event_end.isoformat()
    repo.update_project(c.id, dates=dates)

    names: list[str] = list(p.dates.get(_EVENTS_KEY, []))
    if len(names) != len(p.event_ids):
        await bot.log(f"공고 #{c.id} 이벤트 기록이 맞지 않아 서버 이벤트는 고치지 못했어요")
    else:
        specs = build_event_specs(c.title, d, _now())
        for key in new:
            prefix = _EVENT_PREFIX[key]
            idx = next((i for i, n in enumerate(names) if n.startswith(prefix)), None)
            spec = next((s for s in specs if s.name.startswith(prefix)), None)
            if idx is None or spec is None:
                await bot.log(f"공고 #{c.id} {prefix} 이벤트를 고치지 않았어요"
                              "(없거나 새 시작 시간이 이미 지났어요)")
                continue
            try:
                await bot.edit_event(p.event_ids[idx], spec)
            except Exception as e:  # 이벤트 하나가 막혀도 나머지는 고친다
                logger.exception("이벤트 시간 수정 실패: %s", p.event_ids[idx])
                await bot.log(f"공고 #{c.id} 이벤트({p.event_ids[idx]}) 시간 수정 실패: {e!r}")
    await refresh_schedule_board(bot)


async def apply_updates(bot: Any, updated: list[tuple[int, dict[str, tuple]]]) -> None:
    """마감·대회일·상금 변경을 카드, 스레드 제목, 변경 댓글(멘션 없음), 서버 이벤트에 반영한다.
    공고 하나가 실패해도 기록만 하고 다음으로 넘어간다."""
    for cid, changes in updated:
        try:
            c = bot.repo.get(cid)
            if c.status not in _CARD_STATUSES:
                continue
            p = bot.repo.get_project(cid)
            await _update_card(bot, c, p.channel_id if p else None, changes)
            try:
                await bot.post_thread_note(cid, build_change_note(changes))
            except Exception as e:  # 댓글이 막혀도 이벤트 이동은 계속한다
                logger.exception("변경 댓글 실패: %s", cid)
                await bot.log(f"공고 #{cid} 변경 댓글 실패: {e!r}")
            if c.status == "confirmed" and any(k in changes for k in _DATE_KEYS):
                await _move_events(bot, c, changes)
        except Exception as e:
            logger.exception("공고 변경 반영 실패: %s", cid)
            await bot.log(f"공고 #{cid} 변경 반영 실패: {e!r}")


async def run_digest(bot: Any, today: date) -> None:
    repo = bot.repo
    posted = repo.contests_with_status("posted")
    counts = {c.id: sum(r.choice == "join" for r in repo.responses(c.id)) for c in posted}
    text = build_digest(posted, schedule_items(repo), today, counts)
    for part in chunk_text([truncate(line, MSG_LIMIT) for line in text.splitlines()]):
        await bot.send_to_channel(CH_DIGEST, part)
