from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta

import httpx

from contest_radar.collectors.base import REGISTRY, count_text, https_url, join_location, polite_get
from contest_radar.config import Settings
from contest_radar.core.dates import KST
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

CTFTIME_URL = "https://ctftime.org/api/v1/events/?limit=100&start={start}&finish={finish}"
_KOREA_RE = re.compile(r"korea|한국|대한민국", re.IGNORECASE)


def _kst_date(iso: str) -> date:
    return datetime.fromisoformat(iso).astimezone(KST).date()


def _build(e: dict) -> RawContest:
    location = (e.get("location") or "").strip()
    description = (e.get("description") or "").strip()
    if e.get("onsite") and location:
        description = f"{description} 장소: {location}".strip()
    korea = _KOREA_RE.search(description) or _KOREA_RE.search(location)
    start = _kst_date(e["start"])
    organizers = e.get("organizers") or []
    return RawContest(
        source="ctftime",
        source_url=e["ctftime_url"],
        title=e["title"],
        organizer=(organizers[0].get("name") if organizers else None) or None,
        region="domestic" if korea else "overseas",
        category_hint="ctf",
        deadline=start,
        event_start=start,
        event_end=_kst_date(e["finish"]),
        prize_text=None,
        description=description,
        image_url=https_url(e.get("logo")),
        popularity=count_text(e.get("participants"), "{n}팀"),
        location=(join_location("오프라인", location) if e.get("onsite") else "온라인"),
    )


class CtftimeCollector:
    name = "ctftime"

    def __init__(self, settings: Settings) -> None:
        self._window_days = settings.ctftime_window_days

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        start = datetime.combine(today, time.min, KST)
        finish = start + timedelta(days=self._window_days)
        url = CTFTIME_URL.format(start=int(start.timestamp()), finish=int(finish.timestamp()))
        resp = await polite_get(client, url)
        resp.raise_for_status()
        items: list[RawContest] = []
        for e in resp.json():
            if not (e.get("weight") or 0) > 0:
                continue
            try:
                items.append(_build(e))
            except Exception:
                log.warning("ctftime: 항목 파싱 실패, 건너뜀: %s", e.get("title"), exc_info=True)
        return items


REGISTRY["ctftime"] = lambda settings: CtftimeCollector(settings)
