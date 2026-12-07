from dataclasses import replace
from datetime import date

from contest_radar.discord_ui.jobs import QUIET_WEEK, build_digest, build_reminder, run_digest, run_reminders, run_status_tags


async def test_reminder_sent_once(fake_bot, repo, posted_id_deadline_in_7_days):
    cid = posted_id_deadline_in_7_days
    repo.set_post(cid, 555, 556)
    repo.upsert_response(cid, 1, "join", None)
    await run_reminders(fake_bot, date(2026, 12, 5))
    await run_reminders(fake_bot, date(2026, 12, 5))
    sent = fake_bot.sent["알림"]
    assert len(sent) == 1 and "<@1>" in sent[0]
    assert "https://discord.com/channels/1/555" in sent[0] and "D-7" in sent[0]
    assert fake_bot.sent_pings["알림"] == [True]


async def test_d3_after_d7(fake_bot, repo, posted_id_deadline_in_7_days):
    cid = posted_id_deadline_in_7_days
    repo.set_post(cid, 555, 556)
    repo.upsert_response(cid, 1, "join", None)
    await run_reminders(fake_bot, date(2026, 12, 5))
    await run_reminders(fake_bot, date(2026, 12, 9))
    assert len(fake_bot.sent["알림"]) == 2 and "D-3" in fake_bot.sent["알림"][1]


async def test_failed_send_not_marked(fake_bot, repo, posted_id_deadline_in_7_days):
    cid = posted_id_deadline_in_7_days
    repo.set_post(cid, 555, 556)
    repo.upsert_response(cid, 1, "join", None)
    fake_bot.fail_once.add("send_to_channel")
    await run_reminders(fake_bot, date(2026, 12, 5))
    assert fake_bot.sent.get("알림", []) == [] and fake_bot.logs
    await run_reminders(fake_bot, date(2026, 12, 5))
    assert len(fake_bot.sent["알림"]) == 1


async def test_no_reminder_without_joiners(fake_bot, repo, posted_id_deadline_in_7_days):
    await run_reminders(fake_bot, date(2026, 12, 5))
    assert fake_bot.sent.get("알림", []) == []


def test_build_reminder_format(contest):
    msg = build_reminder(contest, 7, [1, 2], "https://x")
    assert msg == f"⏰ D-7 · {contest.title} — <@1> <@2> 아직 확정 전이에요. 카드: https://x"


def test_digest_week_window(contest):
    mon = date(2026, 12, 7)
    inside = replace(contest, id=1, deadline=date(2026, 12, 13))
    outside = replace(contest, id=2, deadline=date(2026, 12, 14), title="다음주 대회")
    out = build_digest([inside, outside], [], mon)
    assert inside.title in out and outside.title not in out and "D-6" in out


def test_digest_quiet_and_schedule(contest):
    mon = date(2026, 12, 7)
    assert build_digest([], [], mon) == QUIET_WEEK
    out = build_digest([], [(date(2026, 12, 9), "[제출] 앱", [5]), (date(2026, 12, 20), "[제출] 먼", [])], mon)
    assert "<@5>" in out and "[제출] 앱" in out and "먼" not in out


async def test_run_digest_no_ping(fake_bot, repo, posted_id_deadline_in_7_days):
    cid = posted_id_deadline_in_7_days  # 마감 12-12(토)
    repo.upsert_response(cid, 1, "join", None)
    await run_digest(fake_bot, date(2026, 12, 7))
    out = fake_bot.sent["알림"]
    assert "참여 희망 1명" in out[0] and fake_bot.sent_pings["알림"] == [False]


async def test_reminder_dday_label(fake_bot, repo, posted_id_deadline_in_7_days):
    cid = posted_id_deadline_in_7_days  # 마감 12-12
    repo.set_post(cid, 555, 556)
    repo.upsert_response(cid, 1, "join", None)
    await run_reminders(fake_bot, date(2026, 12, 12))
    sent = fake_bot.sent["알림"]
    assert len(sent) == 1 and "D-DAY" in sent[0]
    assert repo.reminder_candidates(date(2026, 12, 12)) == []


async def test_daily_board_refresh(fake_bot, repo):
    from contest_radar.discord_ui.jobs import refresh_board_daily
    from tests.discord_ui.conftest import SCHEDULE_CHANNEL_ID

    await refresh_board_daily(fake_bot)
    assert [m["channel_id"] for m in fake_bot.messages.values()] == [SCHEDULE_CHANNEL_ID]
    await refresh_board_daily(fake_bot)  # 두 번째부터는 같은 메시지를 고친다
    assert len(fake_bot.messages) == 1 and len(fake_bot.edits) == 1


async def test_daily_board_refresh_failure_logged(fake_bot, repo):
    from contest_radar.discord_ui.jobs import refresh_board_daily

    fake_bot.fail_once.add("send_message")
    await refresh_board_daily(fake_bot)
    assert any("일정" in m for m in fake_bot.logs)


async def test_bot_remind_refreshes_board_even_if_reminders_fail(repo, settings, monkeypatch):
    from contest_radar.discord_ui import bot as bot_module
    from contest_radar.discord_ui.bot import RadarBot

    calls = []

    async def broken(bot, today):
        raise RuntimeError("boom")

    async def board(bot):
        calls.append("board")

    async def log(msg, **kw):
        calls.append(msg)

    monkeypatch.setattr(bot_module, "run_reminders", broken)
    monkeypatch.setattr(bot_module, "refresh_board_daily", board)
    bot = RadarBot(settings, repo, [], None)
    bot.log = log  # type: ignore[method-assign]
    await bot.remind()
    assert calls[-1] == "board" and any("리마인드 실행 실패" in str(c) for c in calls)


def _soon_setup(repo, raw, key, status="posted", days=1, thread=True):
    from tests.conftest import _insert
    today = date(2026, 12, 5)
    cid = _insert(repo, raw, key, status, deadline=date(2026, 12, 5 + days))
    if thread:
        repo.set_post(cid, 700 + cid, 800 + cid)
    return cid


async def test_run_status_tags_selects_soon_posted(fake_bot, repo, raw):
    a = _soon_setup(repo, raw, "a")
    _soon_setup(repo, raw, "b", days=10)
    _soon_setup(repo, raw, "c", status="stored")
    _soon_setup(repo, raw, "d", thread=False)
    await run_status_tags(fake_bot, date(2026, 12, 5))
    assert fake_bot.synced_tags == [a]


async def test_run_status_tags_continues_after_failure(fake_bot, repo, raw):
    a = _soon_setup(repo, raw, "a")
    b = _soon_setup(repo, raw, "b", days=2)
    fake_bot.fail_once.add("sync_thread_tags")
    await run_status_tags(fake_bot, date(2026, 12, 5))
    assert fake_bot.synced_tags == [b] and fake_bot.logs
    assert a != b
