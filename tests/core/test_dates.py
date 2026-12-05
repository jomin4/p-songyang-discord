from datetime import date

from contest_radar.core.dates import dday, parse_any_date, parse_kr_range, today_kst

T = date(2026, 12, 5)


def test_basic_ranges():
    assert parse_kr_range("12. 01(월) ~ 12. 15(월)", T) == (date(2026, 12, 1), date(2026, 12, 15))
    assert parse_kr_range("2026.12.01 ~ 2026.12.15", T) == (date(2026, 12, 1), date(2026, 12, 15))
    assert parse_kr_range("~ 12/15", T) == (None, date(2026, 12, 15))


def test_year_rollover():
    assert parse_kr_range("12. 20(일) ~ 01. 15(목)", T) == (date(2026, 12, 20), date(2027, 1, 15))
    assert parse_kr_range("01. 03 ~ 01. 20", T) == (date(2027, 1, 3), date(2027, 1, 20))


def test_recent_past_stays_in_year():
    assert parse_kr_range("11. 20 ~ 12. 10", T) == (date(2026, 11, 20), date(2026, 12, 10))


def test_unparseable_returns_none():
    assert parse_kr_range("상시 모집", T) == (None, None)
    assert parse_kr_range("", T) == (None, None)
    assert parse_kr_range("13. 45 ~ 99. 99", T) == (None, None)
    assert parse_any_date("미정", T) is None


def test_parse_any_date():
    assert parse_any_date("2026년 12월 9일", T) == date(2026, 12, 9)
    assert parse_any_date("12/15", T) == date(2026, 12, 15)


def test_dday():
    assert dday(date(2026, 12, 17), T) == "D-12" and dday(T, T) == "D-DAY"
    assert dday(date(2026, 12, 1), T) == "마감" and dday(None, T) == "-"


def test_today_kst_is_date():
    assert isinstance(today_kst(), date)


def test_year_inference_in_january():
    assert parse_kr_range("12. 20 ~ 01. 15", date(2027, 1, 10)) == (
        date(2026, 12, 20), date(2027, 1, 15))


def test_spaced_hyphen_range():
    assert parse_kr_range("12.01 - 12.15", T) == (date(2026, 12, 1), date(2026, 12, 15))


def test_spaced_hyphen_without_left_date_is_single_date():
    assert parse_kr_range("공모전 - 12.15 마감", T) == (date(2026, 12, 15), date(2026, 12, 15))
