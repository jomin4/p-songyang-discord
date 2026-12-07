from dataclasses import replace
from datetime import date, datetime, timedelta

from contest_radar.core.dates import KST

from contest_radar.models import Classification, Tag


def test_response_upsert_is_idempotent(repo, raw):
    cid = repo.insert_contest(raw, "k")
    repo.upsert_response(cid, 10, "join", "백엔드")
    repo.upsert_response(cid, 10, "join", "백엔드")
    repo.upsert_response(cid, 10, "decline", None)
    assert [(r.user_id, r.choice) for r in repo.responses(cid)] == [(10, "decline")]


def test_reminder_candidates(repo, raw):
    cid = repo.insert_contest(replace(raw, deadline=date(2026, 12, 12)), "k")
    repo.set_status(cid, "posted")
    repo.upsert_response(cid, 1, "join", None)
    assert [(c.id, d, k) for c, d, k in repo.reminder_candidates(date(2026, 12, 5))] == [
        (cid, 7, "d7")]
    repo.mark_reminder(cid, "d7")
    assert repo.reminder_candidates(date(2026, 12, 5)) == []


def _cands(repo, today):
    return [(c.id, d, k) for c, d, k in repo.reminder_candidates(today)]


def test_reminder_windows(repo, raw):
    # 4~7일 남으면 d7, 0~3일 남으면 d3. 정확히 D-7/D-3에 실행되지 않아도(다운타임) 보낸다.
    cid = repo.insert_contest(replace(raw, deadline=date(2026, 12, 12)), "k")
    repo.set_status(cid, "posted")
    repo.upsert_response(cid, 1, "join", None)
    assert _cands(repo, date(2026, 12, 4)) == []                   # D-8
    assert _cands(repo, date(2026, 12, 7)) == [(cid, 5, "d7")]     # D-5
    repo.mark_reminder(cid, "d7")
    assert _cands(repo, date(2026, 12, 8)) == []                   # D-4, d7 이미 보냄
    assert _cands(repo, date(2026, 12, 10)) == [(cid, 2, "d3")]    # D-2
    repo.mark_reminder(cid, "d3")
    assert _cands(repo, date(2026, 12, 12)) == []                  # D-DAY, d3 이미 보냄
    assert _cands(repo, date(2026, 12, 13)) == []                  # 마감 지남


def test_reminder_d3_window_without_d7_sends_only_d3(repo, raw):
    cid = repo.insert_contest(replace(raw, deadline=date(2026, 12, 12)), "k")
    repo.set_status(cid, "posted")
    repo.upsert_response(cid, 1, "join", None)
    assert _cands(repo, date(2026, 12, 11)) == [(cid, 1, "d3")]
    repo.mark_reminder(cid, "d3")
    assert _cands(repo, date(2026, 12, 11)) == []


def test_reminder_uses_classification_deadline_fallback(repo, raw):
    cid = repo.insert_contest(replace(raw, deadline=None), "k")
    repo.set_classification(cid, Classification(is_it=True, tags=[Tag.AI], summary=[],
                                                deadline=date(2026, 12, 12), fit_score=80,
                                                reason="r"))
    repo.set_status(cid, "posted")
    repo.upsert_response(cid, 1, "join", None)
    assert _cands(repo, date(2026, 12, 5)) == [(cid, 7, "d7")]


def test_reminder_skips_confirmed_and_no_joiners(repo, raw):
    a = repo.insert_contest(replace(raw, deadline=date(2026, 12, 8)), "a")
    repo.set_status(a, "confirmed")
    repo.upsert_response(a, 1, "join", None)
    b = repo.insert_contest(replace(raw, deadline=date(2026, 12, 8)), "b")
    repo.set_status(b, "posted")
    repo.upsert_response(b, 1, "decline", None)
    assert repo.reminder_candidates(date(2026, 12, 5)) == []


def test_consecutive_failures(repo):
    for e in ["x", None, "x", "x", "x"]:
        repo.log_fetch("devpost", 0, 0, e)
    assert repo.consecutive_failures("devpost") == 3


def test_first_run_flag(repo):
    assert repo.is_first_run()
    repo.kv_set("first_run_done", "1")
    assert not repo.is_first_run()


def test_insert_get_roundtrip_and_find(repo, raw):
    cid = repo.insert_contest(raw, "k")
    c = repo.get(cid)
    assert (c.title, c.deadline, c.status, c.classification) == (
        raw.title, raw.deadline, "pending_classification", None)
    assert repo.find_by_url(raw.source_url).id == cid
    assert repo.find_by_url("https://nope") is None
    assert [x.id for x in repo.candidates_by_organizer(raw.organizer)] == [cid]


def test_classification_post_and_pending(repo, raw):
    cid = repo.insert_contest(raw, "k")
    assert [c.id for c in repo.pending_classification()] == [cid]
    cls = Classification(is_it=True, tags=[Tag.AI], summary=["a"], fit_score=70, reason="r")
    repo.set_classification(cid, cls)
    repo.set_status(cid, "stored")
    repo.set_post(cid, 11, 22)
    c = repo.get(cid)
    assert c.classification == cls
    assert (c.forum_thread_id, c.card_message_id) == (11, 22)
    assert repo.pending_classification() == []
    repo.set_status(cid, "posted")
    assert repo.posted_contest_ids() == [cid]


