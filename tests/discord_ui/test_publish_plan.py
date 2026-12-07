from __future__ import annotations

from dataclasses import replace
from datetime import date

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from contest_radar.core.dates import KST
from contest_radar.discord_ui.bot import (
    COLLECT_HOURS,
    backlog_title,
    excluded_line,
    failing_alert,
    forum_tag_ids,
    register_jobs,
    role_ids_from_kv,
    summary_line,
)
from contest_radar.models import Tag
from contest_radar.pipeline.runner import RunResult


def test_excluded_line_with_reason(contest):
    assert excluded_line(contest) == "2026 해커톤 · Dev-Event · 적합"


def test_excluded_line_prefilter_has_no_reason(contest):
    c = replace(contest, classification=None, source="ctftime")
    assert excluded_line(c) == "2026 해커톤 · CTFtime"


def test_summary_line():
    r = RunResult(first_run=False, new_posts=[1, 2], excluded=[3],
                  errors={"wevity": "timeout"}, fetched={"devpost": 10, "ctftime": 5})
    line = summary_line(r)
    assert line.startswith("수집 완료 · 가져옴 15 · 신규 2 · 제외 1 · 오류 1")
    assert "wevity: timeout" in line


def test_summary_line_first_run():
    r = RunResult(first_run=True, fetched={"devpost": 3})
    assert "첫 수집" in summary_line(r)


def test_failing_alert():
    assert failing_alert([], "9") is None
    assert failing_alert(["wevity", "mlh"], "9") == "<@&9> 수집처 3회 연속 실패: wevity, mlh"
    assert failing_alert(["wevity"], None) == "수집처 3회 연속 실패: wevity"


def test_backlog_title():
    assert backlog_title(date(2026, 12, 5)) == "첫 수집 공고 목록 (2026-12-05)"


def test_role_ids_from_kv(repo):
    repo.kv_set("role:보안·CTF", "11")
    repo.kv_set("role:AI·데이터", "22")
    assert role_ids_from_kv(repo) == {Tag.SECURITY: 11, Tag.AI: 22}


def test_forum_tag_ids(repo):
    repo.kv_set("forumtag:보안·CTF", "5")
    repo.kv_set("forumtag:국내", "6")
    assert forum_tag_ids(["보안·CTF", "국내", "해외"], repo) == [5, 6]


def test_register_jobs():
    sched = AsyncIOScheduler(timezone=KST)

    async def job() -> None: ...

    register_jobs(sched, job, job, job)
    jobs = {j.id: j for j in sched.get_jobs()}
    assert COLLECT_HOURS == (9, 13, 18, 22)
    assert sorted(jobs) == ["collect_09", "collect_13", "collect_18", "collect_22",
                            "digest", "reminder"]
    for h in COLLECT_HOURS:
        j = jobs[f"collect_{h:02d}"]
        fields = {f.name: str(f) for f in j.trigger.fields}
        assert fields["hour"] == str(h) and fields["minute"] == "0"
    for j in jobs.values():
        assert str(j.trigger.timezone) == "Asia/Seoul"
    r = {f.name: str(f) for f in jobs["reminder"].trigger.fields}
    assert (r["hour"], r["minute"]) == ("9", "5")
    d = {f.name: str(f) for f in jobs["digest"].trigger.fields}
    assert (d["day_of_week"], d["hour"], d["minute"]) == ("mon", "9", "0")
    for j in jobs.values():  # 재시작·지연으로 놓친 실행은 5분 안이면 한 번만 돈다
        assert j.misfire_grace_time == 300 and j.coalesce is True


def test_excluded_line_truncates_long_title(contest):
    line = excluded_line(replace(contest, title="가" * 500))
    assert len(line) < 500 and line.startswith("가" * 99 + "…")


def test_register_jobs_usage_report():
    sched = AsyncIOScheduler(timezone=KST)

    async def job() -> None: ...

    register_jobs(sched, job, job, job, job)
    j = {x.id: x for x in sched.get_jobs()}["usage_report"]
    f = {x.name: str(x) for x in j.trigger.fields}
    assert (f["day_of_week"], f["hour"], f["minute"]) == ("mon", "9", "10")
    assert str(j.trigger.timezone) == "Asia/Seoul"
    assert j.misfire_grace_time == 300 and j.coalesce is True
