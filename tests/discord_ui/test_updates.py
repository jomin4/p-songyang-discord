from __future__ import annotations

from datetime import date, datetime, timedelta

from contest_radar.core.dates import KST
from contest_radar.discord_ui.jobs import apply_updates, build_usage_report, run_usage_report
from contest_radar.discord_ui.project_cmds import can_post_manually
from contest_radar.discord_ui.setup_cmd import ALERT_ROLES, role_changes

DEADLINE = {"deadline": (date(2026, 12, 17), date(2026, 12, 24))}


def _make_confirmed(repo, cid, *, with_events=True):
    repo.set_post(cid, 500, 501)
    repo.create_project(cid, 700, [1, 2], {
        "deadline": "2026-12-17", "event_start": "2026-12-20", "event_end": "2026-12-21",
        "submission": None, "location": None,
        "_events_done": ["[접수 마감] 2026 해커톤", "[대회] 2026 해커톤"] if with_events else []})
    if with_events:
        repo.update_project(cid, event_ids=[81, 82])


async def test_update_comment_without_mentions(fake_bot, repo, posted_id):
    await apply_updates(fake_bot, [(posted_id, DEADLINE)])
    msg = fake_bot.thread_messages[posted_id][-1]
    assert msg.content == "마감 연장 12.17 → 12.24" and msg.allowed_mentions_none


async def test_posted_update_edits_card_and_title(fake_bot, repo, posted_id):
    repo.set_post(posted_id, 500, 501)
    repo.update_fields(posted_id, deadline=date(2026, 12, 24))
    await apply_updates(fake_bot, [(posted_id, DEADLINE)])
    assert fake_bot.renamed_threads[-1][0] == 500
    assert fake_bot.renamed_threads[-1][1].endswith("2026 해커톤")
    card = fake_bot.cards[-1]
    assert (card["thread_id"], card["message_id"]) == (500, 501)
    assert fake_bot.edited_events == []  # 확정 전이면 서버 이벤트는 건드리지 않는다


async def test_stored_contest_update_is_ignored(fake_bot, repo, contest_id):
    await apply_updates(fake_bot, [(contest_id, DEADLINE)])
    assert contest_id not in fake_bot.thread_messages and not fake_bot.cards


