import pytest
from pydantic import ValidationError

from contest_radar.models import ALL_FORUM_TAGS, FORUM_TAG_EMOJI, TAG_LABELS, TAG_ROLE, Classification


def test_classification_rejects_unknown_format():
    with pytest.raises(ValidationError):
        Classification(tags=[], format="space")


def test_tag_role_matches_labels():
    assert TAG_ROLE == TAG_LABELS
    assert len(ALL_FORUM_TAGS) == 13 and len(set(ALL_FORUM_TAGS)) == 13
    assert all(name in FORUM_TAG_EMOJI for name in ALL_FORUM_TAGS)


def test_old_ai_json_still_loads():
    old = '{"is_it":true,"tags":["ai"],"summary":["a"],"fit_score":80,"reason":"r"}'
    c = Classification.model_validate_json(old)
    assert c.kind == "contest" and c.tags == ["ai"] and not hasattr(c, "fit_score")


def test_classification_defaults():
    c = Classification()
    assert c.tags == [] and c.format is None and c.kind == "contest"


def test_forum_tags_include_event():
    assert "행사" in ALL_FORUM_TAGS and FORUM_TAG_EMOJI["행사"] == "🎤"
