from __future__ import annotations

import asyncio
import html as _html
import logging
import re
import time
from dataclasses import dataclass
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Protocol
from urllib.parse import quote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from contest_radar.config import Settings
from contest_radar.core.text import truncate
from contest_radar.models import RawContest

USER_AGENT = "contest-radar-bot/1.0"
TIMEOUT_SECONDS = 20
MIN_INTERVAL_SECONDS = 1.0

log = logging.getLogger(__name__)


def html_text(markup: str | None) -> str:
    """HTML 조각을 공백으로 이어 붙인 평문으로 바꾼다(잘린 태그, 엔티티 포함)."""
    text = re.sub(r"<[^>]*>|<[^>]*$", " ", markup or "")
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


class RobotsDisallowed(Exception):
    """robots.txt가 해당 URL 수집을 막는다."""

    def __init__(self, url: str) -> None:
        super().__init__(f"robots.txt disallows {url}")
        self.url = url


class Collector(Protocol):
    name: str

    async def fetch(self, client: httpx.AsyncClient, today: date) -> list[RawContest]: ...


REGISTRY: dict[str, Callable[[Settings], Collector]] = {}


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
    )


class HostThrottle:
    """같은 호스트로 가는 요청 사이에 최소 간격을 둔다."""

    def __init__(
        self,
        min_interval: float = MIN_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def wait(self, host: str, min_interval: float | None = None) -> None:
        interval = self.min_interval if min_interval is None else min_interval
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last.get(host)
            if last is not None:
                delay = interval - (self._clock() - last)
                if delay > 0:
                    await self._sleep(delay)
            self._last[host] = self._clock()


_throttle = HostThrottle()


ROBOTS_TTL_SECONDS = 24 * 3600


@dataclass
class _RobotsEntry:
    parser: RobotFileParser | None  # None이면 robots.txt가 없다는 뜻이므로 전부 허용한다
    crawl_delay: float
    expires: float


_robots: dict[str, _RobotsEntry] = {}
_robots_allow_all = False


def reset_robots_cache(*, allow_all: bool = False) -> None:
    """robots.txt 캐시를 비운다. allow_all=True면 robots.txt를 확인하지 않는다(테스트용)."""
    global _robots_allow_all
    _robots.clear()
    _robots_allow_all = allow_all


async def _robots_for(
    client: httpx.AsyncClient, scheme: str, host: str, throttle: HostThrottle
) -> _RobotsEntry:
    now = throttle._clock()
    cached = _robots.get(host)
    if cached is not None and cached.expires > now:
        return cached
    try:
        await throttle.wait(host)
        resp = await client.get(f"{scheme}://{host}/robots.txt")
    except httpx.HTTPError:
        log.warning("robots.txt 가져오기 실패, 이번만 허용으로 처리: %s", host)
        return _RobotsEntry(None, 0.0, 0.0)
    if resp.status_code >= 500 or resp.status_code == 429:  # 일시 오류는 캐시하지 않는다
        log.warning("robots.txt %s 응답, 이번만 허용으로 처리: %s", resp.status_code, host)
        return _RobotsEntry(None, 0.0, 0.0)
    parser: RobotFileParser | None = None
    delay = 0.0
    if resp.status_code == 200:
        parser = RobotFileParser()
        parser.parse(resp.text.splitlines())
        delay = float(parser.crawl_delay(USER_AGENT) or 0)
    entry = _RobotsEntry(parser, delay, throttle._clock() + ROBOTS_TTL_SECONDS)
    _robots[host] = entry
    return entry


async def _polite_request(
    client: httpx.AsyncClient, method: str, url: str, throttle: HostThrottle | None, **kw
) -> httpx.Response:
    th = throttle or _throttle
    parts = urlsplit(url)
    host = parts.netloc.lower()
    interval = None
    if not _robots_allow_all:
        entry = await _robots_for(client, parts.scheme or "https", host, th)
        if entry.parser is not None and not entry.parser.can_fetch(USER_AGENT, url):
            raise RobotsDisallowed(url)
        interval = max(th.min_interval, entry.crawl_delay)
    await th.wait(host, interval)
    return await client.request(method, url, **kw)


async def polite_get(
    client: httpx.AsyncClient, url: str, *, throttle: HostThrottle | None = None, **kw
) -> httpx.Response:
    return await _polite_request(client, "GET", url, throttle, **kw)


async def polite_post(
    client: httpx.AsyncClient, url: str, *, throttle: HostThrottle | None = None, **kw
) -> httpx.Response:
    """polite_get과 같은 robots.txt·간격 규칙을 지키는 POST(GraphQL, JSON API용)."""
    return await _polite_request(client, "POST", url, throttle, **kw)


_PATH_SAFE = "/%:@!$&'()*+,;=-._~"
URL_MAX = 2000


def https_url(url: str | None, base: str | None = None) -> str | None:
    """이미지 주소를 절대 https URL로 정리한다. 못 만들면 None."""
    url = (url or "").strip()
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    elif base and not url.startswith(("http://", "https://")):
        url = urljoin(base, url)
    if not url.startswith("https://") or re.search(r"[\x00-\x1f\x7f]", url):
        return None
    scheme, rest = url.split("://", 1)
    m = re.search(r"[?#]", rest)
    head, tail = (rest[: m.start()], rest[m.start():]) if m else (rest, "")
    host, sep, path = head.partition("/")
    path = quote(re.sub(r"/{2,}", "/", path.lstrip("/")), safe=_PATH_SAFE)
    result = f"{scheme}://{host}{sep}{path}{tail}"
    if len(result) > URL_MAX or re.search(r"[\s\x00-\x1f\x7f]", result):
        return None  # 디스코드가 임베드 URL 하나로 메시지 전체를 거절하므로 안전하지 않으면 버린다
    return result


def count_text(value: object, template: str) -> str | None:
    """'7,618명 등록'처럼 천 단위 쉼표 숫자를 문구에 넣는다. 숫자가 아니거나 0이면 None."""
    try:
        n = int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return template.format(n=f"{n:,}") if n > 0 else None


_LOCATION_LABELS = {
    "online": "온라인",
    "digital only": "온라인",
    "in person": "오프라인",
    "hybrid": "온·오프라인 병행",
    "virtual": "온라인",
    "remote": "온라인",
    "online only": "온라인",
}
LOCATION_MAX = 30


def location_label(label: str | None) -> str:
    """영문 개최 방식 라벨(Online, In Person 등)을 한국어로 바꾼다. 모르는 값은 그대로 둔다."""
    text = (label or "").strip()
    return _LOCATION_LABELS.get(text.lower(), text)


def join_location(*parts: str | None) -> str | None:
    """빈 조각을 빼고 ' · '로 잇고 30자로 자른다. 비면 None."""
    return truncate(" · ".join(p.strip() for p in parts if p and p.strip()), LOCATION_MAX) or None
