from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

import pytest

from contest_radar.core.dates import KST
from contest_radar.core.text import slugify_short
from contest_radar.discord_ui import projects
from contest_radar.discord_ui.projects import (
    PROJECT_THREADS,
    channel_overwrites_plan,
    confirm_project,
    kickoff_message,
    project_channel_name,
    refresh_schedule_board,
)
from contest_radar.discord_ui.schedule import ProjectDates
from contest_radar.models import Classification, Tag
from tests.conftest import with_cls
from tests.discord_ui.conftest import OPERATOR_ROLE_ID, SCHEDULE_CHANNEL_ID

NOW = datetime(2026, 12, 5, 10, tzinfo=KST)
DATES = ProjectDates(date(2026, 12, 17), date(2026, 12, 20), date(2026, 12, 21),
                     date(2026, 12, 28), "온라인")
EMPTY = ProjectDates(None, None, None, None, None)


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch):
    monkeypatch.setattr(projects, "_now", lambda: NOW)


def _classify(repo, cid, tags=(Tag.SECURITY,)):
    repo.set_classification(cid, Classification(
        is_it=True, tags=list(tags), summary=["요약 한 줄"], fit_score=80, reason="적합"))


# --- 순수 함수 ---
def test_project_threads():
    assert PROJECT_THREADS == ["아이디어", "기술 스택", "회의록"]


def test_slugify_short():
    assert slugify_short("2026 대학생 사이버보안 해킹방어대회 (예선)") == "2026-대학생-사이버"
    assert slugify_short("AI Hack!! 2026") == "ai-hack-2026"
    assert slugify_short("!!!") == ""


def test_channel_name(contest):
    c = with_cls(replace(contest, title="2026 대학생 사이버보안 해킹방어대회 (예선)"),
                 tags=[Tag.SECURITY])
    name = project_channel_name(c, date(2026, 12, 5))
    assert name.startswith("26-보안-") and len(name) <= 100 and " " not in name


def test_channel_name_lowercase_no_tags_and_empty_slug(contest):
    c = with_cls(replace(contest, title="ABC Jam"), tags=[])
    assert project_channel_name(c, date(2027, 1, 2)) == "27-프로젝트-abc-jam"
    c2 = with_cls(replace(contest, title="★★★"), tags=[Tag.WEBAPP])
    assert project_channel_name(c2, date(2026, 12, 5)) == "26-웹앱-프로젝트"


def test_overwrites_plan():
    plan = channel_overwrites_plan([1, 2], 9)
    assert plan == {"deny_everyone": True, "allow_members": [1, 2], "allow_roles": [9]}
    assert channel_overwrites_plan([1], None)["allow_roles"] == []


def test_kickoff_message(contest):
    c = with_cls(replace(contest, prize_text=None), summary=["보안 대회"], prize="300만원")
    msg = kickoff_message(c, DATES, [1, 2], roles={1: "보안"})
    assert c.title in msg and "300만원" in msg
    assert "보안 대회" not in msg  # 요약 줄은 없다
    assert "<@1>: 보안" in msg and "<@2>: 미정" in msg
    assert "12.17" in msg and "12.20 ~ 12.21" in msg and "12.28" in msg
    for item in ("- [ ] 참가 신청", "- [ ] 팀 구성 확정", "- [ ] 최종 제출"):
        assert item in msg
    assert len(msg) <= 2000


def test_kickoff_message_long_values_stay_under_limit(contest):
    c = with_cls(replace(contest, title="가" * 500, organizer="나" * 500),
                 summary=["다" * 900] * 3, prize="라" * 900)
    msg = kickoff_message(c, replace(DATES, location="x" * 500), [1, 2, 3, 4])
    assert len(msg) <= 2000 and "- [ ] 최종 제출" in msg


