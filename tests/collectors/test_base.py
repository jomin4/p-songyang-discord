import httpx
import pytest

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


@pytest.mark.real_robots
async def test_polite_get_blocks_disallowed_path(respx_mock):
    robots = respx_mock.get("https://r.test/robots.txt").respond(
        text="User-agent: *\nDisallow: /private\n"
    )
    page = respx_mock.get("https://r.test/public").respond(text="ok")
    private = respx_mock.get("https://r.test/private/x").respond(text="secret")
    async with httpx.AsyncClient() as c:
        assert (await base.polite_get(c, "https://r.test/public")).text == "ok"
        with pytest.raises(base.RobotsDisallowed):
            await base.polite_get(c, "https://r.test/private/x")
    assert robots.call_count == 1  # 호스트당 한 번만 가져온다
    assert page.called and not private.called


@pytest.mark.real_robots
async def test_polite_get_allows_when_robots_missing_or_fails(respx_mock):
    respx_mock.get("https://m.test/robots.txt").respond(404)
    respx_mock.get("https://m.test/a").respond(text="ok")
    respx_mock.get("https://e.test/robots.txt").mock(side_effect=httpx.ConnectError("down"))
    respx_mock.get("https://e.test/a").respond(text="ok")
    async with httpx.AsyncClient() as c:
        assert (await base.polite_get(c, "https://m.test/a")).text == "ok"
        assert (await base.polite_get(c, "https://e.test/a")).text == "ok"


@pytest.mark.real_robots
async def test_robots_checked_with_bot_user_agent(respx_mock):
    respx_mock.get("https://u.test/robots.txt").respond(
        text="User-agent: contest-radar-bot\nDisallow: /\n\nUser-agent: *\nDisallow:\n"
    )
    async with httpx.AsyncClient() as c:
        with pytest.raises(base.RobotsDisallowed):
            await base.polite_get(c, "https://u.test/a")
