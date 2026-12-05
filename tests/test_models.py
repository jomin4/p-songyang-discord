import pytest
from pydantic import ValidationError

from contest_radar.models import Classification


def test_classification_clamps():
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=["a"]*4, fit_score=50, reason="")
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=[], fit_score=101, reason="")
