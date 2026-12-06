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


def _fake_throttle(min_interval=1.0):
    now = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)
        now[0] += s

    return base.HostThrottle(min_interval=min_interval, clock=lambda: now[0], sleep=fake_sleep), now, sleeps


@pytest.mark.real_robots
async def test_crawl_delay_is_honored(respx_mock):
    respx_mock.get("https://c.test/robots.txt").respond(text="User-agent: *\nCrawl-delay: 5\n")
    respx_mock.get(url__regex=r"https://c\.test/p.*").respond(text="ok")
    th, _, sleeps = _fake_throttle()
    async with httpx.AsyncClient() as c:
        await base.polite_get(c, "https://c.test/p1", throttle=th)
        await base.polite_get(c, "https://c.test/p2", throttle=th)
    assert sleeps and abs(sleeps[-1] - 5.0) < 1e-9


@pytest.mark.real_robots
async def test_robots_cache_expires_after_ttl(respx_mock):
    robots = respx_mock.get("https://t.test/robots.txt").respond(text="User-agent: *\nDisallow:\n")
    respx_mock.get("https://t.test/a").respond(text="ok")
    th, now, _ = _fake_throttle()
    async with httpx.AsyncClient() as c:
        await base.polite_get(c, "https://t.test/a", throttle=th)
        now[0] += base.ROBOTS_TTL_SECONDS - 10
        await base.polite_get(c, "https://t.test/a", throttle=th)
        assert robots.call_count == 1
        now[0] += 20
        await base.polite_get(c, "https://t.test/a", throttle=th)
        assert robots.call_count == 2


@pytest.mark.real_robots
async def test_robots_failures_and_5xx_not_cached_but_404_is(respx_mock):
    respx_mock.get("https://f.test/a").respond(text="ok")
    respx_mock.get("https://s.test/a").respond(text="ok")
    respx_mock.get("https://n.test/a").respond(text="ok")
    fail = respx_mock.get("https://f.test/robots.txt").mock(side_effect=httpx.ConnectError("x"))
    srv = respx_mock.get("https://s.test/robots.txt").respond(503)
    nf = respx_mock.get("https://n.test/robots.txt").respond(404)
    respx_mock.get("https://l.test/a").respond(text="ok")
    limited = respx_mock.get("https://l.test/robots.txt").respond(429)  # 5xx처럼 캐시하지 않는다
    th, _, _ = _fake_throttle(0)
    async with httpx.AsyncClient() as c:
        for host in "fsnl":
            await base.polite_get(c, f"https://{host}.test/a", throttle=th)
            await base.polite_get(c, f"https://{host}.test/a", throttle=th)
    assert fail.call_count == 2 and srv.call_count == 2 and nf.call_count == 1
    assert limited.call_count == 2


@pytest.mark.real_robots
async def test_polite_post_obeys_robots(respx_mock):
    respx_mock.get("https://p.test/robots.txt").respond(text="User-agent: *\nDisallow: /private\n")
    ok = respx_mock.post("https://p.test/api").respond(json={"ok": True})
    private = respx_mock.post("https://p.test/private/api").respond(json={})
    async with httpx.AsyncClient() as c:
        assert (await base.polite_post(c, "https://p.test/api", json={"a": 1})).json() == {"ok": True}
        with pytest.raises(base.RobotsDisallowed):
            await base.polite_post(c, "https://p.test/private/api", json={})
    assert ok.called and not private.called


def test_html_text_strips_tags_entities_and_truncated_tag():
    assert base.html_text("<p>a</p><p>b&nbsp;&amp;c</p><span style='x") == "a b &c"
    assert base.html_text(None) == ""


def test_https_url_cases():
    assert base.https_url("http://a.test/x.png") is None
    assert base.https_url(None) is None and base.https_url("  ") is None
    assert base.https_url("//cdn.test/x.png") == "https://cdn.test/x.png"
    assert base.https_url("/img/x.png", base="https://a.test/p/") == "https://a.test/img/x.png"
    assert base.https_url("/img/x.png") is None
    assert base.https_url("https://a.org//media//x.png") == "https://a.org/media/x.png"
    assert base.https_url("https://a.test/i?u=https://x/y#f//g") == "https://a.test/i?u=https://x/y#f//g"
    assert base.https_url("https://a.test//i//j?u=//x") == "https://a.test/i/j?u=//x"


def test_count_text_cases():
    assert base.count_text(0, "{n}명") is None
    assert base.count_text("abc", "{n}명") is None
    assert base.count_text(None, "{n}명") is None
    assert base.count_text(1234, "{n}명 등록") == "1,234명 등록"
    assert base.count_text("7,618", "{n}팀") == "7,618팀"


def test_location_helpers():
    assert base.location_label("Digital Only") == "온라인"
    assert base.location_label("ONLINE") == "온라인"
    assert base.location_label("in person") == "오프라인"
    assert base.location_label("Hybrid") == "온·오프라인 병행"
    assert base.location_label("Seoul") == "Seoul"
    joined = base.join_location("오프라인", "x" * 40)
    assert len(joined) == 30 and joined.endswith("…") and joined.startswith("오프라인 · x")
    assert base.location_label("Virtual") == "온라인"
    assert base.location_label("Remote") == "온라인"
    assert base.location_label("Online Only") == "온라인"
    assert base.join_location(None, " ") is None


def test_https_url_hardening():
    assert base.https_url("https://a.test/upload/a b.jpg") == "https://a.test/upload/a%20b.jpg"
    assert base.https_url("https://a.test/업로드/사진.jpg") == (
        "https://a.test/%EC%97%85%EB%A1%9C%EB%93%9C/%EC%82%AC%EC%A7%84.jpg")
    assert base.https_url("https://a.test/a%23b%20c.jpg") == "https://a.test/a%23b%20c.jpg"
    assert base.https_url("https://a.test/x.png?a=1&b=2#f") == "https://a.test/x.png?a=1&b=2#f"
    assert base.https_url("https://a.test/x.png?q=a b") is None
    assert base.https_url("https://a.test/x\n.png") is None
    assert base.https_url("https://a.test/x\x00.png") is None
    assert base.https_url("https://a.test/" + "a" * 2000) is None
    assert base.https_url("https://a.test/" + "a" * 1900) is not None
