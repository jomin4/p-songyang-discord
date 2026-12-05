from datetime import date

import httpx
import pytest
from conftest import fixture_json

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.devpost import DevpostCollector, parse_submission_end

TODAY = date(2026, 12, 5)


async def test_devpost(respx_mock):
    respx_mock.get(url__startswith="https://devpost.com/api/hackathons").respond(
        json=fixture_json("devpost.json")
    )
    async with make_client() as c:
        items = await DevpostCollector().fetch(c, TODAY)
    assert items and all(i.region == "overseas" and "<" not in (i.prize_text or "") for i in items)


async def test_field_mapping(respx_mock):
    respx_mock.get(url__startswith="https://devpost.com/api/hackathons").respond(
        json=fixture_json("devpost.json")
    )
    async with make_client() as c:
        items = await DevpostCollector().fetch(c, TODAY)
    first = items[0]
    assert first.source == "devpost" and first.category_hint == "hackathon"
    assert first.title.startswith("Codegeist 2026")
    assert first.source_url == "https://codegeist2026.devpost.com/"
    assert first.organizer == "Atlassian"
    assert first.prize_text == "$120,000"
    assert first.deadline == date(2026, 12, 22)
    assert "Machine Learning/AI" in first.description
    # 해를 넘기는 항목
    assert any(i.deadline == date(2027, 1, 11) for i in items)
    # 상금 $0은 상금 없음으로 본다
    assert any(i.prize_text is None for i in items)


async def test_fetches_up_to_three_pages_and_stops_on_empty(respx_mock):
    data = fixture_json("devpost.json")
    route = respx_mock.get(url__startswith="https://devpost.com/api/hackathons").respond(json=data)
    async with make_client() as c:
        items = await DevpostCollector().fetch(c, TODAY)
    assert route.call_count == 3 and len(items) == 3 * len(data["hackathons"])

    respx_mock.reset()
    route = respx_mock.get(url__startswith="https://devpost.com/api/hackathons").mock(
        side_effect=[
            httpx.Response(200, json=data),
            httpx.Response(200, json={"hackathons": []}),
        ]
    )
    async with make_client() as c:
        items = await DevpostCollector().fetch(c, TODAY)
    assert route.call_count == 2 and len(items) == len(data["hackathons"])


async def test_bad_item_is_skipped(respx_mock):
    data = fixture_json("devpost.json")
    del data["hackathons"][0]["url"]
    respx_mock.get(url__startswith="https://devpost.com/api/hackathons").respond(
        json={"hackathons": data["hackathons"]}
    )
    async with make_client() as c:
        items = await DevpostCollector().fetch(c, TODAY)
    assert items and all(not i.title.startswith("Codegeist") for i in items)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Dec 01 - Jan 15, 2027", date(2027, 1, 15)),
        ("Nov 20 - 30, 2026", date(2026, 11, 30)),
        ("Oct 27 - Dec 22, 2026", date(2026, 12, 22)),
        ("Nov 11, 2026 - Jan 11, 2027", date(2027, 1, 11)),
        ("Dec 01, 2026 - Jan 25, 2027", date(2027, 1, 25)),
        ("Dec 01 - Jan 15", date(2027, 1, 15)),
        ("Nov 20 - 30", date(2026, 11, 30)),
        ("", None),
        (None, None),
        ("TBA", None),
        ("Foo 01 - Bar 15, 2026", None),
        ("Feb 30 - Mar 15, 2026", None),
    ],
)
def test_parse_submission_end(text, expected):
    assert parse_submission_end(text, TODAY) == expected


def test_registered():
    assert "devpost" in REGISTRY
