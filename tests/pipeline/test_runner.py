from __future__ import annotations

from dataclasses import replace
from datetime import date

from contest_radar.models import Classification, RawContest, Tag
from contest_radar.pipeline.classify import ClassificationError
from contest_radar.pipeline.runner import run_collection

TODAY = date(2026, 12, 5)


class FakeCollector:
    def __init__(self, items: list[RawContest], name: str = "fake") -> None:
        self.name = name
        self._items = items

    async def fetch(self, client, today):
        return list(self._items)


class BrokenCollector:
    def __init__(self, name: str) -> None:
        self.name = name

    async def fetch(self, client, today):
        raise RuntimeError("boom")


class FakeClassifier:
    def __init__(self, fail_first: bool = False, is_it: bool = True) -> None:
        self._fail = fail_first
        self._is_it = is_it
        self.calls = 0

    async def classify(self, raw: RawContest) -> Classification:
        self.calls += 1
        if self._fail:
            self._fail = False
            raise ClassificationError("api down")
        return Classification(is_it=self._is_it, tags=[Tag.HACKATHON], summary=["요약"],
                              fit_score=80, reason="적합")


async def test_failed_classification_retried(repo, settings, raw):
    cls = FakeClassifier(fail_first=True)
    repo.kv_set("first_run_done", "1")
    r1 = await run_collection(repo, [FakeCollector([raw])], cls, settings, TODAY)
    assert r1.new_posts == [] and repo.pending_classification()
    r2 = await run_collection(repo, [FakeCollector([])], cls, settings, TODAY)
    assert len(r2.new_posts) == 1
    r3 = await run_collection(repo, [FakeCollector([])], cls, settings, TODAY)
    assert r3.new_posts == []


async def test_first_run_stores_without_posting(repo, settings, raw):
    r = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    assert r.first_run and r.new_posts == [] and not repo.is_first_run()
    assert repo.get(1).status == "stored"


