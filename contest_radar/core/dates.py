from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

_PAST_GRACE_DAYS = 60
_DATE_RE = re.compile(r"(?:(\d{4})\s*[./-]\s*)?(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)")


def today_kst() -> date:
    return datetime.now(KST).date()


def _clean(text: str) -> str:
    # 요일 표기("(월)")는 실제 요일과 어긋날 수 있어 무시한다.
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"(\d)\s*년\s*", r"\1.", text)
    text = re.sub(r"(\d)\s*월\s*", r"\1.", text)
    return text.replace("일", " ")


def _first_date(text: str, today: date) -> tuple[date | None, bool]:
    """첫 날짜와 (연도가 명시되었는지)를 돌려준다."""
    m = _DATE_RE.search(_clean(text))
    if not m:
        return None, False
    year_s, mo, d = m.groups()
    try:
        if year_s:
            return date(int(year_s), int(mo), int(d)), True
        by_year: dict[int, date] = {}
        for y in (today.year - 1, today.year, today.year + 1):
            try:
                by_year[y] = date(y, int(mo), int(d))
            except ValueError:  # 윤일 등
                pass
        if not by_year:
            return None, False
        cand = min(by_year.values(), key=lambda c: abs((c - today).days))
        if cand < today - timedelta(days=_PAST_GRACE_DAYS):
            cand = by_year.get(cand.year + 1, cand)
        return cand, False
    except ValueError:
        return None, False


def parse_any_date(text: str, today: date) -> date | None:
    return _first_date(text, today)[0]


def parse_kr_range(text: str, today: date) -> tuple[date | None, date | None]:
    parts = re.split(r"[~∼–—]", text, maxsplit=1)
    if len(parts) == 1:
        # 띄어 쓴 하이픈은 왼쪽에 날짜가 있을 때만 범위 구분자로 본다.
        left, sep, right = text.partition(" - ")
        if sep and parse_any_date(left, today):
            parts = [left, right]
    if len(parts) == 1:
        d = parse_any_date(text, today)
        return (d, d) if d else (None, None)
    start, _ = _first_date(parts[0], today)
    end, end_explicit = _first_date(parts[1], today)
    if start and end and end < start and not end_explicit:
        try:
            end = end.replace(year=end.year + 1)
        except ValueError:
            end = None
    return start, end


def dday(target: date | None, today: date) -> str:
    if target is None:
        return "-"
    n = (target - today).days
    if n < 0:
        return "마감"
    return "D-DAY" if n == 0 else f"D-{n}"
