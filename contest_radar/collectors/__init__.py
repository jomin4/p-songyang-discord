from contest_radar.collectors import ctftime, dev_event, devpost, linkareer, thinkgood, wevity, contestkorea, itchio, mlh  # noqa: F401  (REGISTRY 채우기)
from contest_radar.collectors.base import REGISTRY, Collector
from contest_radar.config import Settings


def build_collectors(s: Settings) -> list[Collector]:
    """설정에서 켜져 있고 구현된 수집기만 설정 순서대로 만든다."""
    return [REGISTRY[name](s) for name, on in s.sources.items() if on and name in REGISTRY]
