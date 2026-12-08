from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import discord
import pytest

from contest_radar.core.dates import KST
from contest_radar.discord_ui import project_cmds, projects
from contest_radar.discord_ui.project_cmds import (
    change_members,
    change_team,
    close_project,
)
from contest_radar.discord_ui.schedule import ProjectDates
from tests.discord_ui.conftest import OPERATOR_ROLE_ID, SCHEDULE_CHANNEL_ID

NOW = datetime(2026, 12, 5, 10, tzinfo=KST)
DATES = ProjectDates(date(2026, 12, 17), date(2026, 12, 20), date(2026, 12, 21),
                     date(2026, 12, 28), "온라인")
ARCHIVE_CAT = 777


@pytest.fixture(autouse=True)
def _fixed_now(monkeypatch):
    monkeypatch.setattr(projects, "_now", lambda: NOW)
    monkeypatch.setattr(project_cmds, "_now", lambda: NOW)


def test_change_members():
    assert change_members([1, 2], 3, None) == [1, 2, 3]
    assert change_members([1, 2], 2, None) == [1, 2]
    assert change_members([1, 2], None, 1) == [2]
    assert change_members([1, 2], None, 9) == [1, 2]
    with pytest.raises(ValueError, match="팀은 최대 4명"):
        change_members([1, 2, 3, 4], 5, None)
    assert change_members([1, 2, 3, 4], 4, None) == [1, 2, 3, 4]


@pytest.fixture
async def team(fake_bot, repo, posted_id):
    repo.set_post(posted_id, 55, 66)
    repo.kv_set(f"cat:{project_cmds.CAT_ARCHIVE}", str(ARCHIVE_CAT))
    await projects.confirm_project(fake_bot, posted_id, [1, 2], DATES)
    return posted_id


async def test_add_member_updates_everything(fake_bot, repo, team):
    p = repo.get_project(team)
    kickoff = int(p.dates["_kickoff_msg"])
    members = await change_team(fake_bot, team, add=3)
    assert members == [1, 2, 3] and repo.get_project(team).member_ids == [1, 2, 3]
    assert fake_bot.access == [(p.channel_id, 3, True)]
    assert "<@3>: 미정" in fake_bot.messages[kickoff]["content"]
    assert {e for e, _ in fake_bot.event_edits} == set(p.event_ids)
    assert all("<@3>" in d for _, d in fake_bot.event_edits)
    board = fake_bot.sent_to(SCHEDULE_CHANNEL_ID)[0]["content"]
    assert "<@3>" in board


async def test_remove_member_denies_access(fake_bot, repo, team):
    p = repo.get_project(team)
    await change_team(fake_bot, team, remove=1)
    assert fake_bot.access == [(p.channel_id, 1, False)]
    assert repo.get_project(team).member_ids == [2]
    assert "<@1>" not in fake_bot.messages[int(p.dates["_kickoff_msg"])]["content"]


async def test_team_limits_and_no_state_change(fake_bot, repo, team):
    await change_team(fake_bot, team, add=3)
    await change_team(fake_bot, team, add=4)
    with pytest.raises(ValueError, match="최대 4명"):
        await change_team(fake_bot, team, add=5)
    assert repo.get_project(team).member_ids == [1, 2, 3, 4]
    assert all(uid != 5 for _, uid, _ in fake_bot.access)
    for m in (1, 2, 3):
        await change_team(fake_bot, team, remove=m)
    with pytest.raises(ValueError, match="최소 1명"):
        await change_team(fake_bot, team, remove=4)
    assert repo.get_project(team).member_ids == [4]


async def test_event_edit_failure_does_not_block(fake_bot, repo, team):
    fake_bot.fail_once.add("edit_event_description")
    await change_team(fake_bot, team, add=3)
    assert fake_bot.logs and "이벤트" in fake_bot.logs[-1]
    assert fake_bot.access  # 나머지 단계는 진행됐다


async def test_close_project(fake_bot, repo, team):
    p = repo.get_project(team)
    await close_project(fake_bot, team, "수상", "  배운 게 많다  ")
    q = repo.get_project(team)
    assert (q.result, q.retrospective) == ("수상", "배운 게 많다")
    assert q.archived_at and q.archived_at.startswith("2026-12-05T10:00:00")
    assert fake_bot.moves == [(p.channel_id, ARCHIVE_CAT)]
    assert repo.get(team).status == "closed"
    embed = fake_bot.cards[-1]["embed"]
    assert any(f.name == "결과" and f.value == "수상" for f in embed.fields)
    assert len(embed) <= 6000
    assert "<@1>" not in fake_bot.sent_to(SCHEDULE_CHANNEL_ID)[0]["content"]  # 보드에서 빠짐


async def test_close_twice_and_edit_after_close(fake_bot, repo, team):
    await close_project(fake_bot, team, "참가", None)
    with pytest.raises(ValueError, match="이미 종료"):
        await close_project(fake_bot, team, "참가", None)
    with pytest.raises(ValueError, match="이미 종료"):
        await change_team(fake_bot, team, add=3)
    assert len(fake_bot.moves) == 1 and repo.get_project(team).retrospective is None


