from __future__ import annotations

import logging
import re
from datetime import date

import httpx

from contest_radar.collectors.base import (
    REGISTRY,
    count_text,
    https_url,
    join_location,
    location_label,
    polite_get,
)
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

DEVPOST_URL = "https://devpost.com/api/hackathons?status[]=upcoming&status[]=open&page={page}"
MAX_PAGES = 3

_TAG_RE = re.compile(r"<[^>]+>")
_END_RE = re.compile(r"^(?:([A-Za-z]{3,9})\.?\s+)?(\d{1,2})(?:\s*,\s*(\d{4}))?$")
_START_RE = re.compile(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:\s*,\s*(\d{4}))?$")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _month(name: str) -> int | None:
    return _MONTHS.get(name[:3].lower())


def strip_tags(html: str | None) -> str | None:
    if not html:
        return None
    text = re.sub(r"\s+", " ", _TAG_RE.sub("", html)).strip()
    return text or None


def parse_submission_end(text: str | None, today: date) -> date | None:
    """'Dec 01 - Jan 15, 2027', 'Nov 20 - 30, 2026', 'Nov 11, 2026 - Jan 11, 2027'의 끝 날짜.

    연도가 없으면 시작일 기준으로 맞추고, 끝이 시작보다 앞서면 다음 해로 본다.
    해석할 수 없으면 None.
    """
    if not text:
        return None
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", text.strip())]
    if len(parts) != 2:
        return None
    s, e = _START_RE.match(parts[0]), _END_RE.match(parts[1])
    if not s or not e:
        return None
    s_mon = _month(s.group(1))
    e_mon = _month(e.group(1)) if e.group(1) else s_mon
    if s_mon is None or e_mon is None:
        return None
    try:
        e_year = int(e.group(3)) if e.group(3) else None
        s_year = int(s.group(3)) if s.group(3) else (e_year if e_year and e_mon >= s_mon else None)
        if s_year is None:
            s_year = (e_year - 1) if e_year else today.year
        start = date(s_year, s_mon, int(s.group(2)))
        if e_year is None:
            e_year = s_year
        end = date(e_year, e_mon, int(e.group(2)))
        if end < start and not e.group(3):
            end = date(e_year + 1, e_mon, int(e.group(2)))
    except ValueError:
        return None
    return end


def _location(raw: str | None) -> str | None:
    place = (raw or "").strip()
    if not place:
        return None
    label = location_label(place)
    return label if label != place else join_location("오프라인", place)


def _build(h: dict, today: date) -> RawContest:
    prize = strip_tags(h.get("prize_amount"))
    if prize in ("$0", "0"):
        prize = None
    themes = [t["name"] for t in h.get("themes") or [] if t.get("name")]
    return RawContest(
        source="devpost",
        source_url=h["url"],
        title=h["title"],
        organizer=(h.get("organization_name") or "").strip() or None,
        region="overseas",
        category_hint="hackathon",
        deadline=parse_submission_end(h.get("submission_period_dates"), today),
        event_start=None,
        event_end=None,
        prize_text=prize,
        description=", ".join(themes),
        image_url=https_url(h.get("thumbnail_url")),
        popularity=count_text(h.get("registrations_count"), "{n}명 등록"),
        location=_location((h.get("displayed_location") or {}).get("location")),
    )


class DevpostCollector:
    name = "devpost"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        items: list[RawContest] = []
        for page in range(1, MAX_PAGES + 1):
            resp = await polite_get(client, DEVPOST_URL.format(page=page))
            resp.raise_for_status()
            hackathons = resp.json().get("hackathons") or []
            if not hackathons:
                break
            for h in hackathons:
                try:
                    items.append(_build(h, today))
                except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
                    log.warning("devpost: 항목 파싱 실패, 건너뜀: %s", h.get("title"), exc_info=True)
        return items


REGISTRY["devpost"] = lambda settings: DevpostCollector()
