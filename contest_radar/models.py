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

# 분야 태그 = 알림 역할 (이름이 같다).
TAG_ROLE: dict[Tag, str] = dict(TAG_LABELS)

# 프로젝트 채널 이름 전용 (짧은 슬러그).
TAG_SLUG: dict[Tag, str] = {
    Tag.HACKATHON: "해커톤",
    Tag.SECURITY: "보안",
    Tag.GAME: "게임",
    Tag.WEBAPP: "웹앱",
    Tag.AI: "ai",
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

ETC_LABEL = "기타"
FORMAT_TAG_LABELS: dict[str, str] = {"online": "온라인", "offline": "오프라인"}
SOON_LABEL = "마감임박"
CONFIRMED_LABEL = "참가확정"
EVENT_LABEL = "행사"  # 컨퍼런스·세미나
SOON_DAYS = 3

FORUM_TAG_EMOJI: dict[str, str] = {
    "해커톤": "🏆", "보안·CTF": "🛡️", "게임": "🎮", "웹·앱": "🌐", "AI·데이터": "🤖",
    "기타": "📦", "국내": "🇰🇷", "해외": "🌏", "온라인": "💻", "오프라인": "📍",
    "마감임박": "⏰", "참가확정": "✅", "행사": "🎤",
}
ALL_FORUM_TAGS: tuple[str, ...] = (
    *TAG_LABELS.values(), ETC_LABEL, *REGION_LABELS.values(),
    *FORMAT_TAG_LABELS.values(), SOON_LABEL, CONFIRMED_LABEL, EVENT_LABEL,
)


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
    # 예전 AI 분류 결과도 읽을 수 있게 기본값을 둔다(규칙 분류는 채우지 않는다).
    fit_score: int = Field(default=0, ge=0, le=100)
    reason: str = ""
    kind: Literal["contest", "event"] = "contest"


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
