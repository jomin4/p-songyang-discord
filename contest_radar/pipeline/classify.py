"""분류기 인터페이스. 구현은 pipeline/rules.py의 RuleClassifier(AI 없음)."""
from __future__ import annotations

from typing import Protocol

from contest_radar.models import Classification, RawContest


class Classifier(Protocol):
    async def classify(self, raw: RawContest) -> Classification: ...
