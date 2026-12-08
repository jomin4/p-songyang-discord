from contest_radar.core.text import dedupe_key, normalize_title, truncate


def test_truncate():
    assert truncate("가" * 2000, 1024) == "가" * 1023 + "…"
    assert truncate("abc", 5) == "abc" and truncate(None, 5) == ""


def test_normalize_title():
    assert normalize_title("제5회 2026 대학생 해킹방어대회") == "대학생 해킹방어대회"
    assert normalize_title("2026 대학생  해킹방어대회 (예선)") == "대학생 해킹방어대회"
    assert normalize_title("[KISA] Hackathon 3회") == "hackathon"


def test_dedupe_key():
    assert dedupe_key("제5회 해커톤", " KISA ") == dedupe_key("해커톤 (본선)", "kisa")
    assert dedupe_key("해커톤", None) != dedupe_key("해커톤", "KISA")
