from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from contest_radar.config import Settings
from contest_radar.db import Repo
from contest_radar.models import Classification, Contest, RawContest, Tag

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def settings() -> Settings:
    return Settings(discord_token="t", anthropic_api_key="k", guild_id=1)


@pytest.fixture
def raw() -> RawContest:
    return RawContest(
        source="dev_event",
        source_url="https://example.com/hackathon",
        title="2026 해커톤",
        organizer="테스트주관",
        region="domestic",
        category_hint="해커톤",
        deadline=date(2026, 12, 17),
        event_start=date(2026, 12, 20),
        event_end=date(2026, 12, 21),
        prize_text="대상 500만원",
        description="IT 해커톤입니다.",
    )


@pytest.fixture
def repo():
    r = Repo(":memory:")
    r.init_schema()
    return r


@pytest.fixture
def contest(raw: RawContest) -> Contest:
    return Contest(
        **vars(raw),
        id=1,
        classification=Classification(
            is_it=True,
            tags=[Tag.SECURITY],
            summary=["요약1"],
            deadline=raw.deadline,
            fit_score=80,
            reason="적합",
        ),
        status="stored",
        forum_thread_id=None,
        card_message_id=None,
        dedupe_key="k",
        created_at=datetime(2026, 12, 5, 9, 0),
    )


def with_cls(contest: Contest, **fields) -> Contest:
    """분류 필드만 바꾼 복사본."""
    assert contest.classification is not None
    return replace(contest, classification=contest.classification.model_copy(update=fields))


def fixture_text(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def fixture_json(name: str):
    return json.loads(fixture_text(name))


def _insert(repo: Repo, raw: RawContest, key: str, status: str, **kw) -> int:
    cid = repo.insert_contest(replace(raw, **kw), key)
    repo.set_status(cid, status)
    return cid


@pytest.fixture
def contest_id(repo, raw) -> int:
    return _insert(repo, raw, "k-stored", "stored")


@pytest.fixture
def posted_id(repo, raw) -> int:
    return _insert(repo, raw, "k-posted", "posted")


@pytest.fixture
def confirmed_id(repo, raw) -> int:
    return _insert(repo, raw, "k-confirmed", "confirmed")


@pytest.fixture
def posted_id_deadline_in_7_days(repo, raw) -> int:
    return _insert(repo, raw, "k-posted-7", "posted", deadline=date(2026, 12, 12))
