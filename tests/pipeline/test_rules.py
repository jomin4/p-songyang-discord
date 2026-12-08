from dataclasses import replace

from contest_radar.models import Tag
from contest_radar.pipeline.rules import RuleClassifier, event_format, field_tags


def r(raw, **kw):
    return replace(raw, **kw)


def test_source_fixed_tag(raw):
    assert field_tags(r(raw, source="ctftime", title="Some Cup 2027", category_hint="ctf")) == [Tag.SECURITY]
    assert field_tags(r(raw, source="itchio", title="Cozy Jam", category_hint="game jam")) == [Tag.GAME]
    assert field_tags(r(raw, source="mlh", title="HackX", category_hint="hackathon")) == [Tag.HACKATHON]


def test_title_keywords_in_order(raw):
    tags = field_tags(r(raw, source="wevity", title="2026 AI 해커톤", category_hint=None))
    assert tags == [Tag.HACKATHON, Tag.AI]


def test_fixed_tag_not_duplicated_by_keyword(raw):
    tags = field_tags(r(raw, source="devpost", title="AI Hackathon", category_hint="hackathon"))
    assert tags == [Tag.HACKATHON, Tag.AI]


def test_ascii_acronym_needs_word_boundary(raw):
    for t in ("Daily Challenge", "webinar series", "apple festival", "Paint contest", "웹툰 공모전"):
        assert field_tags(r(raw, source="wevity", title=t, category_hint=None)) == [], t


def test_category_fallback_only_when_no_keyword(raw):
    assert field_tags(r(raw, source="wevity", title="2026 공공 서비스 공모전",
                        category_hint="광고/마케팅, 웹/모바일/IT")) == [Tag.WEBAPP]
    assert field_tags(r(raw, source="wevity", title="2026 공공데이터 공모전",
                        category_hint="웹/모바일/IT")) == [Tag.AI]
    assert field_tags(r(raw, source="thinkgood", title="과학 경진대회",
                        category_hint="게임/소프트웨어, 과학")) == []


def test_description_is_not_searched(raw):
    assert field_tags(r(raw, source="linkareer", title="물리 탐구 대회", category_hint="과학/공학",
                        description="AI 해커톤 게임 앱")) == []


def test_event_format():
    assert event_format("온라인") == "online"
    assert event_format("오프라인 · 서울 강남구") == "offline"
    assert event_format("오프라인") == "offline"
    assert event_format(None) is None and event_format("미정") is None


async def test_classify_event_kind_and_defaults(raw):
    cls = await RuleClassifier().classify(
        r(raw, source="dev_event", title="AI 컨퍼런스 2026", category_hint="컨퍼런스", location="온라인"))
    assert cls.is_it and cls.kind == "event" and cls.tags == [Tag.AI]
    assert cls.format == "online" and cls.summary == [] and cls.fit_score == 0 and cls.reason == ""


async def test_classify_contest_kind(raw):
    cls = await RuleClassifier().classify(r(raw, source="dev_event", title="해커톤", category_hint="해커톤"))
    assert cls.kind == "contest" and cls.tags == [Tag.HACKATHON]


async def test_seminar_from_other_source_is_contest(raw):
    cls = await RuleClassifier().classify(r(raw, source="wevity", title="세미나 공모전", category_hint="세미나"))
    assert cls.kind == "contest"


def test_category_name_words_do_not_tag(raw):
    # '게임/소프트웨어' 카테고리 이름만으로 게임 태그가 붙지 않는다.
    assert field_tags(r(raw, source="wevity", title="대학생 SW 공모전",
                        category_hint="게임/소프트웨어")) == []


def test_web_novel_is_not_webapp(raw):
    assert field_tags(r(raw, source="wevity", title="웹소설 창작 공모전", category_hint=None)) == []
