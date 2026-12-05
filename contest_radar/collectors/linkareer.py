from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime

import httpx

from contest_radar.collectors.base import REGISTRY, polite_post
from contest_radar.core.dates import KST
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

GRAPHQL_URL = "https://api.linkareer.com/graphql"
ACTIVITY_URL = "https://linkareer.com/activity/{id}"
# 링커리어 공모전(activityTypeID 3)의 "과학/공학" 카테고리. IT·SW 공모전도 이 카테고리에 올라온다.
ACTIVITY_TYPE_ID = "3"
CATEGORY_IDS = ["35"]
PAGE_SIZE = 20
DESCRIPTION_LIMIT = 1500

# 목록 페이지(https://linkareer.com/list/contest)가 부르는 activities 쿼리와 같은 필터다.
QUERY = """
query {
  activities(
    filterBy: {activityTypeID: "%s", categoryIDs: %s, status: OPEN},
    orderBy: {direction: DESC, field: RECENT},
    pagination: {page: 1, pageSize: %d}
  ) {
    nodes {
      id title organizationName recruitStartAt recruitCloseAt
      categories { id name }
      benefits { name }
      detailText { text }
    }
  }
}
""" % (ACTIVITY_TYPE_ID, json.dumps(CATEGORY_IDS), PAGE_SIZE)


def _plain_text(html: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def _kst_date(ms: int | None) -> date | None:
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, KST).date()


def _build(node: dict) -> RawContest:
    title = node["title"].strip()
    categories = ", ".join(c["name"] for c in node.get("categories") or [])
    benefits = ", ".join(b["name"] for b in node.get("benefits") or [])
    body = _plain_text((node.get("detailText") or {}).get("text"))
    return RawContest(
        source="linkareer",
        source_url=ACTIVITY_URL.format(id=node["id"]),
        title=title,
        organizer=node.get("organizationName") or None,
        region="domestic",
        category_hint=categories or None,
        deadline=_kst_date(node.get("recruitCloseAt")),
        event_start=None,
        event_end=None,
        prize_text=benefits or None,
        description=f"{title} {body}"[:DESCRIPTION_LIMIT].strip(),
    )


class LinkareerCollector:
    name = "linkareer"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        payload = {"query": QUERY}
        resp = await polite_post(client, GRAPHQL_URL, json=payload)
        resp.raise_for_status()
        data = resp.json()
        if data.get("errors"):
            raise RuntimeError(f"linkareer GraphQL error: {data['errors'][0].get('message')}")
        items: list[RawContest] = []
        for node in data["data"]["activities"]["nodes"]:
            try:
                items.append(_build(node))
            except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
                log.warning("linkareer: 항목 파싱 실패, 건너뜀: %s", node.get("id"), exc_info=True)
        return items


REGISTRY["linkareer"] = lambda settings: LinkareerCollector()
