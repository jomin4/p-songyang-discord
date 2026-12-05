from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from contest_radar.collectors import base
from contest_radar.config import Settings
from contest_radar.db import Repo
from contest_radar.models import Classification, Contest, RawContest, Tag

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_real_waiting(request, monkeypatch):
    """요청 간격 sleep을 없애고 robots.txt 확인은 기본으로 꺼 둔다(real_robots 마커로 켠다)."""
    monkeypatch.setattr(base, "_throttle", base.HostThrottle(min_interval=0))
    base.reset_robots_cache(allow_all="real_robots" not in request.keywords)
    yield
    base.reset_robots_cache()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        discord_token="t", anthropic_api_key="k", guild_id=1,
        blacklist=["포스터", "디자인 공모", "수기", "글쓰기", "에세이", "시 공모", "영상", "UCC",
                   "숏폼", "마케팅", "서포터즈", "기자단", "사진", "슬로건", "네이밍", "캐릭터",
                   "웹툰", "캘리그라피", "홍보대사"],
        whitelist=["해커톤", "hackathon", "개발", "프로그래밍", "코딩", "SW", "소프트웨어", "앱",
                   "웹", "게임", "game jam", "보안", "CTF", "해킹", "AI", "인공지능", "데이터",
                   "알고리즘", "로봇", "임베디드", "블록체인"],
    )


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