# --- confirm_project ---
async def test_confirm_project_idempotent(fake_bot, repo, posted_id):
    a = await confirm_project(fake_bot, posted_id, [1, 2], ProjectDates(None, None, None, None, None))
    b = await confirm_project(fake_bot, posted_id, [1, 2], ProjectDates(None, None, None, None, None))
    assert a == b and fake_bot.created_channels == 1


async def test_confirm_project_full_flow(fake_bot, repo, posted_id):
    _classify(repo, posted_id)
    repo.set_post(posted_id, 111, 222)
    repo.upsert_response(posted_id, 1, "join", "보안")
    ch = await confirm_project(fake_bot, posted_id, [1, 2], DATES)

    (created,) = fake_bot.channels
    assert created["id"] == ch and created["name"].startswith("26-보안-")
    assert created["plan"] == {"deny_everyone": True, "allow_members": [1, 2],
                               "allow_roles": [OPERATOR_ROLE_ID]}
    (kick,) = fake_bot.sent_to(ch)
    assert "<@1>: 보안" in kick["content"] and kick["ping_users"]
    assert (ch, next(k for k, m in fake_bot.messages.items() if m is kick)) in fake_bot.pins
    assert fake_bot.threads == [(ch, n) for n in PROJECT_THREADS]

    names = [s.name for s, _ in fake_bot.events]
    assert names == ["[접수 마감] 2026 해커톤", "[대회] 2026 해커톤", "[제출] 2026 해커톤"]
    assert all("<@1> <@2>" in desc for _, desc in fake_bot.events)

    (card,) = fake_bot.cards
    assert (card["thread_id"], card["message_id"]) == (111, 222)
    assert any(f.name == "확정" and f"<#{ch}>" in f.value for f in card["embed"].fields)
    assert all(b.item.disabled for b in card["view"].children)

    assert repo.get(posted_id).status == "confirmed"
    p = repo.get_project(posted_id)
    assert p.channel_id == ch and p.member_ids == [1, 2] and len(p.event_ids) == 3
    assert ProjectDates.from_json(p.dates) == DATES

    (board,) = fake_bot.sent_to(SCHEDULE_CHANNEL_ID)
    assert "12.17 (목) [접수 마감] 2026 해커톤 — <@1> <@2>" in board["content"]
    assert not board["ping_users"]
    assert repo.kv_get("msg:schedule_board") is not None


async def test_confirm_project_second_call_creates_nothing(fake_bot, repo, posted_id):
    repo.set_post(posted_id, 111, 222)
    await confirm_project(fake_bot, posted_id, [1, 2], DATES)
    counts = (len(fake_bot.messages), len(fake_bot.threads), len(fake_bot.events),
              len(fake_bot.cards), len(fake_bot.pins))
    await confirm_project(fake_bot, posted_id, [3], EMPTY)
    assert counts == (len(fake_bot.messages), len(fake_bot.threads), len(fake_bot.events),
                      len(fake_bot.cards), len(fake_bot.pins))


@pytest.mark.parametrize("op", ["send_message", "pin_message", "create_thread",
                                "create_event", "edit_card"])
async def test_confirm_project_resumes_after_failure(fake_bot, repo, posted_id, op):
    repo.set_post(posted_id, 111, 222)
    fake_bot.fail_once.add(op)
    with pytest.raises(RuntimeError):
        await confirm_project(fake_bot, posted_id, [1, 2], DATES)
    assert any(f"#{posted_id}" in line and "확정" in line for line in fake_bot.logs)
    assert repo.get(posted_id).status == "posted"

    ch = await confirm_project(fake_bot, posted_id, [1, 2], DATES)
    assert fake_bot.created_channels == 1 and ch == fake_bot.channels[0]["id"]
    assert len(fake_bot.sent_to(ch)) == 1
    assert len(fake_bot.pins) == 2  # 킥오프 + 보드
    assert sorted(n for _, n in fake_bot.threads) == sorted(PROJECT_THREADS)
    assert len(fake_bot.events) == 3 and len(repo.get_project(posted_id).event_ids) == 3
    assert len(fake_bot.cards) == 1
    assert repo.get(posted_id).status == "confirmed"


