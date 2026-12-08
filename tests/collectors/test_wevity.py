from datetime import date

import pytest
from conftest import fixture_text

from contest_radar.collectors import wevity
from contest_radar.collectors.base import REGISTRY, RobotsDisallowed, make_client
from contest_radar.collectors.wevity import CATEGORY_IDS, WevityCollector, detail_url, list_url

TODAY = date(2026, 12, 5)
LIST_RE = r"^https://www\.wevity\.com/\?c=find&s=1&gub=1&cidx=(20|21|22)(&gp=\d+)?$"


def _routes(respx_mock, *, detail_589_status: int = 200, garbage: dict[str, str] | None = None):
    """garbage에 준 상세 페이지는 그 HTML로 응답한다(respx는 먼저 등록한 경로가 이기므로
    나중에 덮어 등록하면 안 된다)."""
    garbage = garbage or {}
    lst = respx_mock.get(url__regex=LIST_RE).respond(text=fixture_text("wevity_list.html"))
    d682 = respx_mock.get(detail_url("112682")).respond(text=fixture_text("wevity_detail_112682.html"))
    if "112589" in garbage:
        d589 = respx_mock.get(detail_url("112589")).respond(text=garbage["112589"])
    else:
        d589 = respx_mock.get(detail_url("112589")).respond(
            status_code=detail_589_status, text=fixture_text("wevity_detail_112589.html")
        )
    if "112601" in garbage:
        d601 = respx_mock.get(detail_url("112601")).respond(text=garbage["112601"])
    else:
        d601 = respx_mock.get(detail_url("112601")).respond(status_code=404)
    return lst, d682, d589, d601


async def _fetch(respx_mock, **kw):
    routes = _routes(respx_mock, **kw)
    async with make_client() as c:
        return await WevityCollector().fetch(c, TODAY), routes


async def test_parses_items_and_skips_closed(respx_mock):
    items, _ = await _fetch(respx_mock)
    assert len(items) == 3
    assert all(i.title and i.source_url.startswith("https://www.wevity.com/") for i in items)
    assert all(i.source == "wevity" and i.region == "domestic" for i in items)
    assert not any("AutoRAG" in i.title for i in items)  # 마감된 공고
    assert all(i.deadline is not None for i in items)


async def test_detail_page_gives_period_and_organizer(respx_mock):
    items, _ = await _fetch(respx_mock)
    by_title = {i.title: i for i in items}
    kvic = by_title["한국벤처투자 스타트업에 날개를 대국민 AI 영상 공모전"]
    assert kvic.deadline == date(2026, 12, 29)
    assert kvic.organizer == "한국벤처투자 / 한국벤처투자"
    assert kvic.category_hint.startswith("광고/마케팅") and "웹/모바일/IT" in kvic.category_hint
    assert kvic.prize_text == "총 상금 1천만원이하, 1등 상금 100만원"
    assert "모태펀드" in kvic.description
    # 연도를 넘기는 접수 기간
    newtake = next(i for i in items if i.title.startswith("뉴테이크"))
    assert newtake.deadline == date(2027, 1, 5)
    assert newtake.organizer == "뉴테이크 / ㈜스튜디오프리윌루전(AI-Kive)"


async def test_detail_failure_falls_back_to_list_dday(respx_mock):
    items, _ = await _fetch(respx_mock)
    esg = next(i for i in items if "사학연금" in i.title)
    assert esg.deadline == date(2026, 12, 9)  # 목록의 D-4
    assert esg.organizer == "사립학교교직원연금공단"


GARBAGE = "<html><body>처럼 깨진 마크업<ul class='cd-info-list'><li><span class='tit'>접수기간</span>알 수 없음</li>"


async def test_garbage_detail_html_falls_back_to_list(respx_mock):
    _, _, d589, d601 = _routes(respx_mock, garbage={"112601": GARBAGE, "112589": ""})
    async with make_client() as c:
        items = await WevityCollector().fetch(c, TODAY)
    assert d601.called and d589.called
    assert d601.calls.last.response.text == GARBAGE  # 깨진 HTML이 실제로 전달됐다
    assert d589.calls.last.response.text == ""
    esg = next(i for i in items if "사학연금" in i.title)
    assert esg.deadline == date(2026, 12, 9)
    assert len(items) == 3 and all(i.deadline is not None for i in items)


async def test_detail_parse_exception_does_not_fail_run(respx_mock, monkeypatch):
    _routes(respx_mock)

    def boom(html, today):
        raise ValueError("odd period")

    monkeypatch.setattr(wevity, "_parse_detail", boom)
    async with make_client() as c:
        items = await WevityCollector().fetch(c, TODAY)
    assert len(items) == 3 and all(i.deadline is not None for i in items)


async def test_detail_robots_disallowed_falls_back(respx_mock, monkeypatch):
    _routes(respx_mock)
    real = wevity.polite_get

    async def fake(client, url, **kw):
        if "gbn=viewok" in url:
            raise RobotsDisallowed(url)
        return await real(client, url, **kw)

    monkeypatch.setattr(wevity, "polite_get", fake)
    async with make_client() as c:
        items = await WevityCollector().fetch(c, TODAY)
    assert len(items) == 3
    esg = next(i for i in items if "사학연금" in i.title)
    assert esg.deadline == date(2026, 12, 9)


async def test_detail_requests_are_capped(respx_mock, monkeypatch):
    monkeypatch.setattr(wevity, "MAX_DETAILS", 1)
    _, (_, d682, d589, d601) = await _fetch(respx_mock)
    assert d682.called and not d589.called and not d601.called


def test_registered():
    import contest_radar.collectors.wevity  # noqa: F401
    assert "wevity" in REGISTRY


async def test_poster_fields_from_detail_and_list(respx_mock):
    items, _ = await _fetch(respx_mock)
    by_title = {i.title.strip(): i for i in items}
    new_take = next(i for t, i in by_title.items() if t.startswith("뉴테이크"))
    assert new_take.image_url == "https://www.wevity.com/upload/contest/20261126143746_93a6f375.jpg"
    assert new_take.popularity == "조회 46,599"
    assert new_take.location is None
    venture = next(i for t, i in by_title.items() if t.startswith("한국벤처투자"))
    assert venture.image_url == "https://www.wevity.com/upload/contest/20261202150740_e338f6c5.jpg"
    assert venture.popularity == "조회 8,200"


async def test_wevity_list_only_item_has_no_image(respx_mock):
    items, _ = await _fetch(respx_mock)
    list_only = next(i for i in items if i.source_url == detail_url("112601"))
    assert list_only.image_url is None and list_only.popularity is not None


def test_list_url_per_category():
    assert CATEGORY_IDS == (20, 21, 22)
    assert list_url(1, 21) == "https://www.wevity.com/?c=find&s=1&gub=1&cidx=21"
    assert list_url(2, 22) == "https://www.wevity.com/?c=find&s=1&gub=1&cidx=22&gp=2"
    assert list_url(1) == "https://www.wevity.com/?c=find&s=1&gub=1&cidx=20"


async def test_fetches_all_three_categories_without_duplicates(respx_mock):
    items, (lst, *_rest) = await _fetch(respx_mock)
    asked = {str(call.request.url).split('cidx=')[1].split('&')[0] for call in lst.calls}
    assert asked == {"20", "21", "22"}
    urls = [i.source_url for i in items]
    assert len(urls) == len(set(urls)) and urls
