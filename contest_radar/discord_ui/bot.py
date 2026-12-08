from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Awaitable, Callable, Iterable
from datetime import date, datetime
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
    MSG_LIMIT,
    SOURCE_NAMES,
    BacklogPost,
    build_backlog_posts,
    build_contest_embed,
    build_mention_batches,
    card_files,
    chunk_text,  # 줄 단위 2000자 묶기(카드 모듈과 같은 규칙)
    placeholder_file,
    forum_tag_names,
    thread_title,
)
from contest_radar.discord_ui.jobs import (
    apply_updates,
    refresh_board_daily,
    refresh_contest_card,
    run_digest,
    run_reminders,
    run_status_tags,
)
from contest_radar.discord_ui.project_cmds import (
    POSTABLE_STATUSES,
    make_contest_group,
    make_project_group,
    make_team_group,
)
from contest_radar.discord_ui.projects import DiscordProjectOps, _unarchive
from contest_radar.discord_ui.setup_cmd import (
    FORUM_NAME,
    OPERATOR_ROLE,
    SetupResult,
    _rewrite_forum_tags,
    make_alert_command,
    make_cleanup_command,
    make_setup_command,
    record_ids,
)
from contest_radar.discord_ui.views import ContestButton, contest_view, is_operator
from contest_radar.models import EVENT_LABEL, TAG_ROLE, Contest, Tag
from contest_radar.pipeline.classify import Classifier
from contest_radar.pipeline.reclassify import reclassify_all
from contest_radar.pipeline.runner import RunResult, run_collection

logger = logging.getLogger(__name__)

CH_LOG = "봇-로그"
CH_ALERT = "알림"
CH_EXCLUDED = "제외된-공고"

COLLECT_HOURS = (9, 13, 18, 22)
REMINDER_CRON = {"hour": 9, "minute": 5}                      # 마감 리마인드
DIGEST_CRON = {"day_of_week": "mon", "hour": 9, "minute": 0}  # 주간 다이제스트
# 재시작·이벤트 루프 지연으로 놓친 실행은 5분 안이면 한 번만(밀린 것은 합쳐서) 돈다.
JOB_OPTIONS = {"misfire_grace_time": 300, "coalesce": True}

_NO_MENTIONS = discord.AllowedMentions.none()
_ROLE_MENTIONS = discord.AllowedMentions(everyone=False, users=False, roles=True)
_USER_MENTIONS = discord.AllowedMentions(everyone=False, users=True, roles=False)


def _files_kw(post: BacklogPost) -> dict:
    """글의 예시 이미지 첨부. File은 한 번만 보낼 수 있어 보낼 때마다 새로 만든다."""
    return {"files": [placeholder_file(n) for n in post.files]} if post.files else {}


