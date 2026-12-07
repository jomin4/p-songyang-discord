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
    assert len(ALL_FORUM_TAGS) == 12 and len(set(ALL_FORUM_TAGS)) == 12
    assert all(name in FORUM_TAG_EMOJI for name in ALL_FORUM_TAGS)
