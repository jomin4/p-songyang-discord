import pytest
from pydantic import ValidationError

from contest_radar.models import ALL_FORUM_TAGS, FORUM_TAG_EMOJI, TAG_LABELS, TAG_ROLE, Classification


def test_classification_clamps():
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=["a"]*4, fit_score=50, reason="")
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=[], fit_score=101, reason="")


def test_tag_role_matches_labels():
    assert TAG_ROLE == TAG_LABELS
    assert len(ALL_FORUM_TAGS) == 13 and len(set(ALL_FORUM_TAGS)) == 13
    assert all(name in FORUM_TAG_EMOJI for name in ALL_FORUM_TAGS)


def test_old_ai_json_still_loads():
    old = '{"is_it":true,"tags":["ai"],"summary":["a"],"fit_score":80,"reason":"r"}'
    c = Classification.model_validate_json(old)
    assert c.kind == "contest" and c.fit_score == 80


def test_classification_defaults_without_ai_fields():
    c = Classification(is_it=True, tags=[], summary=[])
    assert c.fit_score == 0 and c.reason == "" and c.kind == "contest"


def test_forum_tags_include_event():
    assert "행사" in ALL_FORUM_TAGS and FORUM_TAG_EMOJI["행사"] == "🎤"
