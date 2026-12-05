from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from datetime import date
from typing import Any

import discord
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from discord import app_commands
from discord.ext import commands

from contest_radar.collectors.base import Collector
from contest_radar.config import Settings
from contest_radar.core.dates import KST, today_kst
from contest_radar.core.text import truncate
from contest_radar.db import Repo
from contest_radar.discord_ui.cards import (
    SOURCE_NAMES,
    MSG_LIMIT,
    chunk_text,  # 줄 단위 2000자 묶기(카드 모듈과 같은 규칙)
    build_backlog_message,
    build_change_note,
    build_contest_embed,
    build_mention_batches,
    forum_tag_names,
    thread_title,
)
from contest_radar.discord_ui.jobs import run_digest, run_reminders
from contest_radar.discord_ui.project_cmds import make_project_group, make_team_group
from contest_radar.discord_ui.projects import DiscordProjectOps
from contest_radar.discord_ui.setup_cmd import FORUM_NAME, OPERATOR_ROLE, make_setup_command
from contest_radar.discord_ui.views import ContestButton, contest_view, is_operator
from contest_radar.models import TAG_ROLE, Contest, Tag
from contest_radar.pipeline.classify import Classifier
from contest_radar.pipeline.runner import RunResult, run_collection

logger = logging.getLogger(__name__)

CH_LOG = "봇-로그"
CH_ALERT = "새-공고-알림"
CH_EXCLUDED = "제외된-공고"

COLLECT_HOURS = (9, 13, 18, 22)
REMINDER_CRON = {"hour": 9, "minute": 5}                      # 마감 리마인드
DIGEST_CRON = {"day_of_week": "mon", "hour": 9, "minute": 0}  # 주간 다이제스트
USAGE_REPORT_CRON = {"day_of_week": "mon", "hour": 9, "minute": 10}  # Task 15: 토큰 사용량 보고

_NO_MENTIONS = discord.AllowedMentions.none()
_ROLE_MENTIONS = discord.AllowedMentions(everyone=False, users=False, roles=True)
_USER_MENTIONS = discord.AllowedMentions(everyone=False, users=True, roles=False)


# --- 순수 함수: 무엇을 어느 채널에 보낼지 ---
def excluded_line(c: Contest) -> str:
    parts = [truncate(c.title, 100), SOURCE_NAMES.get(c.source, c.source)]
    if c.classification is not None:
        parts.append(truncate(c.classification.reason, 300))
    return " · ".join(parts)


def summary_line(r: RunResult) -> str:
    head = (f"수집 완료 · 가져옴 {sum(r.fetched.values())} · 신규 {len(r.new_posts)}"
            f" · 제외 {len(r.excluded)} · 오류 {len(r.errors)}")
    if r.first_run:
        head += " (첫 수집)"
    return "\n".join([head, *(f"- {name}: {msg}" for name, msg in r.errors.items())])


def failing_alert(failing: list[str], operator_role_id: str | None) -> str | None:
    if not failing:
        return None
    msg = f"수집처 3회 연속 실패: {', '.join(failing)}"
    return f"<@&{operator_role_id}> {msg}" if operator_role_id else msg


def backlog_title(today: date) -> str:
    return f"첫 수집 공고 목록 ({today.isoformat()})"


def role_ids_from_kv(repo: Repo) -> dict[Tag, int]:
    out: dict[Tag, int] = {}
    for tag, role in TAG_ROLE.items():
        v = repo.kv_get(f"role:{role}")
        if v:
            out[tag] = int(v)
    return out


def forum_tag_ids(names: Iterable[str], repo: Repo) -> list[int]:
    return [int(v) for n in names if (v := repo.kv_get(f"forumtag:{n}"))]


