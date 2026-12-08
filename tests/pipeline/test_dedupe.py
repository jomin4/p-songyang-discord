from dataclasses import replace
from datetime import date

from contest_radar.pipeline.dedupe import find_duplicate


def test_duplicate_by_title(repo, raw):
    repo.insert_contest(replace(raw, title="제5회 2026 대학생 해킹방어대회", organizer="KISA"), "x")
    dup = replace(raw, title="2026 대학생 해킹방어대회 (예선)", organizer="KISA",
                  source_url="https://other")
    assert find_duplicate(repo, dup, 90) is not None
    assert find_duplicate(repo, replace(dup, title="AI 아이디어 공모전"), 90) is None


def test_duplicate_by_url(repo, raw):
    repo.insert_contest(raw, "x")
    other = replace(raw, title="완전히 다른 제목", organizer="다른곳")
    assert find_duplicate(repo, other, 90) is not None


def test_no_organizer_compares_recent(repo, raw):
    repo.insert_contest(replace(raw, title="2026 해킹방어대회", organizer="KISA"), "x")
    cand = replace(raw, title="해킹방어대회", organizer=None, source_url="https://o2")
    assert find_duplicate(repo, cand, 90) is not None


def test_different_organizer_not_duplicate(repo, raw):
    repo.insert_contest(replace(raw, title="해킹방어대회", organizer="KISA"), "x")
    cand = replace(raw, title="해킹방어대회", organizer="타기관", source_url="https://o3",
                   deadline=date(2027, 1, 30))
    assert find_duplicate(repo, cand, 90) is None


def test_aggregator_organizer_formats_match(repo, raw):
    # 수집처마다 주최 표기가 달라도(약칭 포함, '/'로 이어 붙임, (주) 표기) 같은 공고로 본다.
    repo.insert_contest(replace(raw, title="2026 대학생 해킹방어대회", organizer="KISA"), "x")
    for org in ["한국인터넷진흥원(KISA)", "KISA / 과학기술정보통신부", "kisa"]:
        cand = replace(raw, title="2026 대학생 해킹방어대회", organizer=org,
                       source_url=f"https://agg/{org}", deadline=date(2027, 1, 30))
        assert find_duplicate(repo, cand, 90) is not None, org
    repo.insert_contest(replace(raw, title="AI 아이디어 경진대회", organizer="(주)테스트랩",
                                source_url="https://t1"), "y")
    cand = replace(raw, title="AI 아이디어 경진대회", organizer="테스트랩 주식회사",
                   source_url="https://t2", deadline=date(2027, 1, 30))
    assert find_duplicate(repo, cand, 90) is not None


def test_same_deadline_overrides_organizer_mismatch(repo, raw):
    repo.insert_contest(replace(raw, title="해킹방어대회", organizer="KISA"), "x")
    cand = replace(raw, title="해킹방어대회", organizer="과학기술정보통신부", source_url="https://o4")
    assert find_duplicate(repo, cand, 90) is not None  # 마감일이 같다


def test_existing_without_organizer_matches(repo, raw):
    repo.insert_contest(replace(raw, title="해킹방어대회", organizer=None), "x")
    cand = replace(raw, title="해킹방어대회", organizer="KISA", source_url="https://o5",
                   deadline=date(2027, 1, 30))
    assert find_duplicate(repo, cand, 90) is not None
