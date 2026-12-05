import httpx

from contest_radar.collectors import base


def test_make_client_defaults():
    c = base.make_client()
    assert c.headers["user-agent"] == "contest-radar-bot/1.0"
    assert c.timeout.read == 20
    assert c.follow_redirects is True


async def test_polite_get_spaces_requests_per_host(respx_mock):
    respx_mock.get(url__regex=r"https://a\.test/.*").respond(text="ok")
    respx_mock.get(url__regex=r"https://b\.test/.*").respond(text="ok")
    sleeps: list[float] = []
    now = [100.0]

    async def fake_sleep(s):
        sleeps.append(s)
        now[0] += s

    th = base.HostThrottle(min_interval=1.0, clock=lambda: now[0], sleep=fake_sleep)
    async with httpx.AsyncClient() as c:
        await base.polite_get(c, "https://a.test/1", throttle=th)
        await base.polite_get(c, "https://a.test/2", throttle=th)
        await base.polite_get(c, "https://b.test/1", throttle=th)
    assert len(sleeps) == 1 and abs(sleeps[0] - 1.0) < 1e-9
