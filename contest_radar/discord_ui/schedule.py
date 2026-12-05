"""확정 일정: 모달 입력 파싱, 서버 이벤트 명세, `#일정` 보드 문구(순수 함수)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from contest_radar.core.dates import KST, parse_any_date
from contest_radar.core.text import truncate

# 모달 입력 칸(라벨 = values 키). 순서가 화면 순서다.
F_DEADLINE, F_START, F_END, F_SUBMISSION, F_LOCATION = (
    "접수 마감", "대회 시작", "대회 종료", "제출일", "장소/URL")
MODAL_FIELDS = (F_DEADLINE, F_START, F_END, F_SUBMISSION, F_LOCATION)

DEFAULT_LOCATION = "온라인"
EVENT_NAME_LIMIT = 100
EVENT_LOCATION_LIMIT = 100
_DAY_START = time(9, 0)
_DAY_END = time(23, 59)
_WEEKDAYS = "월화수목금토일"
_DATE_FORMAT = re.compile(r"(?:\d{4}-)?\d{1,2}-\d{1,2}")


@dataclass
class ProjectDates:
    deadline: date | None
    event_start: date | None
    event_end: date | None
    submission: date | None
    location: str | None

    def to_json(self) -> dict[str, Any]:
        def iso(d: date | None) -> str | None:
            return d.isoformat() if d else None
        return {"deadline": iso(self.deadline), "event_start": iso(self.event_start),
                "event_end": iso(self.event_end), "submission": iso(self.submission),
                "location": self.location}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ProjectDates:
        def d(key: str) -> date | None:
            v = data.get(key)
            return date.fromisoformat(v) if v else None
        return cls(d("deadline"), d("event_start"), d("event_end"), d("submission"),
                   data.get("location"))


def _parse_field(name: str, raw: str, today: date) -> date | None:
    s = raw.strip()
    if not s:
        return None
    if not _DATE_FORMAT.fullmatch(s):
        raise ValueError(name)
    parsed = parse_any_date(s, today)  # MM-DD는 가장 가까운 연도(연말이면 다음 해)로
    if parsed is None:
        raise ValueError(name)
    return parsed


def parse_modal_dates(values: dict[str, str], today: date) -> ProjectDates:
    """빈 칸은 None. 날짜는 `YYYY-MM-DD` 또는 `MM-DD`. 잘못된 칸은 `ValueError(칸 이름)`."""
    deadline = _parse_field(F_DEADLINE, values.get(F_DEADLINE, ""), today)
    start = _parse_field(F_START, values.get(F_START, ""), today)
    end = _parse_field(F_END, values.get(F_END, ""), today)
    submission = _parse_field(F_SUBMISSION, values.get(F_SUBMISSION, ""), today)
    if start and end and end < start:
        raise ValueError(F_END)
    location = values.get(F_LOCATION, "").strip() or None
    return ProjectDates(deadline, start, end, submission, location)


@dataclass
class EventSpec:
    name: str
    start: datetime
    end: datetime
    location: str


def _at(d: date, t: time) -> datetime:
    return datetime.combine(d, t, tzinfo=KST)


def build_event_specs(title: str, d: ProjectDates, now: datetime) -> list[EventSpec]:
    """접수 마감·대회·제출 이벤트. 날짜가 없거나 시작이 `now`보다 과거면 만들지 않는다."""
    location = truncate(d.location or DEFAULT_LOCATION, EVENT_LOCATION_LIMIT)
    raw: list[tuple[str, date | None, date | None]] = [
        ("[접수 마감]", d.deadline, d.deadline),
        ("[대회]", d.event_start, d.event_end or d.event_start),
        ("[제출]", d.submission, d.submission),
    ]
    out: list[EventSpec] = []
    for prefix, first, last in raw:
        if first is None or last is None:
            continue
        start = _at(first, _DAY_START)
        if start < now:
            continue
        out.append(EventSpec(truncate(f"{prefix} {title}", EVENT_NAME_LIMIT), start,
                             _at(last, _DAY_END), location))
    return out


def board_items(title: str, d: ProjectDates,
                member_ids: list[int]) -> list[tuple[date, str, list[int]]]:
    """한 프로젝트의 보드 항목(대회는 시작일에 한 줄)."""
    pairs = [("[접수 마감]", d.deadline), ("[대회]", d.event_start), ("[제출]", d.submission)]
    return [(day, f"{prefix} {title}", list(member_ids)) for prefix, day in pairs if day]


def _month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def render_schedule_board(items: list[tuple[date, str, list[int]]], today: date) -> str:
    """이번 달과 다음 달 일정을 날짜순으로. 예: `12.17 (목) [접수 마감] 제목 — <@1> <@2>`."""
    this = _month_index(today)
    keep = sorted((it for it in items if this <= _month_index(it[0]) <= this + 1),
                  key=lambda it: (it[0], it[1]))
    if not keep:
        return "예정된 일정이 없어요"
    lines = []
    for day, label, members in keep:
        line = f"{day:%m.%d} ({_WEEKDAYS[day.weekday()]}) {label}"
        if members:
            line += " — " + " ".join(f"<@{m}>" for m in members)
        lines.append(line)
    return "\n".join(lines)
