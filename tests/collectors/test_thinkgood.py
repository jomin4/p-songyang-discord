import json
from datetime import date

import pytest
from conftest import fixture_json

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.thinkgood import LIST_URL, ThinkgoodCollector

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock):
    route = respx_mock.post(LIST_URL).respond(json=fixture_json("thinkgood.json"))
    async with make_client() as c:
        return await ThinkgoodCollector().fetch(c, TODAY), route


async def test_parses_items_and_skips_ended(respx_mock):
    items, _ = await _fetch(respx_mock)
    titles = [i.title for i in items]
    assert len(items) >= 3
    assert not any("로컬AI그라운드" in t for t in titles)  # process=END는 건너뛴다
    for i in items:
        assert i.title and i.source_url.startswith("https://www.thinkcontest.com/")
        assert i.source == "thinkgood" and i.region == "domestic"
    assert any(i.deadline is not None for i in items)


async def test_field_mapping(respx_mock):
    items, _ = await _fetch(respx_mock)
    first = items[0]
    assert first.source_url == (
        "https://www.thinkcontest.com/thinkgood/user/contest/view.do?contest_pk=113440"
    )
    assert first.organizer == "서울대학교 앵커사업단"
    assert first.category_hint == "과학"
    assert first.deadline == date(2026, 12, 14)
    assert first.prize_text == "100만원"
    assert first.description.startswith(first.title) and "<" not in first.description
    upcoming = items[1]
    assert upcoming.deadline == date(2027, 2, 8)
    assert upcoming.prize_text is None  # 빈 문자열은 None
    assert upcoming.category_hint == "게임/소프트웨어, 과학"


async def test_requests_it_and_science_fields_for_open_contests(respx_mock):
    _, route = await _fetch(respx_mock)
    body = json.loads(route.calls[0].request.content)
    assert body["contest_field"] == "CCFD002|CCFD003"  # 게임/소프트웨어 | 과학
    assert body["searchStatus"] == "Y" and body["currentPageNo"] == 1


async def test_stops_paging_when_page_has_no_open_contests(respx_mock):
    ended = {"status": 1, "listJsonData": [{"contest_pk": 1, "program_nm": "x", "process": "END"}]}
    route = respx_mock.post(LIST_URL).respond(json=ended)
    async with make_client() as c:
        assert await ThinkgoodCollector().fetch(c, TODAY) == []
    assert route.call_count == 1


def test_registered():
    import contest_radar.collectors.thinkgood  # noqa: F401
    assert "thinkgood" in REGISTRY
