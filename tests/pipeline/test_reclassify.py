from datetime import date

from contest_radar.models import Classification, Tag
from contest_radar.pipeline.reclassify import RULES_KEY, reclassify_all
from contest_radar.pipeline.rules import RuleClassifier
from tests.conftest import _insert


def _old_ai(**kw) -> Classification:
    return Classification(is_it=True, tags=[Tag.SECURITY], summary=["요약"], fit_score=80, reason="적합", **kw)


async def test_pending_stored_excluded_are_reclassified(repo, settings, raw):
    pending = _insert(repo, raw, "k1", "pending_classification", source_url="u1", title="AI 해커톤")
    stored = _insert(repo, raw, "k2", "stored", source_url="u2", title="게임잼 2026")
    seminar = _insert(repo, raw, "k3", "excluded", source_url="u3", title="AI 세미나", category_hint="세미나")
    poster = _insert(repo, raw, "k4", "stored", source_url="u4", title="포스터 공모전", category_hint=None,
                     description="")
    assert await reclassify_all(repo, RuleClassifier(), settings) == []
    for cid in (pending, stored, seminar):
        assert repo.get(cid).status == "stored"
    assert repo.get(poster).status == "excluded"  # 블랙리스트
    assert repo.get(seminar).classification.kind == "event"
    assert repo.get(pending).classification.tags == [Tag.HACKATHON, Tag.AI]
    assert repo.get(stored).classification.summary == []


async def test_posted_keeps_status_and_returns_id(repo, settings, raw):
    posted = _insert(repo, raw, "k1", "posted", source_url="u1")
    confirmed = _insert(repo, raw, "k2", "confirmed", source_url="u2")
    repo.set_classification(posted, _old_ai())
    ids = await reclassify_all(repo, RuleClassifier(), settings)
    assert ids == [posted, confirmed]
    assert repo.get(posted).status == "posted" and repo.get(confirmed).status == "confirmed"
    assert repo.get(posted).classification.fit_score == 0
    assert repo.get(posted).classification.tags == [Tag.HACKATHON]


async def test_ai_extracted_values_kept_when_raw_missing(repo, settings, raw):
    cid = _insert(repo, raw, "k1", "stored", source_url="u1", deadline=None, event_start=None,
                  prize_text=None, location=None)
    repo.set_classification(cid, _old_ai(deadline=date(2026, 12, 30), event_date=date(2027, 1, 5),
                                         prize="100만원", format="online"))
    await reclassify_all(repo, RuleClassifier(), settings)
    cls = repo.get(cid).classification
    assert (cls.deadline, cls.event_date, cls.prize, cls.format) == (
        date(2026, 12, 30), date(2027, 1, 5), "100만원", "online")


async def test_ai_values_dropped_when_raw_has_them(repo, settings, raw):
    cid = _insert(repo, raw, "k1", "stored", source_url="u1", location="오프라인 · 서울")
    repo.set_classification(cid, _old_ai(deadline=date(2026, 12, 30), prize="100만원", format="online"))
    await reclassify_all(repo, RuleClassifier(), settings)
    cls = repo.get(cid).classification
    assert cls.deadline is None and cls.prize is None and cls.format == "offline"


async def test_runs_once(repo, settings, raw):
    _insert(repo, raw, "k1", "posted", source_url="u1")
    assert await reclassify_all(repo, RuleClassifier(), settings) != []
    assert repo.kv_get(RULES_KEY) == "1"
    assert await reclassify_all(repo, RuleClassifier(), settings) == []