async def test_confirm_project_channel_failure_creates_no_row(fake_bot, repo, posted_id):
    fake_bot.fail_once.add("create_project_channel")
    with pytest.raises(RuntimeError):
        await confirm_project(fake_bot, posted_id, [1], EMPTY)
    assert repo.get_project(posted_id) is None and fake_bot.logs


async def test_confirm_without_card_ids_skips_card(fake_bot, repo, posted_id):
    await confirm_project(fake_bot, posted_id, [1], EMPTY)
    assert fake_bot.cards == [] and repo.get(posted_id).status == "confirmed"
    assert fake_bot.events == []


# --- 보드 ---
async def test_refresh_board_edits_existing_message(fake_bot, repo, posted_id, confirmed_id):
    await refresh_schedule_board(fake_bot)
    (first,) = fake_bot.sent_to(SCHEDULE_CHANNEL_ID)
    assert first["content"] == "예정된 일정이 없어요"
    await confirm_project(fake_bot, posted_id, [5], DATES)
    assert len(fake_bot.sent_to(SCHEDULE_CHANNEL_ID)) == 1
    assert "<@5>" in fake_bot.edits[-1][2]


async def test_refresh_board_resends_when_message_gone(fake_bot, repo):
    repo.kv_set("msg:schedule_board", "424242")
    await refresh_schedule_board(fake_bot)
    (msg,) = fake_bot.sent_to(SCHEDULE_CHANNEL_ID)
    mid = next(k for k, m in fake_bot.messages.items() if m is msg)
    assert repo.kv_get("msg:schedule_board") == str(mid)
    assert (SCHEDULE_CHANNEL_ID, mid) in fake_bot.pins


async def test_confirm_reuses_marked_channel_without_row(fake_bot, repo, posted_id):
    # 채널 생성 직후 프로세스가 죽어 DB 행이 없는 상황
    fake_bot.channels.append({"id": 777, "name": "orphan", "plan": {},
                              "topic": f"contest-radar:{posted_id}"})
    ch = await confirm_project(fake_bot, posted_id, [1], EMPTY)
    assert ch == 777 and fake_bot.created_channels == 1
    assert repo.get_project(posted_id).channel_id == 777


async def test_new_channel_gets_topic_marker(fake_bot, repo, posted_id):
    await confirm_project(fake_bot, posted_id, [1], EMPTY)
    assert fake_bot.channels[0]["topic"] == f"contest-radar:{posted_id}"


async def test_thread_steps_use_fixed_keys(fake_bot, repo, posted_id, monkeypatch):
    fake_bot.fail_once.add("create_event")
    with pytest.raises(RuntimeError):
        await confirm_project(fake_bot, posted_id, [1], DATES)
    steps = repo.get_project(posted_id).dates["_steps"]
    assert {"thread:0", "thread:1", "thread:2"} <= set(steps)
    monkeypatch.setattr(projects, "PROJECT_THREADS", ["가", "나", "다"])  # 나중에 이름을 바꿔도
    await confirm_project(fake_bot, posted_id, [1], DATES)
    assert len(fake_bot.threads) == 3  # 스레드를 다시 만들지 않는다


