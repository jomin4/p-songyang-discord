from datetime import date

from conftest import fixture_text

from contest_radar.collectors import contestkorea
from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.contestkorea import ContestKoreaCollector, list_url

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock):
    route = respx_mock.get(url__startswith="https://www.contestkorea.com/sub/list.php").respond(
        text=fixture_text("contestkorea_list.html")
    )
    async with make_client() as c:
        return await ContestKoreaCollector().fetch(c, TODAY), route


async def test_parses_items_and_skips_closed(respx_mock):
    items, _ = await _fetch(respx_mock)
    titles = [i.title for i in items]
    assert len(items) == 5
    assert not any("전통의례" in t for t in titles)  # 캠페인마감
    for i in items:
        assert i.title and i.source_url.startswith("https://www.contestkorea.com/sub/view.php?")
        assert i.source == "contestkorea" and i.region == "domestic"
    assert any(i.deadline is not None for i in items)


async def test_field_mapping_and_dates(respx_mock):
    items, _ = await _fetch(respx_mock)
    by_title = {i.title: i for i in items}
    first = items[0]
    assert first.title == "Curieus Biosimulation Exercise 2027 (CUBE 2027) 참가자 모집"
    assert first.organizer == "커넥츠"
    assert first.category_hint == "학문•과학•IT"
    assert first.deadline == date(2026, 12, 31)
    assert first.source_url == (
        "https://www.contestkorea.com/sub/view.php?int_gbn=1&Txt_bcode=030310001&str_no=202612040054"
    )
    flip = by_title["FLIP 48 충주 48시간 지역 문제해결 해커톤"]
    assert flip.category_hint == "아이디어•건축•창업, 학문•과학•IT"
    # 연말을 넘기는 접수 기간은 다음 해로 본다
    assert by_title["2027년도 서울특별시의회 청년 학술 논문 공모전 주제 제안"].deadline == date(2027, 1, 31)
    # 시작이 몇 달 전인 접수 기간도 끝 날짜는 올해로 읽는다
    assert by_title["2026 초등 국어 교과서 단원 설계 콘테스트"].deadline == date(2026, 12, 31)


async def test_requests_it_science_category_page_by_page(respx_mock, monkeypatch):
    monkeypatch.setattr(contestkorea, "MAX_PAGES", 2)
    _, route = await _fetch(respx_mock)
    urls = [str(c.request.url) for c in route.calls]
    assert urls == [list_url(1), list_url(2)]
    assert "Txt_bcode=030310001" in urls[0]  # 학문•과학•IT


def test_registered():
    import contest_radar.collectors.contestkorea  # noqa: F401
    assert "contestkorea" in REGISTRY


async def test_popularity_is_none_when_no_likes(respx_mock):
    items, _ = await _fetch(respx_mock)
    assert all(i.popularity is None and i.image_url is None and i.location is None for i in items)


def test_popularity_from_icon_like():
    html = fixture_text("contestkorea_list.html").replace(
        '"cursor:pointer">0</span>', '"cursor:pointer">1,234</span>', 1
    )
    first = contestkorea.parse_list(html, TODAY)[0]
    assert first.popularity == "관심 1,234"
