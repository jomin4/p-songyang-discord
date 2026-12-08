"""AI 분류에서 규칙 분류로 바꾼 뒤 기존 공고를 한 번 다시 분류한다."""
from __future__ import annotations

from contest_radar.config import Settings
from contest_radar.db import Repo
from contest_radar.models import Classification, Contest
from contest_radar.pipeline.classify import Classifier
from contest_radar.pipeline.prefilter import prefilter

RULES_KEY = "rules_v1"
_REOPEN = ("pending_classification", "stored", "excluded")  # 다시 사전필터를 거쳐 stored/excluded
_KEEP = ("posted", "confirmed")  # 상태는 두고 분류만 바꾼다


def _carry_ai_values(old: Classification | None, new: Classification, c: Contest) -> Classification:
    """예전 AI가 뽑아 둔 값은 수집 원본에 같은 값이 없을 때만 옮긴다(카드에서 마감·상금이 사라지지 않게)."""
    if old is None:
        return new
    update = {}
    if c.deadline is None and old.deadline is not None:
        update["deadline"] = old.deadline
    if c.event_start is None and old.event_date is not None:
        update["event_date"] = old.event_date
    if c.prize_text is None and old.prize is not None:
        update["prize"] = old.prize
    if c.location is None and new.format is None and old.format is not None:
        update["format"] = old.format
    return new.model_copy(update=update) if update else new


async def reclassify_all(repo: Repo, classifier: Classifier, s: Settings) -> list[int]:
    """한 번만 돈다. 카드와 스레드 태그를 고쳐야 하는 posted/confirmed 공고 id를 돌려준다.
    첫 수집은 이미 지났으므로 되살아난 공고는 모두 백로그(stored) = 자동 게시·멘션 안 함."""
    if repo.kv_get(RULES_KEY) is not None:
        return []
    for status in _REOPEN:
        for c in repo.contests_with_status(status):
            if prefilter(c, s) == "exclude":
                repo.set_status(c.id, "excluded")
                continue
            new = await classifier.classify(c)
            repo.set_classification(c.id, _carry_ai_values(c.classification, new, c))
            repo.set_status(c.id, "stored")
    refresh: list[int] = []
    for status in _KEEP:
        for c in repo.contests_with_status(status):
            new = await classifier.classify(c)
            repo.set_classification(c.id, _carry_ai_values(c.classification, new, c))
            refresh.append(c.id)
    repo.kv_set(RULES_KEY, "1")
    return sorted(refresh)
