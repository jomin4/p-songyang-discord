from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from urllib.parse import urljoin

import httpx

from contest_radar.collectors.base import REGISTRY, polite_get
from contest_radar.core.dates import KST
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

# mlh.io는 www.mlh.com으로 리다이렉트되므로 처음부터 최종 호스트를 쓴다(robots.txt도 그쪽 것을 본다).
SEASON_URL = "https://www.mlh.com/seasons/{year}/events"
CATEGORY = "hackathon"
SEASON_START_MONTH = 8  # MLH 시즌은 8월쯤 시작해 이듬해 여름에 끝나고, 끝나는 해의 이름을 쓴다

_PAGE_DATA_RE = re.compile(r'<script data-page="app" type="application/json">(.*?)</script>', re.S)


def season_for(today: date) -> int:
    return today.year + 1 if today.month >= SEASON_START_MONTH else today.year


def season_url(year: int) -> str:
    return SEASON_URL.format(year=year)


def _kst_date(iso: str | None) -> date | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST).date()


def _build(ev: dict) -> RawContest:
    title = ev["name"].strip()
    focus = (ev.get("customFields") or {}).get("hackathon_focus") or []
    parts = [title, CATEGORY, ev.get("location") or "", ev.get("formatLabel") or "", *focus]
    return RawContest(
        source="mlh",
        source_url=ev.get("websiteUrl") or urljoin("https://www.mlh.com/", ev["url"]),
        title=title,
        organizer=ev.get("organizationName") or None,
        region="overseas",
        category_hint=CATEGORY,
        deadline=None,
        event_start=_kst_date(ev.get("startsAt")),
        event_end=_kst_date(ev.get("endsAt")),
        prize_text=None,
        description=" ".join(p for p in parts if p),
        location=" · ".join(p.strip() for p in (ev.get("formatLabel"), ev.get("location")) if p and p.strip())[:30] or None,
    )


def parse_season(html: str, today: date) -> list[RawContest]:
    m = _PAGE_DATA_RE.search(html)
    if not m:
        raise ValueError("MLH 페이지에서 이벤트 데이터를 찾지 못했다")
    events = json.loads(m.group(1))["props"]["upcomingEvents"]
    items: list[RawContest] = []
    for ev in events:
        try:
            item = _build(ev)
        except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
            log.warning("mlh: 항목 파싱 실패, 건너뜀: %s", ev.get("name"), exc_info=True)
            continue
        if item.event_end is None or item.event_end >= today:
            items.append(item)
    return items


class MlhCollector:
    name = "mlh"

    def __init__(self, season: int | None = None) -> None:
        self.season = season  # None이면 실행일 기준 현재 시즌

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        resp = await polite_get(client, season_url(self.season or season_for(today)))
        resp.raise_for_status()
        return parse_season(resp.text, today)


REGISTRY["mlh"] = lambda settings: MlhCollector()
