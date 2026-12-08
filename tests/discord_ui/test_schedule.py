from __future__ import annotations

from datetime import date, datetime

import pytest

from contest_radar.core.dates import KST
from contest_radar.discord_ui.schedule import (
    MODAL_FIELDS,
    ProjectDates,
    board_items,
    build_event_specs,
    parse_modal_dates,
    render_schedule_board,
)
from contest_radar.discord_ui.views import is_operator


def _values(**kw: str) -> dict[str, str]:
    keys = dict(zip(("deadline", "start", "end", "submission", "location"), MODAL_FIELDS))
    out = {label: "" for label in MODAL_FIELDS}
    out.update({keys[k]: v for k, v in kw.items()})
    return out


def test_non_operator_rejected():
    assert not is_operator([1, 2], 99) and is_operator([99], 99)


def test_modal_fields_exact():
    assert MODAL_FIELDS == ("접수 마감", "대회 시작", "대회 종료", "제출일", "장소/URL")


def test_event_specs_skip_past_and_missing():
    now = datetime(2026, 12, 5, 10, tzinfo=KST)
    d = ProjectDates(deadline=date(2026, 12, 4), event_start=date(2027, 1, 9), event_end=None,
                     submission=None, location=None)
    specs = build_event_specs("해킹방어대회", d, now)
    assert [s.name for s in specs] == ["[대회] 해킹방어대회"]
    assert specs[0].start == datetime(2027, 1, 9, 9, tzinfo=KST)
    assert specs[0].end == datetime(2027, 1, 9, 23, 59, tzinfo=KST)
    assert specs[0].location == "온라인"


def test_event_specs_all_three_and_range():
    now = datetime(2026, 12, 5, 10, tzinfo=KST)
    d = ProjectDates(date(2026, 12, 17), date(2026, 12, 20), date(2026, 12, 21),
                     date(2026, 12, 28), "서울 코엑스")
    specs = build_event_specs("T", d, now)
    assert [s.name for s in specs] == ["[접수 마감] T", "[대회] T", "[제출] T"]
    assert specs[0].start == datetime(2026, 12, 17, 9, tzinfo=KST)
    assert specs[0].end == datetime(2026, 12, 17, 23, 59, tzinfo=KST)
    assert specs[1].end == datetime(2026, 12, 21, 23, 59, tzinfo=KST)
    assert specs[2].start == datetime(2026, 12, 28, 9, tzinfo=KST)
    assert all(s.location == "서울 코엑스" and s.start.tzinfo is not None for s in specs)


def test_event_specs_today_after_nine_is_skipped():
    now = datetime(2026, 12, 5, 10, tzinfo=KST)
    d = ProjectDates(date(2026, 12, 5), None, None, None, None)
    assert build_event_specs("T", d, now) == []


def test_event_name_and_location_truncated():
    now = datetime(2026, 12, 5, 10, tzinfo=KST)
    d = ProjectDates(None, None, None, date(2027, 1, 2), "x" * 300)
    (spec,) = build_event_specs("가" * 200, d, now)
    assert len(spec.name) == 100 and spec.name.startswith("[제출] ")
    assert len(spec.location) <= 100


def test_modal_dates_invalid():
    with pytest.raises(ValueError, match="대회 시작"):
        parse_modal_dates({"접수 마감": "", "대회 시작": "13-45", "대회 종료": "", "제출일": "",
                           "장소/URL": ""}, date(2026, 12, 5))


@pytest.mark.parametrize("bad", ["내일", "2026/12/17", "12.17", "2026-02-30", "1217"])
def test_modal_dates_bad_formats(bad):
    with pytest.raises(ValueError, match="접수 마감"):
        parse_modal_dates(_values(deadline=bad), date(2026, 12, 5))


def test_modal_dates_empty_none_and_year_rollover():
    d = parse_modal_dates(_values(deadline="12-17", start="01-09", end="2027-01-10",
                                  location="  https://x.io  "), date(2026, 12, 5))
    assert d == ProjectDates(date(2026, 12, 17), date(2027, 1, 9), date(2027, 1, 10), None,
                             "https://x.io")
    assert parse_modal_dates(_values(), date(2026, 12, 5)) == ProjectDates(
        None, None, None, None, None)


def test_modal_end_before_start_rejected():
    with pytest.raises(ValueError, match="대회 종료"):
        parse_modal_dates(_values(start="2027-01-09", end="2027-01-08"), date(2026, 12, 5))


def test_project_dates_json_roundtrip():
    d = ProjectDates(date(2026, 12, 17), None, None, date(2026, 12, 28), "온라인")
    assert ProjectDates.from_json(d.to_json()) == d


def test_schedule_board_two_months():
    items = [(date(2026, 12, 17), "[접수 마감] A", [1]), (date(2027, 2, 1), "[대회] B", [2])]
    out = render_schedule_board(items, date(2026, 12, 5))
    assert "12.17 (목) [접수 마감] A — <@1>" in out and "B" not in out


def test_schedule_board_sorted_next_month_and_empty():
    items = [(date(2027, 1, 9), "[대회] C", [1, 2]), (date(2026, 12, 28), "[제출] D", [])]
    out = render_schedule_board(items, date(2026, 12, 5))
    assert out.splitlines() == ["12.28 (월) [제출] D", "01.09 (토) [대회] C — <@1> <@2>"]
    assert render_schedule_board([], date(2026, 12, 5)) == "예정된 일정이 없어요"


def test_board_items_from_dates():
    d = ProjectDates(date(2026, 12, 17), date(2026, 12, 20), date(2026, 12, 21), None, None)
    assert board_items("T", d, [1]) == [(date(2026, 12, 17), "[접수 마감] T", [1]),
                                        (date(2026, 12, 20), "[대회] T", [1])]