async def test_close_failure_is_retryable(fake_bot, repo, team):
    fake_bot.fail_once.add("move_channel")
    with pytest.raises(RuntimeError):
        await close_project(fake_bot, team, "미제출", None)
    assert repo.get_project(team).archived_at is None
    await close_project(fake_bot, team, "미제출", None)
    assert repo.get_project(team).archived_at and repo.get(team).status == "closed"


async def test_close_without_archive_category_logs(fake_bot, repo, team):
    repo._conn.execute("DELETE FROM kv WHERE key LIKE 'cat:%'")
    await close_project(fake_bot, team, "참가", None)
    assert fake_bot.moves == [] and any("카테고리" in m for m in fake_bot.logs)
    assert repo.get(team).status == "closed"


# --- 명령 계층 ---
class _Resp:
    def __init__(self):
        self.sent, self.modals, self.deferred = [], [], False

    async def send_message(self, content=None, **kw):
        self.sent.append((content, kw))

    async def send_modal(self, modal):
        self.modals.append(modal)

    async def defer(self, **kw):
        self.deferred = True


class _Follow:
    def __init__(self):
        self.sent = []

    async def send(self, content, **kw):
        self.sent.append((content, kw))


def _it(channel_id, operator=True):
    return SimpleNamespace(
        channel_id=channel_id, response=_Resp(), followup=_Follow(),
        user=SimpleNamespace(id=1, roles=[SimpleNamespace(id=OPERATOR_ROLE_ID)] if operator else []))


def _cmd(group, name):
    return next(c for c in group.commands if c.name == name)


def test_group_names(fake_bot):
    team, proj = project_cmds.make_team_group(fake_bot), project_cmds.make_project_group(fake_bot)
    assert (team.name, sorted(c.name for c in team.commands)) == ("팀", ["제외", "추가"])
    assert (proj.name, [c.name for c in proj.commands]) == ("프로젝트", ["종료"])


async def test_commands_reject_non_operator_and_wrong_channel(fake_bot, repo, team):
    ch = repo.get_project(team).channel_id
    member = SimpleNamespace(id=3, bot=False, mention="<@3>")
    add = _cmd(project_cmds.make_team_group(fake_bot), "추가").callback
    close = _cmd(project_cmds.make_project_group(fake_bot), "종료").callback
    for it, msg in ((_it(ch, operator=False), "운영자"), (_it(999), "프로젝트 채널")):
        await add(it, member)
        await close(it)
        assert len(it.response.sent) == 2 and all(msg in c and k["ephemeral"]
                                                  for c, k in it.response.sent)
        assert it.response.modals == []
    assert repo.get_project(team).member_ids == [1, 2] and fake_bot.access == []


async def test_add_command_and_close_modal(fake_bot, repo, team):
    ch = repo.get_project(team).channel_id
    it = _it(ch)
    await _cmd(project_cmds.make_team_group(fake_bot), "추가").callback(
        it, SimpleNamespace(id=3, bot=False, mention="<@3>"))
    assert repo.get_project(team).member_ids == [1, 2, 3]
    assert "3명" in it.followup.sent[0][0]

    it2 = _it(ch)
    await _cmd(project_cmds.make_project_group(fake_bot), "종료").callback(it2)
    (modal,) = it2.response.modals
    labels = {lb.text: lb.component for lb in modal.children if isinstance(lb, discord.ui.Label)}
    assert labels["결과"].required and not labels["한 줄 회고"].required
    assert labels["결과"].placeholder == "수상 / 참가 / 미제출"
    labels["결과"]._value, labels["한 줄 회고"]._value = "참가", "좋았다"
    sub = _it(ch)
    await modal.on_submit(sub)
    assert repo.get_project(team).archived_at and repo.get(team).status == "closed"
    assert "종료" in sub.followup.sent[0][0]

    again = _it(ch)  # 이미 종료됨: 모달 대신 안내
    await _cmd(project_cmds.make_project_group(fake_bot), "종료").callback(again)
    assert again.response.modals == [] and "이미 종료" in again.response.sent[0][0]
    await modal.on_submit(_it(ch))
    assert len(fake_bot.moves) == 1


async def test_contest_list_command_requires_operator(fake_bot):
    calls = []

    async def post_backlog_list(today):
        calls.append(today)
        return 4242

    fake_bot.post_backlog_list = post_backlog_list
    cmd = _cmd(project_cmds.make_contest_group(fake_bot), "목록").callback
    it = _it(1, operator=False)
    await cmd(it)
    assert it.response.sent == [(project_cmds.NOT_OPERATOR_MSG, {"ephemeral": True})] and calls == []

    ok = _it(1)
    await cmd(ok)
    assert len(calls) == 1 and "<#4242>" in ok.followup.sent[0][0]
    assert ok.followup.sent[0][1]["ephemeral"] is True