def register_jobs(scheduler: AsyncIOScheduler, collect: Callable[[], Awaitable[None]],
                  remind: Callable[[], Awaitable[None]],
                  digest: Callable[[], Awaitable[None]]) -> None:
    for h in COLLECT_HOURS:
        scheduler.add_job(collect, CronTrigger(hour=h, minute=0, timezone=KST),
                          id=f"collect_{h:02d}", replace_existing=True)
    scheduler.add_job(remind, CronTrigger(**REMINDER_CRON, timezone=KST),
                      id="reminder", replace_existing=True)
    scheduler.add_job(digest, CronTrigger(**DIGEST_CRON, timezone=KST),
                      id="digest", replace_existing=True)
    # Task 15: usage report(USAGE_REPORT_CRON, id="usage_report")


# --- 봇 ---
class RadarBot(DiscordProjectOps, commands.Bot):
    """`DiscordProjectOps`로 확정 흐름(projects.confirm_project)의 디스코드 어댑터 역할도 한다."""

    def __init__(self, settings: Settings, repo: Repo, collectors: list[Collector],
                 classifier: Classifier) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         help_command=None)
        self.settings = settings
        self.repo = repo
        self.collectors = collectors
        self.classifier = classifier
        self.scheduler = AsyncIOScheduler(timezone=KST)
        self.run_lock = asyncio.Lock()

    async def setup_hook(self) -> None:
        self.add_dynamic_items(ContestButton)
        guild = discord.Object(id=self.settings.guild_id)
        self.tree.add_command(make_setup_command(self.repo), guild=guild)
        self.tree.add_command(self._collect_group(), guild=guild)
        self.tree.add_command(make_team_group(self), guild=guild)
        self.tree.add_command(make_project_group(self), guild=guild)
        self.tree.on_error = self._on_app_command_error
        await self.tree.sync(guild=guild)
        register_jobs(self.scheduler, self.run_and_publish, self.remind, self.digest)
        self.scheduler.start()

    async def close(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        await super().close()

    def _collect_group(self) -> app_commands.Group:
        group = app_commands.Group(name="수집", description="공고 수집", guild_only=True)

        @group.command(name="지금", description="지금 바로 수집하고 게시합니다(운영자 전용)")
        async def collect_now(interaction: discord.Interaction) -> None:
            roles = [r.id for r in getattr(interaction.user, "roles", [])]
            if not is_operator(roles, self.repo.kv_get(f"role:{OPERATOR_ROLE}")):
                await interaction.response.send_message("운영자만 쓸 수 있어요", ephemeral=True)
                return
            if self.run_lock.locked():
                await interaction.response.send_message("이미 수집 중이에요", ephemeral=True)
                return
            await interaction.response.send_message("수집을 시작했어요. 결과는 #봇-로그에 남겨요.",
                                                    ephemeral=True)
            await self.run_and_publish()

        return group

    async def _on_app_command_error(self, interaction: discord.Interaction,
                                    error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            msg = "서버 관리자만 쓸 수 있어요"
        else:
            logger.exception("명령 처리 실패", exc_info=error)
            await self.log(f"명령 처리 실패: {error}")
            msg = "처리 중 오류가 났어요. #봇-로그를 확인해 주세요"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    async def _channel(self, name: str) -> Any:
        raw = self.repo.kv_get(f"ch:{name}")
        if raw is None:
            raise RuntimeError(f"#{name} 채널 ID가 없어요. /설치를 먼저 실행해 주세요")
        cid = int(raw)
        return self.get_channel(cid) or await self.fetch_channel(cid)

    async def log(self, msg: str, *,
                  allowed_mentions: discord.AllowedMentions = _NO_MENTIONS) -> None:
        logger.info(msg)
        try:
            ch = await self._channel(CH_LOG)
            for part in chunk_text([truncate(line, MSG_LIMIT) for line in msg.splitlines()]):
                await ch.send(part, allowed_mentions=allowed_mentions)
        except Exception:  # 로그 채널 문제로 수집이 멈추지 않게 한다
            logger.exception("#봇-로그 전송 실패")

    async def send_to_channel(self, name: str, content: str, *, ping_users: bool = False) -> None:
        ch = await self._channel(name)
        await ch.send(content, allowed_mentions=_USER_MENTIONS if ping_users else _NO_MENTIONS)

    async def remind(self) -> None:
        try:
            await run_reminders(self, today_kst())
        except Exception as e:  # 예약 작업이 조용히 죽지 않게 남긴다
            logger.exception("리마인드 실행 실패")
            await self.log(f"리마인드 실행 실패: {e!r}")

    async def digest(self) -> None:
        try:
            await run_digest(self, today_kst())
        except Exception as e:
            logger.exception("주간 다이제스트 실행 실패")
            await self.log(f"주간 다이제스트 실행 실패: {e!r}")

    async def post_contest(self, contest_id: int) -> None:
        c = self.repo.get(contest_id)
        forum: discord.ForumChannel = await self._channel(FORUM_NAME)
        wanted = set(forum_tag_ids(forum_tag_names(c), self.repo))
        tags = [t for t in forum.available_tags if t.id in wanted]
        embed = build_contest_embed(c, self.repo.responses(contest_id), today_kst())
        posted = await forum.create_thread(name=thread_title(c), embed=embed,
                                           view=contest_view(contest_id), applied_tags=tags,
                                           allowed_mentions=_NO_MENTIONS)
        self.repo.set_post(contest_id, posted.thread.id, posted.message.id)
        self.repo.set_status(contest_id, "posted")

    async def on_contest_updates(self, updated: list[tuple[int, dict[str, tuple]]]) -> None:
        # Task 15가 카드 수정 + 스레드 변경 댓글로 바꾼다.
        for cid, changes in updated:
            await self.log(f"공고 #{cid} 변경: {build_change_note(changes)}")

    async def run_and_publish(self) -> None:
        async with self.run_lock:
            try:
                await self._run_and_publish()
            except Exception as e:  # 예약 작업이 조용히 죽지 않게 남긴다
                logger.exception("수집 실행 실패")
                await self.log(f"수집 실행 실패: {e!r}")

    async def _run_and_publish(self) -> None:
        today = today_kst()
        result = await run_collection(self.repo, self.collectors, self.classifier,
                                      self.settings, today)
        if result.first_run:
            if not self.repo.is_first_run():  # 첫 수집이 실제로 끝났을 때만 목록을 올린다
                await self._post_backlog(today)
        else:
            await self._post_new(result.new_posts)
        await self._post_excluded(result.excluded)
        if result.updated:
            await self.on_contest_updates(result.updated)
        await self.log(summary_line(result))
        alert = failing_alert(result.failing_sources,
                              self.repo.kv_get(f"role:{OPERATOR_ROLE}"))
        if alert:
            await self.log(alert, allowed_mentions=_ROLE_MENTIONS)

    async def _post_backlog(self, today: date) -> None:
        chunks = build_backlog_message(self.repo.contests_with_status("stored"), today,
                                       self.settings.backlog_min_days)
        forum: discord.ForumChannel = await self._channel(FORUM_NAME)
        posted = await forum.create_thread(name=backlog_title(today), content=chunks[0],
                                           allowed_mentions=_NO_MENTIONS)
        for chunk in chunks[1:]:
            await posted.thread.send(chunk, allowed_mentions=_NO_MENTIONS)

    async def _post_new(self, ids: list[int]) -> None:
        posted: list[Contest] = []
        for cid in ids:
            try:
                await self.post_contest(cid)
            except Exception as e:  # 한 건 실패는 기록만 하고 stored로 남긴다
                logger.exception("공고 게시 실패: %s", cid)
                await self.log(f"공고 #{cid} 게시 실패: {e!r}")
                continue
            posted.append(self.repo.get(cid))
        batches = build_mention_batches(posted, role_ids_from_kv(self.repo),
                                        self.settings.mention_min_fit)
        if batches:
            ch = await self._channel(CH_ALERT)
            for msg in batches:
                await ch.send(msg, allowed_mentions=_ROLE_MENTIONS)

    async def _post_excluded(self, ids: list[int]) -> None:
        if not ids:
            return
        ch = await self._channel(CH_EXCLUDED)
        for part in chunk_text([excluded_line(self.repo.get(cid)) for cid in ids]):
            await ch.send(part, allowed_mentions=_NO_MENTIONS)
