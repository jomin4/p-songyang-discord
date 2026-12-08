from dataclasses import replace

import pytest

from contest_radar.pipeline.prefilter import prefilter


@pytest.mark.parametrize("title,expected", [
    ("2026 환경보호 포스터 공모전", "exclude"),
    ("청소년 수기 공모전", "exclude"),
    ("AI 서비스 홍보 영상 공모전", "pass"),
    ("글로벌 해커톤 2027", "pass"),
    ("스마트시티 아이디어 공모", "pass"),
    ("Short UCC Contest", "exclude"),
    ("Hackathon 숏폼 챌린지", "pass"),
])
def test_prefilter(settings, raw, title, expected):
    assert prefilter(replace(raw, title=title, description=""), settings) == expected


def test_description_is_considered(settings, raw):
    r = replace(raw, title="청소년 공모전", description="사진 촬영 대회")
    assert prefilter(r, settings) == "exclude"


def test_excluded_category(settings, raw):
    s = settings.model_copy(update={"excluded_categories": ["디자인"]})
    assert prefilter(replace(raw, category_hint="디자인"), s) == "exclude"
    assert prefilter(replace(raw, category_hint="해커톤"), s) == "pass"
