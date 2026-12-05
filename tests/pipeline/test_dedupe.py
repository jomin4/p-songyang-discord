from dataclasses import replace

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
    cand = replace(raw, title="해킹방어대회", organizer="타기관", source_url="https://o3")
    assert find_duplicate(repo, cand, 90) is None
