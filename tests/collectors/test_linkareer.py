import json
from datetime import date

import pytest
from conftest import fixture_json

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.linkareer import GRAPHQL_URL, LinkareerCollector

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock):
    route = respx_mock.post(GRAPHQL_URL).respond(json=fixture_json("linkareer.json"))
    async with make_client() as c:
        return await LinkareerCollector().fetch(c, TODAY), route


async def test_parses_items(respx_mock):
    items, _ = await _fetch(respx_mock)
    assert len(items) >= 3
    for i in items:
        assert i.title and i.source_url.startswith("https://linkareer.com/activity/")
        assert i.source == "linkareer" and i.region == "domestic"
    assert any(i.deadline is not None for i in items)


async def test_field_mapping(respx_mock):
    items, _ = await _fetch(respx_mock)
    first = items[0]
    assert first.source_url == "https://linkareer.com/activity/369273"
    assert first.organizer == "커넥츠"
    assert first.category_hint == "과학/공학, 전시/페스티벌"
    assert first.deadline == date(2026, 12, 31)  # recruitCloseAt은 KST 기준 날짜로 바꾼다
    assert first.event_start is None
    assert first.prize_text == "상장 수여"
    assert "AI 신약 설계" in first.description and "<" not in first.description
    assert "모집 Curieus" in first.description  # 문단 사이에 공백이 들어간다


async def test_queries_only_it_science_category(respx_mock):
    _, route = await _fetch(respx_mock)
    query = json.loads(route.calls[0].request.content)["query"]
    assert 'categoryIDs: ["35"]' in query
    assert 'activityTypeID: "3"' in query


async def test_graphql_errors_raise(respx_mock):
    respx_mock.post(GRAPHQL_URL).respond(json={"errors": [{"message": "boom"}]})
    async with make_client() as c:
        with pytest.raises(RuntimeError, match="boom"):
            await LinkareerCollector().fetch(c, TODAY)


def test_registered():
    import contest_radar.collectors.linkareer  # noqa: F401
    assert "linkareer" in REGISTRY
