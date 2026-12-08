from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from contest_radar.collectors.base import REGISTRY, count_text, html_text, https_url, polite_get
from contest_radar.core.dates import KST
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

JAMS_URL = "https://itch.io/jams/upcoming"
CATEGORY = "game jam"
OPEN_ENDED_DAYS = 180  # 이보다 긴 잼은 마감이 의미 없다(예: "10 years")

_DURATION_RE = re.compile(r"^(\d+)\s*(hour|day|week|month|year)s?$", re.IGNORECASE)
_UNIT_DAYS = {"hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}


def parse_duration(text: str | None) -> timedelta | None:
    m = _DURATION_RE.match((text or "").strip())
    if not m:
        return None
    return timedelta(days=int(m.group(1)) * _UNIT_DAYS[m.group(2).lower()])


def _text(node: Node | None) -> str:
    return html_text(node.html) if node is not None else ""


def _cover(jam: Node) -> str | None:
    img = jam.css_first("div.jam_cover img")
    if img is None:
        return None
    for part in (img.attributes.get("srcset") or "").split(","):
        bits = part.split()
        if len(bits) == 2 and bits[1] == "2x":
            return https_url(bits[0])
    return https_url(img.attributes.get("src"))


def _build(jam: Node) -> RawContest | None:
    link = jam.css_first("h3 a")
    href = (link.attributes.get("href") if link else None) or ""
    title = _text(link)
    if not title or not href:
        return None
    organizer = ", ".join(a for a in (_text(a) for a in jam.css("div.hosted_by a")) if a) or None
    start_dt = None
    countdown = jam.css_first("div.timestmap span.date_countdown")
    if countdown is not None:
        # title 속성이 UTC 기준 시작 시각이다("2026-12-05 23:00:00").
        raw = countdown.attributes.get("title") or ""
        start_dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    duration = parse_duration(_text(jam.css_first("span.date_duration")))
    event_start = start_dt.astimezone(KST).date() if start_dt else None
    event_end = deadline = None
    if start_dt and duration and duration <= timedelta(days=OPEN_ENDED_DAYS):
        event_end = deadline = (start_dt + duration).astimezone(KST).date()
    return RawContest(
        source="itchio",
        source_url=urljoin(JAMS_URL, href),
        title=title,
        organizer=organizer,
        region="overseas",
        category_hint=CATEGORY,
        deadline=deadline,
        event_start=event_start,
        event_end=event_end,
        prize_text=None,
        description=f"{title} {CATEGORY} {organizer or ''}".strip(),
        image_url=_cover(jam),
        popularity=count_text(_text(jam.css_first(".jam_stats .number")), "{n}명 참가"),
        location="온라인",
    )


def parse_jams(html: str) -> list[RawContest]:
    items: list[RawContest] = []
    for jam in HTMLParser(html).css("div.jam"):
        try:
            item = _build(jam)
        except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
            log.warning("itchio: 항목 파싱 실패, 건너뜀", exc_info=True)
            continue
        if item is not None:
            items.append(item)
    return items


class ItchioCollector:
    name = "itchio"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        resp = await polite_get(client, JAMS_URL)
        resp.raise_for_status()
        return parse_jams(resp.text)


REGISTRY["itchio"] = lambda settings: ItchioCollector()