async def test_collector_failure_isolated(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    r = await run_collection(repo, [BrokenCollector("wevity"), FakeCollector([raw])],
                             FakeClassifier(), settings, TODAY)
    assert "wevity" in r.errors and len(r.new_posts) == 1
    assert repo.consecutive_failures("wevity") == 1


async def test_failing_sources_after_three_failures(repo, settings):
    repo.kv_set("first_run_done", "1")
    for _ in range(2):
        await run_collection(repo, [BrokenCollector("wevity")], FakeClassifier(), settings, TODAY)
    r = await run_collection(repo, [BrokenCollector("wevity")], FakeClassifier(), settings, TODAY)
    assert r.failing_sources == ["wevity"]


async def test_deadline_change_reported(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    repo.set_status(1, "posted")
    r = await run_collection(repo, [FakeCollector([replace(raw, deadline=date(2026, 12, 24))])],
                             FakeClassifier(), settings, TODAY)
    assert r.updated == [(1, {"deadline": (raw.deadline, date(2026, 12, 24))})]
    assert repo.get(1).deadline == date(2026, 12, 24)


async def test_change_not_reported_when_not_posted(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    r = await run_collection(repo, [FakeCollector([replace(raw, deadline=date(2026, 12, 24))])],
                             FakeClassifier(), settings, TODAY)
    assert r.updated == [] and repo.get(1).deadline == date(2026, 12, 24)


async def test_none_new_value_does_not_overwrite(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    repo.set_status(1, "posted")
    r = await run_collection(repo, [FakeCollector([replace(raw, deadline=None)])],
                             FakeClassifier(), settings, TODAY)
    assert r.updated == [] and repo.get(1).deadline == raw.deadline


async def test_prefilter_and_non_it_excluded(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    bad = replace(raw, source_url="https://example.com/p", title="포스터 디자인 공모전", category_hint=None, description="포스터 제작")
    r = await run_collection(repo, [FakeCollector([bad])], FakeClassifier(), settings, TODAY)
    assert r.excluded == [1] and repo.get(1).status == "excluded" and r.new_posts == []

    r = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(is_it=False),
                             settings, TODAY)
    assert r.excluded == [2] and repo.get(2).status == "excluded"


class EmptyErrorCollector:
    name = "silent"

    async def fetch(self, client, today):
        raise RuntimeError()


async def test_first_run_not_done_if_all_collectors_fail(repo, settings, raw):
    r1 = await run_collection(repo, [BrokenCollector("wevity")], FakeClassifier(), settings, TODAY)
    assert r1.first_run and repo.is_first_run()
    r2 = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    assert r2.first_run and r2.new_posts == [] and not repo.is_first_run()
    assert repo.get(1).status == "stored"


async def test_empty_exception_message_still_informative(repo, settings):
    repo.kv_set("first_run_done", "1")
    r = await run_collection(repo, [EmptyErrorCollector()], FakeClassifier(), settings, TODAY)
    assert r.errors["silent"] != "" and "RuntimeError" in r.errors["silent"]


async def test_duplicate_of_excluded_or_pending_not_reinserted(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    excluded_id = repo.insert_contest(raw, "k1")
    repo.set_status(excluded_id, "excluded")
    other = replace(raw, source_url="https://example.com/other", title="전혀 다른 보안 CTF 대회",
                    organizer="다른주관")
    pending_id = repo.insert_contest(other, "k2")
    variants = [
        raw,
        replace(raw, source_url="https://example.com/mirror", title="2026 해커톤 대회"),
        other,
        replace(other, source_url="https://example.com/mirror2", title="전혀 다른 보안 CTF 대회 모집"),
    ]
    cls = FakeClassifier()
    r = await run_collection(repo, [FakeCollector(variants)], cls, settings, TODAY)
    assert len(repo.recent_contests(1)) == 2
    assert r.new_posts == [pending_id]  # 기존 pending 공고만 분류될 뿐, 새로 들어간 것은 없다
    assert repo.get(excluded_id).status == "excluded"


async def test_prefilter_excluded_never_classified(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    bad = replace(raw, title="포스터 디자인 공모전", category_hint=None, description="포스터 제작")
    cls = FakeClassifier()
    await run_collection(repo, [FakeCollector([bad])], cls, settings, TODAY)
    assert cls.calls == 0


async def test_fetched_counts_per_source(repo, settings, raw):
    r = await run_collection(repo, [FakeCollector([raw, replace(raw, source_url="u2", title="다른 해커톤")], "a"),
                                    BrokenCollector("b")], FakeClassifier(), settings, TODAY)
    assert r.fetched == {"a": 2}


async def test_classified_contest_becomes_ready_outbox(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    r = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    assert r.new_posts == [1] and repo.get(1).status == "ready"


async def test_first_run_classification_failure_goes_to_backlog_not_posts(repo, settings, raw):
    # 첫 실행에서 분류에 실패한 공고는 다음 실행에서 분류돼도 개별 게시(멘션) 대상이 아니다.
    cls = FakeClassifier(fail_first=True)
    other = replace(raw, source_url="u2", title="전혀 다른 보안 CTF", organizer="다른곳")
    r1 = await run_collection(repo, [FakeCollector([raw, other])], cls, settings, TODAY)
    assert r1.first_run and not repo.is_first_run() and repo.kv_get("first_run_cutoff")
    assert repo.get(1).status == "pending_classification" and repo.get(2).status == "stored"
    r2 = await run_collection(repo, [FakeCollector([])], cls, settings, TODAY)
    assert not r2.first_run and r2.new_posts == [] and repo.get(1).status == "stored"


async def test_contest_created_after_cutoff_is_ready(repo, settings, raw):
    await run_collection(repo, [FakeCollector([])], FakeClassifier(), settings, TODAY)
    assert not repo.is_first_run()
    r = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    assert r.new_posts == [1] and repo.get(1).status == "ready"


async def test_cross_source_match_does_not_update(repo, settings, raw):
    # 다른 수집처의 같은 공고는 값 표기가 달라 매번 바뀐 것처럼 보이므로 반영하지 않는다.
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    repo.set_status(1, "posted")
    mirror = replace(raw, source="wevity", source_url="https://wevity/1",
                     deadline=date(2026, 12, 24), prize_text="1천만원")
    r = await run_collection(repo, [FakeCollector([mirror], "wevity")], FakeClassifier(),
                             settings, TODAY)
    assert r.updated == [] and repo.get(1).deadline == raw.deadline
    assert len(repo.recent_contests(1)) == 1


async def test_same_source_update_fills_poster_fields_without_change_note(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, TODAY)
    repo.set_status(1, "posted")
    r = await run_collection(
        repo, [FakeCollector([replace(raw, image_url="https://example.com/p.png")])],
        FakeClassifier(), settings, TODAY)
    assert r.updated == []
    assert repo.get(1).image_url == "https://example.com/p.png"
