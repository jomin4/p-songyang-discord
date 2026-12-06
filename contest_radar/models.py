from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Tag(StrEnum):
    HACKATHON = "hackathon"
    SECURITY = "security"
    GAME = "game"
    WEBAPP = "webapp"
    AI = "ai"


TAG_LABELS: dict[Tag, str] = {
    Tag.HACKATHON: "해커톤",
    Tag.SECURITY: "보안·CTF",
    Tag.GAME: "게임",
    Tag.WEBAPP: "웹·앱",
    Tag.AI: "AI·데이터",
}

TAG_ROLE: dict[Tag, str] = {
    Tag.HACKATHON: "해커톤",
    Tag.SECURITY: "보안",
    Tag.GAME: "게임",
    Tag.WEBAPP: "웹앱",
    Tag.AI: "AI",
}

TAG_COLOR: dict[Tag, int] = {
    Tag.HACKATHON: 0xE67E22,
    Tag.SECURITY: 0xE74C3C,
    Tag.GAME: 0x9B59B6,
    Tag.WEBAPP: 0x3498DB,
    Tag.AI: 0x2ECC71,
}

Region = Literal["domestic", "overseas"]
REGION_LABELS: dict[str, str] = {"domestic": "국내", "overseas": "해외"}


@dataclass
class RawContest:
    source: str
    source_url: str
    title: str
    organizer: str | None
    region: Region
    category_hint: str | None
    deadline: date | None
    event_start: date | None
    event_end: date | None
    prize_text: str | None
    description: str
    image_url: str | None = None
    popularity: str | None = None
    location: str | None = None


class Classification(BaseModel):
    is_it: bool
    tags: list[Tag]
    summary: list[str] = Field(max_length=3)
    deadline: date | None = None
    event_date: date | None = None
    submission_date: date | None = None
    prize: str | None = None
    team_size: str | None = None
    eligibility: str | None = None
    format: Literal["online", "offline", "hybrid"] | None = None
    fit_score: int = Field(ge=0, le=100)
    reason: str


# pending_classification -> (excluded | stored | ready) -> posted -> confirmed -> closed
# - stored: 첫 실행 백로그(또는 첫 실행 전에 들어온 공고). 자동 게시하지 않고 `/공모전 게시`로만 올린다.
# - ready: 분류가 끝나 자동 게시를 기다리는 공고(outbox). 매 실행이 게시를 시도하고, 성공해야 posted.
ContestStatus = Literal[
    "pending_classification", "excluded", "stored", "ready", "posted", "confirmed", "closed"
]


@dataclass
class Contest:
    source: str
    source_url: str
    title: str
    organizer: str | None
    region: Region
    category_hint: str | None
    deadline: date | None
    event_start: date | None
    event_end: date | None
    prize_text: str | None
    description: str
    id: int
    classification: Classification | None
    status: ContestStatus
    forum_thread_id: int | None
    card_message_id: int | None
    dedupe_key: str
    created_at: datetime
    image_url: str | None = None
    popularity: str | None = None
    location: str | None = None


def effective_deadline(c: Contest) -> date | None:
    """공고의 마감, 없으면 분류 결과의 마감. 카드·스레드 제목·백로그·다이제스트·리마인드가 함께 쓴다."""
    return c.deadline or (c.classification.deadline if c.classification else None)
