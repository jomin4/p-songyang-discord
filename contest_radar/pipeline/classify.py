"""분류기 인터페이스. 구현은 pipeline/rules.py의 RuleClassifier(AI 없음)."""
from __future__ import annotations

from typing import Protocol

from contest_radar.models import Classification, RawContest


class ClassificationError(Exception):
    """분류에 실패했다. runner는 이 공고를 pending_classification으로 남겨 다음 실행에서 재시도한다."""


class Classifier(Protocol):
    async def classify(self, raw: RawContest) -> Classification: ...