def test_update_fields(repo, raw):
    cid = repo.insert_contest(raw, "k")
    repo.update_fields(cid, deadline=date(2027, 1, 1), prize_text=None)
    c = repo.get(cid)
    assert c.deadline == date(2027, 1, 1) and c.prize_text is None


def test_project_lifecycle(repo, raw):
    cid = repo.insert_contest(raw, "k")
    assert repo.get_project(cid) is None
    repo.create_project(cid, 99, [1, 2], {"deadline": "2026-12-17"})
    p = repo.get_project(cid)
    assert (p.channel_id, p.member_ids, p.event_ids, p.dates) == (
        99, [1, 2], [], {"deadline": "2026-12-17"})
    repo.update_project(cid, event_ids=[5], result="win")
    assert repo.get_project_by_channel(99).event_ids == [5]
    assert repo.get_project(cid).result == "win"
    assert repo.get_project_by_channel(1) is None


def test_llm_usage_since(repo):
    repo.add_llm_usage(10, 5)
    repo.add_llm_usage(1, 2)
    assert repo.llm_usage_since(datetime.now(KST) - timedelta(hours=1)) == (11, 7)
    assert repo.llm_usage_since(datetime.now(KST) + timedelta(hours=1)) == (0, 0)


def test_fixtures_status(repo, posted_id, confirmed_id, contest_id, posted_id_deadline_in_7_days):
    assert repo.get(posted_id).status == "posted"
    assert repo.get(confirmed_id).status == "confirmed"
    assert repo.get(contest_id).status == "stored"
    assert repo.get(posted_id_deadline_in_7_days).deadline == date(2026, 12, 12)


def test_llm_usage_since_handles_naive_and_aware():
    from datetime import datetime, timedelta, timezone

    from contest_radar.core.dates import KST
    from contest_radar.db import Repo

    r = Repo(":memory:")
    r.init_schema()
    r.add_llm_usage(10, 5)
    now_kst = datetime.now(KST)
    past_utc = (now_kst - timedelta(hours=1)).astimezone(timezone.utc)
    future_utc = (now_kst + timedelta(hours=1)).astimezone(timezone.utc)
    assert r.llm_usage_since(past_utc) == (10, 5)
    assert r.llm_usage_since(future_utc) == (0, 0)
    assert r.llm_usage_since(now_kst.replace(tzinfo=None) - timedelta(hours=1)) == (10, 5)


def test_recent_contests(repo, raw):
    cid = repo.insert_contest(raw, "k")
    assert [c.id for c in repo.recent_contests(90)] == [cid]
    repo._conn.execute("UPDATE contests SET created_at='2020-01-01T00:00:00.000000+09:00'")
    assert repo.recent_contests(90) == []


def test_contests_with_status(repo, raw):
    from dataclasses import replace as _r
    a = repo.insert_contest(raw, "a")
    b = repo.insert_contest(_r(raw, source_url="u2"), "b")
    repo.set_status(a, "stored")
    repo.set_status(b, "excluded")
    assert [c.id for c in repo.contests_with_status("stored")] == [a]


def test_mark_posted_sets_post_and_status_together(repo, raw):
    cid = repo.insert_contest(raw, "k")
    repo.set_status(cid, "ready")
    repo.mark_posted(cid, 11, 22)
    c = repo.get(cid)
    assert (c.forum_thread_id, c.card_message_id, c.status) == (11, 22, "posted")


def test_insert_and_read_poster_fields(repo, raw):
    cid = repo.insert_contest(
        replace(raw, image_url="https://example.com/p.png", popularity="조회 1,234",
                location="서울"), "k-poster")
    c = repo.get(cid)
    assert (c.image_url, c.popularity, c.location) == (
        "https://example.com/p.png", "조회 1,234", "서울")


def test_migrates_old_schema(tmp_path):
    import sqlite3

    from contest_radar.db import Repo

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE contests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, source_url TEXT NOT NULL,
        title TEXT NOT NULL, organizer TEXT, region TEXT NOT NULL, category_hint TEXT,
        deadline TEXT, event_start TEXT, event_end TEXT, prize_text TEXT,
        description TEXT NOT NULL, classification TEXT,
        status TEXT NOT NULL DEFAULT 'pending_classification',
        forum_thread_id INTEGER, card_message_id INTEGER, dedupe_key TEXT NOT NULL,
        created_at TEXT NOT NULL);
    INSERT INTO contests (source, source_url, title, region, description, dedupe_key, created_at)
    VALUES ('s', 'https://x', 't', 'domestic', 'd', 'k', '2026-12-01T09:00:00.000000+09:00');
    """)
    conn.commit()
    conn.close()
    repo = Repo(path)
    repo.init_schema()
    repo.init_schema()
    c = repo.get(1)
    assert (c.image_url, c.popularity, c.location) == (None, None, None)


def test_kv_delete(repo):
    repo.kv_set("role:보안", "5")
    repo.kv_delete("role:보안")
    assert repo.kv_get("role:보안") is None
    repo.kv_delete("role:보안")  # 없어도 오류 없음