# --- 순수 함수: 무엇을 어느 채널에 보낼지 ---
def excluded_line(c: Contest) -> str:
    """제외는 사전필터(블랙리스트·제외 분류)만 한다."""
    return " · ".join([truncate(c.title, 100), SOURCE_NAMES.get(c.source, c.source), "사전필터 제외"])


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
                          id=f"collect_{h:02d}", replace_existing=True, **JOB_OPTIONS)
    scheduler.add_job(remind, CronTrigger(**REMINDER_CRON, timezone=KST),
                      id="reminder", replace_existing=True, **JOB_OPTIONS)
    scheduler.add_job(digest, CronTrigger(**DIGEST_CRON, timezone=KST),
                      id="digest", replace_existing=True, **JOB_OPTIONS)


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
        self._post_locks: dict[int, asyncio.Lock] = {}  # 공고별 게시 잠금(수동·자동 이중 게시 방지)

    async def on_ready(self) -> None:
        # 재연결 때 다시 불릴 수 있다. 로그만 남기고 초기화 작업은 setup_hook에서 한다.
        logger.info("Logged in as %s (%s)", self.user, self.user.id if self.user else "?")

    async def setup_hook(self) -> None:
        self.add_dynamic_items(ContestButton)
        guild = discord.Object(id=self.settings.guild_id)
        self.tree.add_command(make_setup_command(self.repo), guild=guild)
        self.tree.add_command(make_cleanup_command(self.repo), guild=guild)
        self.tree.add_command(self._collect_group(), guild=guild)
        self.tree.add_command(make_team_group(self), guild=guild)
        self.tree.add_command(make_project_group(self), guild=guild)
        self.tree.add_command(make_contest_group(self), guild=guild)
        self.tree.add_command(make_alert_command(self.repo), guild=guild)
        self.tree.on_error = self._on_app_command_error
        await self.tree.sync(guild=guild)
        register_jobs(self.scheduler, self.run_and_publish, self.remind, self.digest)
        self.scheduler.start()
        self._reclassify_task = asyncio.create_task(self._reclassify_when_ready())
        self._reclassify_task.add_done_callback(self._log_task_error)

    @staticmethod
    def _log_task_error(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            logger.error("백그라운드 작업 실패", exc_info=task.exception())

    async def _reclassify_when_ready(self) -> None:
        await self.wait_until_ready()
        async with self.run_lock:  # 수집 실행과 겹치지 않게
            await self.apply_reclassify()

    async def apply_reclassify(self) -> None:
        """규칙 분류로 바꾼 뒤 한 번: 기존 공고를 다시 분류하고 게시된 카드·태그를 고친다.
        실패해도 봇은 계속 돈다(기록만)."""
        try:
            ids = await reclassify_all(self.repo, self.classifier, self.settings)
        except Exception as e:
            logger.exception("기존 공고 다시 분류 실패")
            await self.log(f"기존 공고 다시 분류 실패: {e!r}")
            return
        if ids:
            await self.ensure_forum_tags()
        for cid in ids:
            try:
                await refresh_contest_card(self, cid)
                await self.sync_thread_tags(cid)
            except Exception as e:
                logger.exception("카드 다시 그리기 실패: %s", cid)
                await self.log(f"공고 #{cid} 카드 다시 그리기 실패: {e!r}")
        if ids:
            logger.info("규칙 분류로 카드 %d개를 다시 그렸어요", len(ids))

    async def ensure_forum_tags(self) -> None:
        """새 포럼 태그('행사')가 kv에 없으면(예전 /설치) 포럼 태그를 다시 쓰고 ID를 기록한다."""
        if self.repo.kv_get(f"forumtag:{EVENT_LABEL}"):
            return
        try:
            guild = self.get_guild(self.settings.guild_id)
            if guild is None:
                raise RuntimeError("서버를 찾지 못함")
            result = SetupResult()
            await _rewrite_forum_tags(guild, {}, result)
            record_ids(guild, self.repo, {})
            if result.failed:
                await self.log("포럼 태그 보충 실패: " + ", ".join(result.failed))
        except Exception as e:
            logger.exception("포럼 태그 보충 실패")
            await self.log(f"포럼 태그 보충 실패: {e!r}")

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
            if not self._installed():
                await interaction.response.send_message("/설치를 먼저 실행해 주세요",
                                                        ephemeral=True)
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
        """매일 09:05: 마감 리마인드, 그리고 `#일정` 보드 갱신(달이 바뀌면 보이는 범위가 바뀐다)."""
        try:
            await run_reminders(self, today_kst())
        except Exception as e:  # 예약 작업이 조용히 죽지 않게 남긴다
            logger.exception("리마인드 실행 실패")
            await self.log(f"리마인드 실행 실패: {e!r}")
        try:
            await run_status_tags(self, today_kst())
        except Exception as e:
            logger.exception("상태 태그 실행 실패")
            await self.log(f"상태 태그 실행 실패: {e!r}")
        await refresh_board_daily(self)

    async def digest(self) -> None:
        try:
            await run_digest(self, today_kst())
        except Exception as e:
            logger.exception("주간 다이제스트 실행 실패")
            await self.log(f"주간 다이제스트 실행 실패: {e!r}")

    async def post_thread_note(self, contest_id: int, text: str) -> None:
        """카드 스레드에 변경 댓글을 단다(멘션 없음)."""
        c = self.repo.get(contest_id)
        if c.forum_thread_id is None:
            logger.warning("카드 스레드 없음: %s", contest_id)
            return
        thread = await self._messageable(c.forum_thread_id)
        await _unarchive(thread)
        await thread.send(truncate(text, MSG_LIMIT), allowed_mentions=_NO_MENTIONS)

    async def sync_thread_tags(self, contest_id: int) -> None:
        """스레드의 적용 태그를 공고 상태에 맞게 다시 설정한다. 실패는 기록만 한다."""
        try:
            c = self.repo.get(contest_id)
            if c.forum_thread_id is None:
                return
            forum: discord.ForumChannel = await self._channel(FORUM_NAME)
            wanted = set(forum_tag_ids(forum_tag_names(c, today_kst()), self.repo))
            tags = [t for t in forum.available_tags if t.id in wanted]
            thread = await self._messageable(c.forum_thread_id)
            await _unarchive(thread)
            await thread.edit(applied_tags=tags)
        except Exception as e:
            logger.exception("스레드 태그 반영 실패: %s", contest_id)
            await self.log(f"공고 #{contest_id} 스레드 태그 반영 실패: {e!r}")

    async def publish_manually(self, contest_id: int) -> bool:
        """`/공모전 게시`: 정상 게시와 같은 멘션 규칙(분야 역할별 묶음)을 쓴다.
        이미 게시돼 있으면(동시에 들어온 다른 게시 포함) 아무것도 하지 않고 False."""
        if not await self.post_contest(contest_id):
            return False
        await self._send_mentions([self.repo.get(contest_id)])
        return True

    async def post_contest(self, contest_id: int) -> bool:
        """카드를 올리고 posted로 바꾼다. 공고별 잠금 안에서 상태를 다시 읽어, 이미 카드가 있거나
        게시할 상태가 아니면 False."""
        async with self._post_locks.setdefault(contest_id, asyncio.Lock()):
            c = self.repo.get(contest_id)
            if c.forum_thread_id is not None or c.status not in POSTABLE_STATUSES:
                return False
            forum: discord.ForumChannel = await self._channel(FORUM_NAME)
            # 게시 직후 상태(posted)를 기준으로 태그를 정한다 -> 마감 3일 이내면 바로 마감임박.
            wanted = set(forum_tag_ids(
                forum_tag_names(dataclasses.replace(c, status="posted"), today_kst()), self.repo))
            tags = [t for t in forum.available_tags if t.id in wanted]
            embed = build_contest_embed(c, self.repo.responses(contest_id), today_kst())
            files = card_files(c)  # 포스터가 없으면 예시 이미지를 첨부한다
            posted = await forum.create_thread(name=thread_title(c), embed=embed,
                                               view=contest_view(contest_id), applied_tags=tags,
                                               **({"file": files[0]} if files else {}),
                                               allowed_mentions=_NO_MENTIONS)
            self.repo.mark_posted(contest_id, posted.thread.id, posted.message.id)
            return True

    async def on_contest_updates(self, updated: list[tuple[int, dict[str, tuple]]]) -> None:
        await apply_updates(self, updated)

    async def run_and_publish(self) -> None:
        async with self.run_lock:
            try:
                await self._run_and_publish()
            except Exception as e:  # 예약 작업이 조용히 죽지 않게 남긴다
                logger.exception("수집 실행 실패")
                await self.log(f"수집 실행 실패: {e!r}")

    def _installed(self) -> bool:
        return self.repo.kv_get(f"ch:{FORUM_NAME}") is not None

    async def _run_and_publish(self) -> None:
        if not self._installed():
            # /설치 전에는 수집하지 않는다. 첫 실행 표시가 남고 백로그 목록을 잃는 것을 막는다.
            logger.warning("/설치 전이라 수집을 건너뛰어요(#%s 채널 ID 없음)", FORUM_NAME)
            return
        today = today_kst()
        result = await run_collection(self.repo, self.collectors, self.classifier,
                                      self.settings, today)
        if result.first_run:
            if not self.repo.is_first_run():  # 첫 수집이 실제로 끝났을 때만 목록을 올린다
                await self.post_backlog_list(today)
        else:
            await self._post_new()
        await self._post_excluded(result.excluded)
        if result.updated:
            await self.on_contest_updates(result.updated)
        await self.log(summary_line(result))
        alert = failing_alert(result.failing_sources,
                              self.repo.kv_get(f"role:{OPERATOR_ROLE}"))
        if alert:
            await self.log(alert, allowed_mentions=_ROLE_MENTIONS)

    async def post_backlog_list(self, today: date) -> int:
        """전체 카드 목록 스레드를 올리고 ID를 kv `backlog_thread`에 기록해 돌려준다. 분류기는 부르지 않는다."""
        posts = build_backlog_posts(self.repo.contests_with_status("stored"), today,
                                    self.settings.backlog_min_days)
        forum: discord.ForumChannel = await self._channel(FORUM_NAME)
        first = posts[0]
        try:
            posted = await forum.create_thread(
                name=backlog_title(today), content=first.content, embeds=first.embeds,
                **_files_kw(first), allowed_mentions=_NO_MENTIONS)
        except discord.HTTPException:
            if not first.embeds:
                raise
            logger.warning("백로그 임베드 게시 실패, 텍스트로 다시 시도")
            posted = await forum.create_thread(
                name=backlog_title(today), content=first.fallback,
                allowed_mentions=_NO_MENTIONS)
        # 나머지 글 전송이 실패해도 스레드를 잃지 않게 만들자마자 기록한다(옛 목록 정리 구분용).
        self.repo.kv_set("backlog_thread", str(posted.thread.id))
        for post in posts[1:]:
            try:
                await posted.thread.send(content=post.content, embeds=post.embeds,
                                         **_files_kw(post), allowed_mentions=_NO_MENTIONS)
            except discord.HTTPException:
                if not post.embeds:
                    raise
                logger.warning("백로그 임베드 전송 실패, 텍스트로 다시 시도")
                await posted.thread.send(content=post.fallback,
                                         allowed_mentions=_NO_MENTIONS)
        return posted.thread.id

    async def _post_new(self) -> None:
        """outbox: 이번 실행 것만이 아니라 ready 공고 전부를 게시한다(크래시로 남은 것 포함).
        멘션은 이번 실행에서 실제로 게시된 공고만 대상으로 한다."""
        posted: list[Contest] = []
        for c in self.repo.contests_with_status("ready"):
            try:
                ok = await self.post_contest(c.id)
            except Exception as e:  # 한 건 실패는 기록만 하고 ready로 남겨 다음 실행에서 재시도
                logger.exception("공고 게시 실패: %s", c.id)
                await self.log(f"공고 #{c.id} 게시 실패: {e!r}")
                continue
            if ok:
                posted.append(self.repo.get(c.id))
        await self._send_mentions(posted)

    async def _send_mentions(self, posted: list[Contest]) -> None:
        batches = build_mention_batches(posted, role_ids_from_kv(self.repo))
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
