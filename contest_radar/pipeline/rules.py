"""AI 없이 공고를 분류한다: 수집처 고정 태그 -> 제목 키워드 -> 수집처 분류 보충."""
from __future__ import annotations

import re
from typing import Literal

from contest_radar.models import Classification, RawContest, Tag

# 사이트 자체가 한 분야만 다루는 수집처.
SOURCE_TAGS: dict[str, Tag] = {
    "ctftime": Tag.SECURITY,
    "devpost": Tag.HACKATHON,
    "mlh": Tag.HACKATHON,
    "itchio": Tag.GAME,
}

KEYWORDS: dict[Tag, tuple[str, ...]] = {
    Tag.HACKATHON: ("해커톤", "hackathon", "아이디어톤", "메이커톤"),
    Tag.SECURITY: ("보안", "ctf", "해킹", "security", "취약점", "정보보호"),
    Tag.GAME: ("게임", "game", "게임잼"),
    Tag.WEBAPP: ("웹", "앱", "모바일", "web", "app", "플랫폼 개발", "서비스 개발"),
    Tag.AI: ("ai", "인공지능", "데이터", "머신러닝", "딥러닝", "llm", "생성형", "빅데이터", "프롬프트"),
}

# 키워드로 맞추지 않을 단어(앞 글자가 겹치는 다른 분야).
_FALSE_FRIENDS = ("웹툰", "웹소설")

EVENT_KINDS = ("컨퍼런스", "세미나")


def _contains(text: str, term: str) -> bool:
    """영문 약어("ai", "app")는 단어 경계로만 맞춘다. 한글은 부분 문자열."""
    if term.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text


def field_tags(raw: RawContest) -> list[Tag]:
    tags: list[Tag] = []
    if raw.source in SOURCE_TAGS:
        tags.append(SOURCE_TAGS[raw.source])
    # 키워드는 제목에서만 찾는다. 수집처 분류 이름("게임/소프트웨어", "웹/모바일/IT")에도 키워드가
    # 들어 있어, 분류까지 보면 그 카테고리 공고 전부에 같은 태그가 붙는다. 분류는 아래 보충에만 쓴다.
    text = raw.title.lower()
    for word in _FALSE_FRIENDS:
        text = text.replace(word, " ")
    for tag, words in KEYWORDS.items():
        if tag not in tags and any(_contains(text, w) for w in words):
            tags.append(tag)
    if not tags:
        hint = raw.category_hint or ""
        if "웹/모바일/IT" in hint:
            tags.append(Tag.WEBAPP)
        elif raw.source == "dev_event" and hint == "해커톤":
            tags.append(Tag.HACKATHON)
    return tags


def event_format(location: str | None) -> Literal["online", "offline"] | None:
    loc = (location or "").strip()
    if loc == "온라인":
        return "online"
    if loc.startswith("오프라인"):
        return "offline"
    return None


class RuleClassifier:
    """외부 호출이 없어 실패하지 않는다. 제외는 사전필터가 맡으므로 is_it은 항상 True."""

    async def classify(self, raw: RawContest) -> Classification:
        kind = "event" if raw.source == "dev_event" and raw.category_hint in EVENT_KINDS else "contest"
        return Classification(is_it=True, tags=field_tags(raw), summary=[],
                              format=event_format(raw.location), kind=kind)
