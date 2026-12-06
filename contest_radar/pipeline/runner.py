from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from contest_radar.collectors.base import Collector, make_client
from contest_radar.config import Settings
from contest_radar.core.dates import KST
from contest_radar.core.text import dedupe_key
from contest_radar.db import Repo
from contest_radar.models import Contest, RawContest
from contest_radar.pipeline.classify import ClassificationError, Classifier
from contest_radar.pipeline.dedupe import find_duplicate
from contest_radar.pipeline.prefilter import prefilter

FAILURE_ALERT_THRESHOLD = 3
_COMPARED_FIELDS = ("deadline", "event_start", "prize_text")
_POSTER_FIELDS = ("image_url", "popularity", "location")
FIRST_RUN_CUTOFF_KEY = "first_run_cutoff"  # 첫 실행이 끝난 시각(KST ISO)


@dataclass
class RunResult:
    first_run: bool
    new_posts: list[int] = field(default_factory=list)  # 이번 실행에서 ready가 된 공고
    excluded: list[int] = field(default_factory=list)
    updated: list[tuple[int, dict[str, tuple[Any, Any]]]] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    failing_sources: list[str] = field(default_factory=list)
    fetched: dict[str, int] = field(default_factory=dict)


def _apply_update(repo: Repo, existing: Contest, raw: RawContest,
                  result: RunResult) -> None:
    """같은 수집처의 공고일 때만 변경을 반영한다. 다른 수집처는 상금·날짜 표기가 달라
    매 실행 값이 뒤집히고 변경 댓글이 쌓인다."""
    if raw.source != existing.source:
        return
    poster = {n: getattr(raw, n) for n in _POSTER_FIELDS
              if getattr(raw, n) is not None and getattr(raw, n) != getattr(existing, n)}
    if poster:  # 변경 댓글 대상이 아니므로 조용히 저장한다
        repo.update_fields(existing.id, **poster)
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


def _is_backlog(repo: Repo, contest: Contest, first_run: bool) -> bool:
    """첫 실행 중이거나 첫 실행 전에 들어온 공고는 백로그(stored)다. 개별 게시·멘션하지 않는다."""
    if first_run:
        return True
    raw = repo.kv_get(FIRST_RUN_CUTOFF_KEY)
    return raw is not None and contest.created_at <= datetime.fromisoformat(raw)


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
            if _is_backlog(repo, contest, result.first_run):
                repo.set_status(contest.id, "stored")
            else:
                repo.set_status(contest.id, "ready")  # 게시는 봇이 ready 전체를 대상으로 한다
                result.new_posts.append(contest.id)
        else:
            repo.set_status(contest.id, "excluded")
            result.excluded.append(contest.id)

    if result.first_run and any_succeeded:
        repo.kv_set(FIRST_RUN_CUTOFF_KEY,
                    datetime.now(KST).isoformat(timespec="microseconds"))
        repo.kv_set("first_run_done", "1")

    names = {c.name for c in collectors}
    result.failing_sources = sorted(
        n for n in names if repo.consecutive_failures(n) >= FAILURE_ALERT_THRESHOLD)
    return result