# --- 실제 어댑터(디스코드 호출은 가짜 길드) ---
def _adapter(repo, settings, monkeypatch, *, roles=(9,), existing=()):
    from types import SimpleNamespace

    import discord

    from contest_radar.discord_ui.bot import RadarBot

    bot = RadarBot(settings, repo, [], None)  # type: ignore[arg-type]
    repo.kv_set("cat:③ 참가·진행", "70")
    logs: list[str] = []

    async def log(msg, **kw):
        logs.append(msg)

    everyone = discord.Object(id=1)
    role_objs = {r: discord.Object(id=r, type=discord.Role) for r in roles}
    category = SimpleNamespace(id=70, text_channels=[
        SimpleNamespace(id=cid, topic=topic) for cid, topic in existing])
    seen: dict = {}

    class Guild:
        default_role = everyone
        text_channels = category.text_channels

        def get_role(self, rid):
            return role_objs.get(rid)

        def get_channel(self, cid):
            return category if cid == 70 else None

        async def create_text_channel(self, name, **kw):
            seen.update(kw, name=name)
            return SimpleNamespace(id=555)

    async def _guild():
        return Guild()

    bot._guild = _guild  # type: ignore[method-assign]
    bot.log = log  # type: ignore[method-assign]
    bot._connection.user = SimpleNamespace(id=4242)  # type: ignore[assignment]
    monkeypatch.setattr(discord, "CategoryChannel", SimpleNamespace)  # isinstance 통과용
    return bot, seen, logs, everyone, role_objs, category


async def test_discord_adapter_overwrites(repo, settings, monkeypatch):
    import discord

    bot, seen, logs, everyone, roles, category = _adapter(repo, settings, monkeypatch)
    cid = await bot.create_project_channel(3, "26-보안-x", channel_overwrites_plan([7], 9))
    assert cid == 555 and seen["name"] == "26-보안-x" and seen["category"] is category
    assert seen["topic"] == "contest-radar:3"
    ow = seen["overwrites"]
    operator = roles[9]
    assert ow[everyone].view_channel is False
    assert ow[operator].view_channel and ow[operator].send_messages
    targets = {t.id: t for t in ow if t.id not in (1, 9)}
    assert set(targets) == {7, 4242}
    assert all(t.type is discord.Member for t in targets.values())
    assert ow[targets[7]].view_channel and ow[targets[7]].send_messages
    assert logs == []


async def test_discord_adapter_reuses_marked_channel(repo, settings, monkeypatch):
    bot, seen, *_ = _adapter(repo, settings, monkeypatch,
                             existing=[(800, "other"), (801, "contest-radar:3")])
    assert await bot.create_project_channel(3, "x", channel_overwrites_plan([7], 9)) == 801
    assert seen == {}


async def test_discord_adapter_logs_missing_operator_role(repo, settings, monkeypatch):
    bot, seen, logs, *_ = _adapter(repo, settings, monkeypatch, roles=())
    await bot.create_project_channel(3, "x", channel_overwrites_plan([7], 9))
    assert seen["name"] == "x"
    assert len(logs) == 1 and "9" in logs[0] and "운영자" in logs[0]


# README 권한 목록 이름. 코드가 overwrite로 허용하는 권한은 모두 여기 있어야 한다(봇은 자기에게
# 없는 권한을 overwrite로 줄 수 없다).
_README_NAMES = {
    "view_channel": "View Channels", "read_messages": "View Channels",
    "send_messages": "Send Messages",
    "read_message_history": "Read Message History",
    "send_messages_in_threads": "Send Messages in Threads",
    "create_public_threads": "Create Public Threads", "manage_messages": "Manage Messages",
}


async def test_overwrites_only_grant_readme_permissions(repo, settings, monkeypatch):
    from pathlib import Path

    bot, seen, _, everyone, *_ = _adapter(repo, settings, monkeypatch)
    await bot.create_project_channel(3, "x", channel_overwrites_plan([7], 9))
    bot_ow = next(v for k, v in seen["overwrites"].items() if getattr(k, "id", None) == 4242)
    assert bot_ow.manage_messages is None  # 핀은 Pin Messages 권한으로 충분하다
    readme = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")
    perms_section = readme.split("## 2.")[1].split("## 3.")[0]
    for target, ow in seen["overwrites"].items():
        allowed = [name for name, value in ow if value is True]
        for name in allowed:
            assert _README_NAMES[name] in perms_section, name
