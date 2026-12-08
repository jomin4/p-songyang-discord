from datetime import date

from conftest import fixture_text

from contest_radar.collectors.base import REGISTRY, make_client
from contest_radar.collectors.dev_event import DEV_EVENT_URL, DevEventCollector

TODAY = date(2026, 12, 5)


async def _fetch(respx_mock, text: str):
    respx_mock.get(DEV_EVENT_URL).respond(text=text)
    async with make_client() as c:
        return await DevEventCollector().fetch(c, TODAY)


async def test_parses_items(respx_mock):
    items = await _fetch(respx_mock, fixture_text("dev_event_readme.md"))
    assert len(items) >= 2
    first = items[0]
    assert first.title and first.source_url.startswith("http") and first.source == "dev_event"
    assert all(i.region == "domestic" for i in items)
    assert any(i.deadline is not None for i in items)


async def test_item_fields(respx_mock):
    items = await _fetch(respx_mock, fixture_text("dev_event_readme.md"))
    by_title = {i.title: i for i in items}
    h = by_title["YAPP × goorm 해커톤 2026 (얍커톤)"]
    assert h.source_url == "https://www.yapp.co.kr/hackathon"
    assert h.organizer == "YAPP · goorm"
    assert h.category_hint == "대회"
    assert h.deadline == date(2026, 12, 5)
    # 제목에 대괄호가 들어 있어도 파싱된다
    assert any("[스위프 앱 8기]" in t for t in by_title)
    # 지난 행사 기록 섹션은 수집하지 않는다
    assert "지난 해커톤 (제외되어야 함)" not in by_title


async def test_year_rollover_and_event_only_items(respx_mock):
    items = await _fetch(respx_mock, fixture_text("dev_event_readme.md"))
    by_title = {i.title: i for i in items}
    jan = by_title["월간 해커톤: HUMAN IN THE LOOP"]
    assert jan.deadline == date(2027, 1, 4)
    webinar = next(i for i in items if i.title.startswith("Microsoft & KOSS"))
    assert webinar.deadline is None
    assert webinar.event_start == date(2026, 12, 2)
    assert webinar.event_end == date(2026, 12, 4)


async def test_malformed_item_is_skipped_with_warning(respx_mock, monkeypatch, caplog):
    from contest_radar.collectors import dev_event

    real = dev_event.parse_kr_range

    def boom(text, today):
        if "깨짐" in text:
            raise ValueError("bad date")
        return real(text, today)

    monkeypatch.setattr(dev_event, "parse_kr_range", boom)
    md = (
        "## `26년 12월`\n"
        "- __[깨진 항목](https://example.com/a)__\n"
        "  - 접수: 깨짐\n"
        "- __[정상 해커톤](https://example.com/b)__\n"
        "  - 분류: `온라인`, `대회`\n"
        "  - 주최: 주최사\n"
        "  - 접수: 12. 10(목) ~ 12. 20(일)\n"
    )
    with caplog.at_level("WARNING"):
        items = await _fetch(respx_mock, md)
    assert [i.title for i in items] == ["정상 해커톤"]
    assert items[0].deadline == date(2026, 12, 20)
    assert "깨진 항목" in caplog.text


def test_registered():
    import contest_radar.collectors.dev_event  # noqa: F401
    assert "dev_event" in REGISTRY


async def test_location_from_category_tags(respx_mock):
    items = await _fetch(respx_mock, fixture_text("dev_event_readme.md"))
    locs = [i.location for i in items]
    assert "온라인" in locs
    assert "오프라인 · 서울 용산구" in locs
    assert "오프라인 · 부산" in locs  # 온라인과 오프라인이 같이 있으면 오프라인 장소를 쓴다
    assert all(i.image_url is None and i.popularity is None for i in items)
    assert all(l is None or len(l) <= 30 for l in locs)


def test_long_location_is_ellipsized():
    from contest_radar.collectors.dev_event import _location
    loc = _location(["오프라인 (" + "가" * 40 + ")"])
    assert len(loc) == 30 and loc.endswith("…")

