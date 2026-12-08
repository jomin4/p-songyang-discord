from __future__ import annotations

import re
from typing import Literal

from contest_radar.config import Settings
from contest_radar.models import RawContest


def _contains(text: str, term: str) -> bool:
    term = term.lower()
    if term.isascii():  # 영문 약어("ai")가 다른 단어 안에서 걸리지 않게 경계를 둔다.
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text


def prefilter(raw: RawContest, s: Settings) -> Literal["exclude", "pass"]:
    if raw.category_hint and raw.category_hint in s.excluded_categories:
        return "exclude"
    text = f"{raw.title} {raw.description}".lower()
    if any(_contains(text, w) for w in s.blacklist) and not any(
        _contains(text, w) for w in s.whitelist
    ):
        return "exclude"
    return "pass"
