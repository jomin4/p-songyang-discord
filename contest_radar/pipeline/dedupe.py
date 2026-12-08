from __future__ import annotations

import re

from rapidfuzz import fuzz

from contest_radar.core.text import normalize_title
from contest_radar.db import Repo
from contest_radar.models import Contest, RawContest

RECENT_DAYS = 90
ORGANIZER_SIMILARITY = 80
_CORP_MARKS = re.compile(r"\(주\)|㈜|주식회사|\(사\)|사단법인|\(재\)|재단법인")
_NON_WORD = re.compile(r"[\W_]+")


def normalize_organizer(org: str | None) -> str:
    """법인 표기, 공백, 문장부호를 지우고 소문자로 바꾼다. 비면 ''."""
    if not org:
        return ""
    return _NON_WORD.sub("", _CORP_MARKS.sub("", org)).lower()


def organizers_similar(a: str | None, b: str | None) -> bool:
    """수집처마다 주최 표기가 다르므로(약칭 병기, '/'로 이어 붙임) 포함 관계나 부분 유사도로 본다."""
    na, nb = normalize_organizer(a), normalize_organizer(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    return fuzz.partial_ratio(na, nb) >= ORGANIZER_SIMILARITY


def _same_contest(raw: RawContest, c: Contest) -> bool:
    if not normalize_organizer(raw.organizer) or not normalize_organizer(c.organizer):
        return True  # 주최를 모르면 제목만으로 판단한다
    if raw.deadline is not None and raw.deadline == c.deadline:
        return True
    return organizers_similar(raw.organizer, c.organizer)


def find_duplicate(repo: Repo, raw: RawContest, threshold: int) -> Contest | None:
    """같은 URL이면 바로 중복. 아니면 최근 90일 공고 중 제목 유사도가 기준 이상이고,
    주최가 비슷하거나 마감일이 같거나 한쪽 주최를 모르면 중복으로 본다."""
    same_url = repo.find_by_url(raw.source_url)
    if same_url:
        return same_url
    title = normalize_title(raw.title)
    for c in repo.recent_contests(RECENT_DAYS):
        if fuzz.token_set_ratio(title, normalize_title(c.title)) >= threshold \
                and _same_contest(raw, c):
            return c
    return None
