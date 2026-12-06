from datetime import date

from conftest import fixture_text

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.mlh import MlhCollector, season_for, season_url

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock, collector=None):
    route = respx_mock.get(season_url(2027)).respond(text=fixture_text("mlh_season.html"))
    async with make_client() as c:
        return await (collector or MlhCollector()).fetch(c, TODAY), route


async def test_parses_items(respx_mock):
    items, route = await _fetch(respx_mock)
    assert len(items) == 4 and route.call_count == 1  # 지난 행사(pastEvents)는 제외
    for i in items:
        assert i.title and i.source_url.startswith("http")
        assert i.source == "mlh" and i.region == "overseas" and i.category_hint == "hackathon"
    assert any(i.event_start is not None for i in items)


async def test_field_mapping_in_kst(respx_mock):
    items, _ = await _fetch(respx_mock)
    first = items[0]
    assert first.title == "Hack Cats"
    assert first.source_url == "https://hackkstate.tech/"
    # 2026-12-04T22:00Z는 KST로 12월 5일 07시
    assert first.event_start == date(2026, 12, 5)
    assert first.event_end == date(2026, 12, 7)
    assert first.deadline is None  # 목록에는 접수 마감이 없다
    assert "Manhattan, Kansas" in first.description and "Software" in first.description
    assert items[1].event_start == date(2027, 1, 9)


def test_season_year_is_the_year_the_season_ends():
    assert season_for(date(2026, 12, 5)) == 2027
    assert season_for(date(2027, 3, 1)) == 2027
    assert season_for(date(2027, 8, 20)) == 2028
    assert season_url(2027) == "https://www.mlh.com/seasons/2027/events"


async def test_season_is_injectable(respx_mock):
    route = respx_mock.get(season_url(2030)).respond(text=fixture_text("mlh_season.html"))
    async with make_client() as c:
        items = await MlhCollector(season=2030).fetch(c, TODAY)
    assert route.called and len(items) == 4


def test_registered():
    import contest_radar.collectors.mlh  # noqa: F401
    assert "mlh" in REGISTRY


async def test_poster_fields(respx_mock):
    items, _ = await _fetch(respx_mock)
    assert items[0].location == "In Person · Manhattan, Kansas"
    assert items[1].location == "In Person · Toronto, Ontario"
    assert all(i.image_url is None and i.popularity is None for i in items)
