from datetime import date

from conftest import fixture_text

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.itchio import JAMS_URL, ItchioCollector, parse_duration

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock):
    route = respx_mock.get(JAMS_URL).respond(text=fixture_text("itchio_jams.html"))
    async with make_client() as c:
        return await ItchioCollector().fetch(c, TODAY), route


async def test_parses_items(respx_mock):
    items, route = await _fetch(respx_mock)
    assert len(items) == 4 and route.call_count == 1
    for i in items:
        assert i.title and i.source_url.startswith("https://itch.io/jam/")
        assert i.source == "itchio" and i.region == "overseas" and i.category_hint == "game jam"
    assert any(i.event_start is not None for i in items)


async def test_field_mapping_in_kst(respx_mock):
    items, _ = await _fetch(respx_mock)
    first = items[0]
    assert first.title == "The MFG Gambler's Jam"
    assert first.source_url == "https://itch.io/jam/the-mfg-gamblers-jam"
    assert first.organizer == "augie, RetroCrow, Hack Club"
    # 2026-12-05 23:00 UTC는 KST로 12월 6일 08시, 7일 뒤가 종료
    assert first.event_start == date(2026, 12, 6)
    assert first.event_end == date(2026, 12, 13)
    assert first.deadline == date(2026, 12, 13)  # 잼이 끝날 때까지 제출할 수 있다
    gmtk = items[1]
    assert gmtk.event_start == date(2027, 8, 12) and gmtk.event_end == date(2027, 8, 16)


async def test_open_ended_jam_has_no_end_or_deadline(respx_mock):
    items, _ = await _fetch(respx_mock)
    ost = items[3]
    assert ost.event_start == date(2030, 1, 1)
    assert ost.event_end is None and ost.deadline is None


def test_parse_duration():
    from datetime import timedelta

    assert parse_duration("7 days") == timedelta(days=7)
    assert parse_duration("1 day") == timedelta(days=1)
    assert parse_duration("48 hours") == timedelta(hours=48)
    assert parse_duration("2 weeks") == timedelta(weeks=2)
    assert parse_duration("10 years") == timedelta(days=3650)
    assert parse_duration("soon") is None and parse_duration(None) is None


def test_registered():
    import contest_radar.collectors.itchio  # noqa: F401
    assert "itchio" in REGISTRY


async def test_poster_fields(respx_mock):
    items, _ = await _fetch(respx_mock)
    assert items[0].image_url == "https://img.itch.zone/aW1nLzMxNjk4OTMyLmdpZg==/315x250%23c/esbmW8.gif"
    assert items[0].popularity == "4,642명 참가"
    assert items[0].location == "온라인"
    assert items[1].popularity == "2,213명 참가"


def test_itchio_without_srcset_uses_src():
    from contest_radar.collectors.itchio import parse_jams

    html = fixture_text("itchio_jams.html")
    html = html.replace(' srcset="https://img.itch.zone/aW1nLzMxNjk4OTMyLmdpZg==/110x87%23c/BfAflG.gif 1x, '
                        'https://img.itch.zone/aW1nLzMxNjk4OTMyLmdpZg==/315x250%23c/esbmW8.gif 2x"', "")
    first = parse_jams(html)[0]
    assert first.image_url == "https://img.itch.zone/aW1nLzMxNjk4OTMyLmdpZg==/110x87%23c/BfAflG.gif"
