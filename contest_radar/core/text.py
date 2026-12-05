from __future__ import annotations

import re

_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}|【[^】]*】|<[^>]*>")
_ROUND = re.compile(r"제\s*\d+\s*(?:회|기|차)|\d+\s*(?:회차|회|기|차)(?![가-힣])")
_YEAR = re.compile(r"(?<!\d)20\d{2}\s*년?(?!\d)")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def truncate(s: str | None, n: int) -> str:
    if not s:
        return ""
    return s if len(s) <= n else s[: n - 1] + "…"


def normalize_title(s: str) -> str:
    s = _BRACKETS.sub(" ", s.lower())
    s = _ROUND.sub(" ", s)
    s = _YEAR.sub(" ", s)
    s = _PUNCT.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def dedupe_key(title: str, organizer: str | None) -> str:
    org = re.sub(r"\s+", " ", organizer.lower()).strip() if organizer else ""
    return f"{normalize_title(title)}|{org}"


_NOT_SLUG = re.compile(r"[^0-9a-zA-Z가-힣\s]")


def slugify_short(title: str, limit: int = 12) -> str:
    """한글·영숫자만 남기고 공백은 `-`로, 소문자, 최대 `limit`자."""
    words = _NOT_SLUG.sub("", title).lower().split()
    return "-".join(words)[:limit].strip("-")
