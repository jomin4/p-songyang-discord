from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Protocol
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from contest_radar.config import Settings
from contest_radar.models import RawContest

USER_AGENT = "contest-radar-bot/1.0"
TIMEOUT_SECONDS = 20
MIN_INTERVAL_SECONDS = 1.0

log = logging.getLogger(__name__)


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

    async def wait(self, host: str) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last.get(host)
            if last is not None:
                delay = self.min_interval - (self._clock() - last)
                if delay > 0:
                    await self._sleep(delay)
            self._last[host] = self._clock()


_throttle = HostThrottle()


# 호스트별 robots.txt 파서. None이면 robots.txt가 없거나 못 읽었다는 뜻이므로 전부 허용한다.
_robots: dict[str, RobotFileParser | None] = {}
_robots_allow_all = False


def reset_robots_cache(*, allow_all: bool = False) -> None:
    """robots.txt 캐시를 비운다. allow_all=True면 robots.txt를 확인하지 않는다(테스트용)."""
    global _robots_allow_all
    _robots.clear()
    _robots_allow_all = allow_all


async def _robots_for(
    client: httpx.AsyncClient, scheme: str, host: str, throttle: HostThrottle
) -> RobotFileParser | None:
    if host in _robots:
        return _robots[host]
    parser: RobotFileParser | None = None
    try:
        await throttle.wait(host)
        resp = await client.get(f"{scheme}://{host}/robots.txt")
        if resp.status_code == 200:
            parser = RobotFileParser()
            parser.parse(resp.text.splitlines())
    except httpx.HTTPError:
        log.warning("robots.txt 가져오기 실패, 허용으로 처리: %s", host)
    _robots[host] = parser
    return parser


async def polite_get(
    client: httpx.AsyncClient, url: str, *, throttle: HostThrottle | None = None, **kw
) -> httpx.Response:
    th = throttle or _throttle
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if not _robots_allow_all:
        parser = await _robots_for(client, parts.scheme or "https", host, th)
        if parser is not None and not parser.can_fetch(USER_AGENT, url):
            raise RobotsDisallowed(url)
    await th.wait(host)
    return await client.get(url, **kw)
