from datetime import date

import httpx
import pytest
from conftest import fixture_json

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.ctftime import CtftimeCollector

TODAY = date(2026, 12, 5)
URL = "https://ctftime.org/api"


async def _fetch(respx_mock, data, settings):
    route = respx_mock.get(url__startswith=URL).respond(json=data)
    async with make_client() as c:
        return await CtftimeCollector(settings).fetch(c, TODAY), route


async def test_ctftime_drops_zero_weight(respx_mock, settings):
    data = fixture_json("ctftime.json")
    data[0]["weight"] = 0
    items, _ = await _fetch(respx_mock, data, settings)
    assert data[0]["title"] not in [i.title for i in items]
    assert items and all(i.event_start for i in items)
    # 가중치 0인 항목(마지막 둘)도 빠진다
    assert len(items) == 2


async def test_field_mapping(respx_mock, settings):
    items, route = await _fetch(respx_mock, fixture_json("ctftime.json"), settings)
    nite = items[0]
    assert nite.title == "niteCTF 2026" and nite.source == "ctftime"
    assert nite.source_url == "https://ctftime.org/event/3367/"
    assert nite.organizer == "Cryptonite"
    assert nite.category_hint == "ctf" and nite.region == "overseas"
    # 2026-12-11T12:00Z -> 21:00 KST, 2026-12-13T12:00Z -> 21:00 KST
    assert nite.event_start == date(2026, 12, 11) == nite.deadline
    assert nite.event_end == date(2026, 12, 13)
    req = route.calls[0].request
    assert req.url.params["limit"] == "100"
    start, finish = int(req.url.params["start"]), int(req.url.params["finish"])
    assert finish - start == settings.ctftime_window_days * 86400


async def test_kst_date_conversion(respx_mock, settings):
    data = fixture_json("ctftime.json")[:1]
    data[0]["start"] = "2026-12-11T18:00:00+00:00"  # KST로는 12-12 03:00
    data[0]["finish"] = "2026-12-12T20:00:00-05:00"  # KST로는 12-13 10:00
    items, _ = await _fetch(respx_mock, data, settings)
    assert items[0].event_start == date(2026, 12, 12)
    assert items[0].event_end == date(2026, 12, 13)


async def test_onsite_location_and_korea(respx_mock, settings):
    data = fixture_json("ctftime.json")[:2]
    data[0].update(onsite=True, location="France, Gennevilliers")
    data[1].update(onsite=True, location="Seoul, South Korea")
    items, _ = await _fetch(respx_mock, data, settings)
    assert "France, Gennevilliers" in items[0].description and items[0].region == "overseas"
    assert "Seoul, South Korea" in items[1].description and items[1].region == "domestic"


async def test_korea_in_description(respx_mock, settings):
    data = fixture_json("ctftime.json")[:1]
    data[0]["description"] = "한국 대학생 대상 CTF"
    items, _ = await _fetch(respx_mock, data, settings)
    assert items[0].region == "domestic"


async def test_missing_organizers_and_bad_item(respx_mock, settings):
    data = fixture_json("ctftime.json")[:2]
    data[0]["organizers"] = []
    del data[1]["start"]
    items, _ = await _fetch(respx_mock, data, settings)
    assert len(items) == 1 and items[0].organizer is None


async def test_http_error_raises(respx_mock, settings):
    respx_mock.get(url__startswith=URL).respond(403)
    async with make_client() as c:
        with pytest.raises(httpx.HTTPStatusError):
            await CtftimeCollector(settings).fetch(c, TODAY)


def test_registered(settings):
    assert isinstance(REGISTRY["ctftime"](settings), CtftimeCollector)


async def test_poster_fields(respx_mock, settings):
    items, _ = await _fetch(respx_mock, fixture_json("ctftime.json"), settings)
    nite = items[0]
    assert nite.image_url == "https://ctftime.org/media/events/nitectf_logo.png"  # 이중 슬래시 정리
    assert nite.popularity == "177팀"
    assert nite.location == "온라인"


async def test_ctftime_empty_logo_is_none(respx_mock, settings):
    data = fixture_json("ctftime.json")[:1]
    data[0]["logo"] = ""
    items, _ = await _fetch(respx_mock, data, settings)
    assert items[0].image_url is None


async def test_ctftime_onsite_location(respx_mock, settings):
    data = fixture_json("ctftime.json")[:1]
    data[0]["onsite"] = True
    data[0]["location"] = "France, Gennevilliers"
    items, _ = await _fetch(respx_mock, data, settings)
    assert items[0].location == "오프라인 · France, Gennevilliers"


async def test_ctftime_onsite_without_location_is_offline(respx_mock, settings):
    data = fixture_json("ctftime.json")[:1]
    data[0].update(onsite=True, location="")
    items, _ = await _fetch(respx_mock, data, settings)
    assert items[0].location == "오프라인"
