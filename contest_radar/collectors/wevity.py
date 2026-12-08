from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

from contest_radar.collectors.base import REGISTRY, count_text, html_text, https_url, polite_get
from contest_radar.core.dates import parse_kr_range
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

BASE = "https://www.wevity.com/"
# 위비티 분야 목록: 20=웹/모바일/IT, 21=게임/소프트웨어, 22=과학/공학. 페이지는 gp 파라미터다.
CATEGORY_IDS = (20, 21, 22)
LIST_URL = BASE + "?c=find&s=1&gub=1&cidx=20"  # 상세 페이지 주소의 기준(분야와 상관없이 열린다)
MAX_LIST_PAGES = 2  # 분야마다
MAX_DETAILS = 15  # 한 번 실행에서 상세 페이지 요청 수 상한
DESCRIPTION_LIMIT = 1000

_IX_RE = re.compile(r"[?&]ix=(\d+)")
_DDAY_RE = re.compile(r"D-(\d+)")


def list_url(page: int, cidx: int = 20) -> str:
    url = f"{BASE}?c=find&s=1&gub=1&cidx={cidx}"
    return url if page == 1 else f"{url}&gp={page}"


def detail_url(ix: str) -> str:
    return f"{LIST_URL}&gbn=viewok&gp=1&ix={ix}"


@dataclass
class _ListItem:
    ix: str
    title: str
    organizer: str | None
    category: str | None
    dday: int | None  # 마감까지 남은 일수(목록의 D-N)
    views: str | None = None  # 목록의 조회수 문구


def _text(node: Node | None) -> str:
    return html_text(node.html) if node is not None else ""


def parse_list(html: str) -> list[_ListItem]:
    """마감되지 않은 공고만 돌려준다."""
    items: list[_ListItem] = []
    for li in HTMLParser(html).css("ul.list > li"):
        link = li.css_first("div.tit a")
        m = _IX_RE.search(link.attributes.get("href") or "") if link else None
        if link is None or m is None:
            continue  # 머리글 행
        if li.css_first("span.dday.end") is not None:
            continue
        for span in link.css("span"):
            span.decompose()
        sub = _text(li.css_first("div.sub-tit")).removeprefix("분야 :").strip()
        d = _DDAY_RE.search(_text(li.css_first("div.day")))
        items.append(
            _ListItem(
                ix=m.group(1),
                title=_text(link),
                organizer=_text(li.css_first("div.organ")) or None,
                category=sub or None,
                dday=int(d.group(1)) if d else None,
                views=count_text(_text(li.css_first("div.read")), "조회 {n}"),
            )
        )
    return items


def _parse_detail(html: str, today: date) -> dict:
    tree = HTMLParser(html)
    info: dict[str, str] = {}
    for li in tree.css("ul.cd-info-list > li"):
        label = li.css_first("span.tit")
        if label is None:
            continue
        key = _text(label)
        value = _text(li).removeprefix(key).strip()
        # 접수기간 칸에는 "D-24" 같은 남은 일수가 같이 들어 있다.
        info[key] = re.sub(r"\s*D[-+]\d+$", "", value) if key == "접수기간" else value
    _, deadline = parse_kr_range(info.get("접수기간", ""), today)
    prizes = [f"{k} {info[k]}" for k in ("총 상금", "1등 상금") if info.get(k)]
    thumb = tree.css_first("div.cd-area .thumb img")
    return {
        "image_url": https_url(thumb.attributes.get("src") if thumb else None, BASE),
        "deadline": deadline,
        "organizer": info.get("주최/주관") or None,
        "prize_text": ", ".join(prizes) or None,
        "body": _text(tree.css_first("#viewContents")),
    }


def _build(item: _ListItem, detail: dict | None, today: date) -> RawContest:
    detail = detail or {}
    deadline = detail.get("deadline")
    if deadline is None and item.dday is not None:
        deadline = today + timedelta(days=item.dday)
    return RawContest(
        source="wevity",
        source_url=detail_url(item.ix),
        title=item.title,
        organizer=detail.get("organizer") or item.organizer,
        region="domestic",
        category_hint=item.category,
        deadline=deadline,
        event_start=None,
        event_end=None,
        prize_text=detail.get("prize_text"),
        description=f"{item.title} {item.category or ''} {detail.get('body', '')}"[
            :DESCRIPTION_LIMIT
        ].strip(),
        image_url=detail.get("image_url"),
        popularity=item.views,
    )


class WevityCollector:
    name = "wevity"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        found: dict[str, _ListItem] = {}  # 여러 분야에 걸친 공고는 한 번만
        for cidx in CATEGORY_IDS:
            for page in range(1, MAX_LIST_PAGES + 1):
                resp = await polite_get(client, list_url(page, cidx))
                resp.raise_for_status()
                page_items = parse_list(resp.text)
                for it in page_items:
                    found.setdefault(it.ix, it)
                if not page_items:
                    break
        items: list[RawContest] = []
        for n, it in enumerate(found.values()):
            detail = None
            if n < MAX_DETAILS:
                try:
                    r = await polite_get(client, detail_url(it.ix))
                    r.raise_for_status()
                    detail = _parse_detail(r.text, today)
                except Exception:  # HTTP 오류, robots 차단, 마크업 변경 모두 목록 정보로 대체한다
                    log.warning("wevity: 상세 페이지 실패, 목록 정보만 사용: %s", it.ix, exc_info=True)
            try:
                items.append(_build(it, detail, today))
            except Exception:
                log.warning("wevity: 항목 파싱 실패, 건너뜀: %s", it.ix, exc_info=True)
        return items


REGISTRY["wevity"] = lambda settings: WevityCollector()
