from __future__ import annotations

import logging
import re
from datetime import date

import httpx

from contest_radar.collectors.base import REGISTRY, polite_get
from contest_radar.config import Settings
from contest_radar.core.dates import parse_kr_range
from contest_radar.core.text import truncate
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

DEV_EVENT_URL = "https://raw.githubusercontent.com/brave-people/Dev-Event/master/README.md"

_ITEM_RE = re.compile(r"^- __\[(.+)\]\((https?://\S+?)\)__\s*$")
_FIELD_RE = re.compile(r"^\s+- (분류|주최|접수|일시):\s*(.*?)\s*$")
_HEADING_RE = re.compile(r"^#{1,6}\s")
_PAST_HEADING = "지난 행사 기록"
# 분류 칸의 백틱 값 중 행사 유형을 나타내는 것들
_KIND_TAGS = ("해커톤", "컨퍼런스", "대회", "세미나", "모임", "교육", "공모전", "부트캠프")


def _location(tags: list[str]) -> str | None:
    offline = next((t for t in tags if t.startswith("오프라인")), None)
    if offline:
        m = re.match(r"오프라인\s*\((.+)\)", offline)
        return truncate(f"오프라인 · {m.group(1).strip()}", 30) if m else "오프라인"
    return "온라인" if "온라인" in tags else None


def _build(title: str, url: str, fields: dict[str, str], today: date) -> RawContest:
    tags = re.findall(r"`([^`]+)`", fields.get("분류", ""))
    kind = next((t for t in tags if t in _KIND_TAGS), None)
    deadline = event_start = event_end = None
    if "접수" in fields:
        _, deadline = parse_kr_range(fields["접수"], today)
    if "일시" in fields:
        event_start, event_end = parse_kr_range(fields["일시"], today)
    return RawContest(
        source="dev_event",
        source_url=url,
        title=title,
        organizer=fields.get("주최") or None,
        region="domestic",
        category_hint=kind,
        deadline=deadline,
        event_start=event_start,
        event_end=event_end,
        prize_text=None,
        description=" ".join([title, *tags]),
        location=_location(tags),
    )


def parse_readme(text: str, today: date) -> list[RawContest]:
    items: list[RawContest] = []
    current: tuple[str, str, dict[str, str]] | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        title, url, fields = current
        current = None
        try:
            items.append(_build(title, url, fields, today))
        except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
            log.warning("dev_event: 항목 파싱 실패, 건너뜀: %s", title, exc_info=True)

    for line in text.splitlines():
        if _HEADING_RE.match(line):
            flush()
            if _PAST_HEADING in line:
                break
            continue
        m = _ITEM_RE.match(line)
        if m:
            flush()
            current = (m.group(1), m.group(2), {})
            continue
        f = _FIELD_RE.match(line)
        if f and current is not None:
            current[2][f.group(1)] = f.group(2)
    flush()
    return items


class DevEventCollector:
    name = "dev_event"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        resp = await polite_get(client, DEV_EVENT_URL)
        resp.raise_for_status()
        return parse_readme(resp.text, today)


REGISTRY["dev_event"] = lambda settings: DevEventCollector()
