from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from contest_radar.config import Settings
from contest_radar.models import RawContest

USER_AGENT = "contest-radar-bot/1.0"
TIMEOUT_SECONDS = 20
MIN_INTERVAL_SECONDS = 1.0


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


async def polite_get(
    client: httpx.AsyncClient, url: str, *, throttle: HostThrottle | None = None, **kw
) -> httpx.Response:
    await (throttle or _throttle).wait(urlsplit(url).netloc.lower())
    return await client.get(url, **kw)