async def test_confirmed_update_moves_event(fake_bot, repo, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    repo.update_fields(confirmed_id, deadline=date(2026, 12, 24))
    await apply_updates(fake_bot, [(confirmed_id, DEADLINE)])
    assert fake_bot.edited_events[-1].start.date() == date(2026, 12, 24)
    assert fake_bot.edited_event_ids == [81]
    assert repo.get_project(confirmed_id).dates["deadline"] == "2026-12-24"
    board = fake_bot.sent_to(600)[-1]["content"]
    assert "12.24 (목) [접수 마감] 2026 해커톤" in board


async def test_event_start_change_moves_daebhoe_event(fake_bot, repo, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    ch = {"event_start": (date(2026, 12, 20), date(2026, 12, 30))}
    await apply_updates(fake_bot, [(confirmed_id, ch)])
    assert fake_bot.edited_event_ids == [82]
    spec = fake_bot.edited_events[-1]
    assert spec.start.date() == spec.end.date() == date(2026, 12, 30)  # 종료가 시작보다 앞서지 않는다
    assert repo.get_project(confirmed_id).dates["event_end"] == "2026-12-30"


async def test_past_new_start_skips_event_edit(fake_bot, repo, confirmed_id, monkeypatch):
    import contest_radar.discord_ui.jobs as jobs
    monkeypatch.setattr(jobs, "_now", lambda: datetime(2027, 1, 1, tzinfo=KST))
    _make_confirmed(repo, confirmed_id)
    await apply_updates(fake_bot, [(confirmed_id, DEADLINE)])
    assert fake_bot.edited_events == []
    assert any("이미 지났어요" in m for m in fake_bot.logs)
    assert repo.get_project(confirmed_id).dates["deadline"] == "2026-12-24"


async def test_one_failure_does_not_stop_others(fake_bot, repo, posted_id, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    fake_bot.fail_once.add("post_thread_note")
    await apply_updates(fake_bot, [(posted_id, DEADLINE), (confirmed_id, DEADLINE)])
    assert any("변경 댓글 실패" in m for m in fake_bot.logs)
    assert fake_bot.thread_messages[confirmed_id][-1].content == "마감 연장 12.17 → 12.24"


async def test_event_edit_failure_is_logged_and_board_refreshed(fake_bot, repo, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    fake_bot.fail_once.add("edit_event")
    await apply_updates(fake_bot, [(confirmed_id, DEADLINE)])
    assert any("시간 수정 실패" in m for m in fake_bot.logs)
    assert fake_bot.messages  # 보드는 여전히 갱신된다


def test_post_command_only_stored(repo, contest_id):
    assert can_post_manually(repo.get(contest_id)) == (True, None)
    for status, reason in [("posted", "이미 게시된 공고예요"), ("confirmed", "이미 게시된 공고예요"),
                           ("closed", "이미 게시된 공고예요"), ("excluded", "제외된 공고예요"),
                           ("pending_classification", "아직 분류되지 않은 공고예요")]:
        repo.set_status(contest_id, status)
        assert can_post_manually(repo.get(contest_id)) == (False, reason)
    repo.set_status(contest_id, "ready")  # 자동 게시 대기 중인 공고도 직접 올릴 수 있다
    assert can_post_manually(repo.get(contest_id)) == (True, None)
    repo.set_post(contest_id, 1, 2)  # 카드가 이미 있으면 상태와 상관없이 거부
    assert can_post_manually(repo.get(contest_id)) == (False, "이미 게시된 공고예요")


def test_role_changes_only_touch_alert_roles():
    assert ALERT_ROLES == ("해커톤", "보안·CTF", "게임", "웹·앱", "AI·데이터")
    add, remove = role_changes({"AI·데이터", "보안·CTF"}, {"보안·CTF", "게임", "운영자"})
    assert (add, remove) == ({"AI·데이터"}, {"게임"})
    assert role_changes({"운영자"}, {"운영자"}) == (set(), set())


def test_usage_report_text():
    assert build_usage_report(1200, 340) == "지난 7일 LLM 사용량: 입력 1200 / 출력 340 토큰"


async def test_run_usage_report_sums_last_seven_days(fake_bot, repo):
    repo.add_llm_usage(100, 10)
    repo.add_llm_usage(50, 5)
    await run_usage_report(fake_bot, datetime.now(KST) + timedelta(days=1))
    assert fake_bot.sent["봇-로그"] == ["지난 7일 LLM 사용량: 입력 150 / 출력 15 토큰"]
    await run_usage_report(fake_bot, datetime.now(KST) + timedelta(days=8))
    assert fake_bot.sent["봇-로그"][-1] == "지난 7일 LLM 사용량: 입력 0 / 출력 0 토큰"


async def test_rename_failure_still_posts_note_and_moves_event(fake_bot, repo, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    repo.update_fields(confirmed_id, deadline=date(2026, 12, 24))
    fake_bot.fail_once.add("rename_thread")
    await apply_updates(fake_bot, [(confirmed_id, DEADLINE)])
    assert any("제목 수정 실패" in m for m in fake_bot.logs)
    assert fake_bot.cards  # 카드 수정은 계속된다
    assert fake_bot.thread_messages[confirmed_id][-1].content == "마감 연장 12.17 → 12.24"
    assert fake_bot.edited_events[-1].start.date() == date(2026, 12, 24)


async def test_card_failure_does_not_block_event_move(fake_bot, repo, confirmed_id):
    _make_confirmed(repo, confirmed_id)
    fake_bot.fail_once.add("edit_card")
    await apply_updates(fake_bot, [(confirmed_id, DEADLINE)])
    assert fake_bot.thread_messages[confirmed_id] and fake_bot.edited_events


async def test_unchanged_title_skips_rename(fake_bot, repo, posted_id):
    repo.set_post(posted_id, 500, 501)
    await apply_updates(fake_bot, [(posted_id, {"prize_text": ("a", "b")})])
    assert fake_bot.renamed_threads == [] and fake_bot.cards
    repo.update_fields(posted_id, deadline=date(2026, 12, 24))
    await apply_updates(fake_bot, [(posted_id, DEADLINE)])  # 마감이 바뀌면 제목도 바뀐다
    assert len(fake_bot.renamed_threads) == 1


async def test_alert_select_forbidden_replies_in_korean():
    from types import SimpleNamespace

    import discord

    from contest_radar.db import Repo
    from contest_radar.discord_ui.setup_cmd import ALERT_FAILED, _AlertSelect

    repo = Repo(":memory:")
    repo.init_schema()
    repo.kv_set("role:보안·CTF", "11")
    role = SimpleNamespace(id=11)

    class Member(discord.Member):
        roles = []  # type: ignore[assignment]
        id = 5  # type: ignore[assignment]

        def __init__(self) -> None:
            pass

        async def add_roles(self, *a, **k):
            raise discord.Forbidden(SimpleNamespace(status=403, reason="x"), "no")

    member = Member()
    sel = _AlertSelect(repo, member)
    sel._values = ["보안·CTF"]
    sent = {}

    async def edit_message(**kw):
        sent.update(kw)

    inter = SimpleNamespace(
        user=member, guild=SimpleNamespace(get_role=lambda rid: role),
        response=SimpleNamespace(edit_message=edit_message))
    await sel.callback(inter)
    assert sent["content"] == ALERT_FAILED == "역할을 바꿀 수 없어요. 운영자에게 알려 주세요."


async def test_card_edit_reattaches_placeholder(fake_bot, repo, posted_id):
    repo.set_post(posted_id, 500, 501)
    await apply_updates(fake_bot, [(posted_id, {"prize_text": ("a", "b")})])
    assert [f.filename for f in fake_bot.cards[-1]["attachments"]] == ["etc.png"]
    repo._conn.execute("UPDATE contests SET image_url=? WHERE id=?",
                       ("https://x.test/a.png", posted_id))
    await apply_updates(fake_bot, [(posted_id, {"prize_text": ("b", "c")})])
    assert fake_bot.cards[-1]["attachments"] is None
