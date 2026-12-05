from __future__ import annotations

from rapidfuzz import fuzz

from contest_radar.core.text import normalize_title
from contest_radar.db import Repo
from contest_radar.models import Contest, RawContest

RECENT_DAYS = 90


def find_duplicate(repo: Repo, raw: RawContest, threshold: int) -> Contest | None:
    same_url = repo.find_by_url(raw.source_url)
    if same_url:
        return same_url
    if raw.organizer is None:
        candidates = repo.recent_contests(RECENT_DAYS)
    else:
        candidates = repo.candidates_by_organizer(raw.organizer)
    title = normalize_title(raw.title)
    for c in candidates:
        if fuzz.token_set_ratio(title, normalize_title(c.title)) >= threshold:
            return c
    return None
