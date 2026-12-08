from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urljoin

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from contest_radar.collectors.base import REGISTRY, count_text, html_text, polite_get
from contest_radar.core.dates import parse_any_date
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

SITE = "https://www.contestkorea.com/sub/"
# 대회·공모전(int_gbn=1) 중 "학문•과학•IT" 분류(Txt_bcode=030310001) 목록. 한 페이지에 12건.
LIST_URL = SITE + "list.php?int_gbn=1&Txt_bcode=030310001"
MAX_PAGES = 2
_CLOSED_WORDS = ("마감", "종료")  # '마감임박'은 아직 접수 중이다


def list_url(page: int) -> str:
    return f"{LIST_URL}&page={page}"


def _text(node: Node | None) -> str:
    return html_text(node.html) if node is not None else ""


def _is_closed(condition: str) -> bool:
    return "임박" not in condition and any(w in condition for w in _CLOSED_WORDS)


def _build(li: Node, today: date) -> RawContest | None:
    link = li.css_first("div.title a")
    title = _text(link.css_first("span.txt")) if link else ""
    href = (link.attributes.get("href") if link else None) or ""
    if not title or not href:
        return None
    if _is_closed(_text(li.css_first("div.d-day span.condition"))):
        return None
    categories = [_text(c) for c in link.css("span.category")]
    organizer = _text(li.css_first("ul.host li.icon_1")).removeprefix("주최").lstrip(" .").strip()
    period = _text(li.css_first("span.step-1")).removeprefix("접수").strip()
    # 시작일은 몇 달 전일 수 있어 범위 전체 대신 끝 날짜만 읽는다.
    deadline = parse_any_date(re.split(r"[~∼]", period, maxsplit=1)[-1], today) if period else None
    if deadline is not None and deadline < today:
        return None
    category = ", ".join(c for c in categories if c) or None
    return RawContest(
        source="contestkorea",
        source_url=urljoin(SITE, href),
        title=title,
        organizer=organizer or None,
        region="domestic",
        category_hint=category,
        deadline=deadline,
        event_start=None,
        event_end=None,
        prize_text=None,
        description=f"{title} {category or ''} {organizer}".strip(),
        popularity=count_text(_text(li.css_first("span.icon_like")), "관심 {n}"),
    )


def parse_list(html: str, today: date) -> list[RawContest]:
    items: list[RawContest] = []
    for li in HTMLParser(html).css("div.list_style_2 > ul > li"):
        try:
            item = _build(li, today)
        except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
            log.warning("contestkorea: 항목 파싱 실패, 건너뜀", exc_info=True)
            continue
        if item is not None:
            items.append(item)
    return items


class ContestKoreaCollector:
    name = "contestkorea"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        items: dict[str, RawContest] = {}
        for page in range(1, MAX_PAGES + 1):
            resp = await polite_get(client, list_url(page))
            resp.raise_for_status()
            page_items = parse_list(resp.text, today)
            for it in page_items:
                items.setdefault(it.source_url, it)
        return list(items.values())


REGISTRY["contestkorea"] = lambda settings: ContestKoreaCollector()
