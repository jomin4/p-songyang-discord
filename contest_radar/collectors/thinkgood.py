from __future__ import annotations

import logging
from datetime import date

import httpx

from contest_radar.collectors.base import REGISTRY, html_text, polite_post
from contest_radar.core.dates import parse_kr_range
from contest_radar.models import RawContest

log = logging.getLogger(__name__)

# 씽굿의 공식 도메인은 thinkcontest.com이다(thinkgood.co.kr은 다른 회사 사이트).
LIST_URL = "https://www.thinkcontest.com/thinkgood/user/contest/subList.do"
VIEW_URL = "https://www.thinkcontest.com/thinkgood/user/contest/view.do?contest_pk={pk}"
# 목록 페이지(/thinkgood/user/contest/index.do)가 부르는 subList.do와 같은 요청.
# 분야 코드: CCFD002 게임/소프트웨어, CCFD003 과학
CONTEST_FIELDS = "CCFD002|CCFD003"
MAX_PAGES = 3
DESCRIPTION_LIMIT = 1000
_ENDED = "END"


def _build(row: dict, today: date) -> RawContest:
    title = (row["program_nm"] or "").strip()
    _, deadline = parse_kr_range(row.get("receive_period") or "", today)
    body = html_text(row.get("competition_syllabus"))
    keyword = row.get("keyword") or ""
    return RawContest(
        source="thinkgood",
        source_url=VIEW_URL.format(pk=row["contest_pk"]),
        title=title,
        organizer=(row.get("host_company") or "").strip() or None,
        region="domestic",
        category_hint=row.get("contest_field_nm") or None,
        deadline=deadline,
        event_start=None,
        event_end=None,
        prize_text=(row.get("prize_money") or "").strip() or None,
        description=f"{title} {keyword} {body}"[:DESCRIPTION_LIMIT].strip(),
    )


class ThinkgoodCollector:
    name = "thinkgood"

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]:
        items: dict[int, RawContest] = {}
        for page in range(1, MAX_PAGES + 1):
            payload = {
                "recordsPerPage": 10,
                "currentPageNo": page,
                "contest_field": CONTEST_FIELDS,
                "host_organ": "",
                "enter_qualified": "",
                "award_size": "",
                "searchStatus": "Y",
                "sidx": "",
                "sord": "",
            }
            resp = await polite_post(client, LIST_URL, json=payload)
            resp.raise_for_status()
            rows = resp.json().get("listJsonData") or []
            open_rows = [r for r in rows if r.get("process") != _ENDED]
            if not open_rows:
                break  # 마감된 공고만 남은 페이지부터는 더 볼 필요가 없다
            for row in open_rows:
                try:
                    items.setdefault(row["contest_pk"], _build(row, today))
                except Exception:  # 항목 하나가 깨져도 나머지는 계속 처리한다
                    log.warning("thinkgood: 항목 파싱 실패, 건너뜀: %s", row.get("contest_pk"), exc_info=True)
        return list(items.values())


REGISTRY["thinkgood"] = lambda settings: ThinkgoodCollector()
