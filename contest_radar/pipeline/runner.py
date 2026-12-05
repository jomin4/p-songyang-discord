from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from contest_radar.collectors.base import Collector, make_client
from contest_radar.config import Settings
from contest_radar.core.text import dedupe_key
from contest_radar.db import Repo
from contest_radar.models import Contest, RawContest
from contest_radar.pipeline.classify import ClassificationError, Classifier
from contest_radar.pipeline.dedupe import find_duplicate
from contest_radar.pipeline.prefilter import prefilter

FAILURE_ALERT_THRESHOLD = 3
_COMPARED_FIELDS = ("deadline", "event_start", "prize_text")


@dataclass
class RunResult:
    first_run: bool
    new_posts: list[int] = field(default_factory=list)
    excluded: list[int] = field(default_factory=list)
    updated: list[tuple[int, dict[str, tuple[Any, Any]]]] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    failing_sources: list[str] = field(default_factory=list)
    fetched: dict[str, int] = field(default_factory=dict)


def _apply_update(repo: Repo, existing: Contest, raw: RawContest,
                  result: RunResult) -> None:
    changes: dict[str, tuple[Any, Any]] = {}
    for name in _COMPARED_FIELDS:
        old, new = getattr(existing, name), getattr(raw, name)
        if new is not None and new != old:
            changes[name] = (old, new)
    if not changes:
        return
    repo.update_fields(existing.id, **{k: v[1] for k, v in changes.items()})
    if existing.status in ("posted", "confirmed"):
        result.updated.append((existing.id, changes))


async def run_collection(repo: Repo, collectors: list[Collector], classifier: Classifier,
                         s: Settings, today: date) -> RunResult:
    result = RunResult(first_run=repo.is_first_run())
    any_succeeded = False

    async with make_client() as client:
        for collector in collectors:
            try:
                items = await collector.fetch(client, today)
            except Exception as e:  # 수집처 하나의 실패가 다른 수집처를 막지 않는다
                msg = str(e) or repr(e)
                result.errors[collector.name] = msg
                repo.log_fetch(collector.name, 0, 0, msg)
                continue
            any_succeeded = True
            result.fetched[collector.name] = len(items)
            new_count = 0
            for raw in items:
                dup = find_duplicate(repo, raw, s.dedupe_threshold)
                if dup is not None:
                    _apply_update(repo, dup, raw, result)
                    continue
                cid = repo.insert_contest(raw, dedupe_key(raw.title, raw.organizer))
                new_count += 1
                if prefilter(raw, s) == "exclude":
                    repo.set_status(cid, "excluded")
                    result.excluded.append(cid)
            repo.log_fetch(collector.name, len(items), new_count, None)

    for contest in repo.pending_classification():
        try:
            cls = await classifier.classify(contest)
        except ClassificationError:
            continue  # pending_classification으로 남겨 다음 실행에서 재시도
        repo.set_classification(contest.id, cls)
        if cls.is_it:
            repo.set_status(contest.id, "stored")
            if not result.first_run:
                result.new_posts.append(contest.id)
        else:
            repo.set_status(contest.id, "excluded")
            result.excluded.append(contest.id)

    if result.first_run and any_succeeded:
        repo.kv_set("first_run_done", "1")

    names = {c.name for c in collectors}
    result.failing_sources = sorted(
        n for n in names if repo.consecutive_failures(n) >= FAILURE_ALERT_THRESHOLD)
    return result
