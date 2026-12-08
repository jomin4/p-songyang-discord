"""run_and_publish의 채널 분배를 가짜 채널로 확인한다(실제 디스코드 호출 없음)."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import discord

from contest_radar.discord_ui.bot import RadarBot
from contest_radar.models import Classification, RawContest, Tag


class FakeThread:
    def __init__(self, tid: int) -> None:
        self.id = tid
        self.sent: list[str] = []
        self.posts: list[dict] = []
        self.reject_embeds = False

    async def send(self, content=None, **kw):
        if self.reject_embeds and kw.get("embeds"):
            raise discord.HTTPException(SimpleNamespace(status=400, reason="Bad"), "bad embed")
        self.sent.append(content)
        self.posts.append({"content": content, **kw})


class FakeForum:
    def __init__(self) -> None:
        self.threads: list[dict] = []
        self.available_tags = [SimpleNamespace(id=100), SimpleNamespace(id=200)]
        self.fail_titles: set[str] = set()

    async def create_thread(self, *, name, **kw):
        if any(t in name for t in self.fail_titles):
            raise RuntimeError("forum down")
        thread = FakeThread(1000 + len(self.threads))
        self.threads.append({"name": name, "thread": thread, **kw})
        return SimpleNamespace(thread=thread, message=SimpleNamespace(id=5000 + len(self.threads)))


class FakeText:
    def __init__(self) -> None:
        self.sent: list[tuple[str, discord.AllowedMentions | None]] = []

    async def send(self, content, *, allowed_mentions=None):
        self.sent.append((content, allowed_mentions))


class FakeCollector:
    name = "fake"

    def __init__(self, items):
        self.items = items

    async def fetch(self, client, today):
        return list(self.items)


class FakeClassifier:
    async def classify(self, raw: RawContest) -> Classification:
        is_it = "세미나" not in raw.title
        return Classification(is_it=is_it, tags=[Tag.SECURITY], summary=["요약"],
                              fit_score=90, reason="적합" if is_it else "IT 아님")


async def make_bot(repo, settings, items):
    bot = RadarBot(settings, repo, [FakeCollector(items)], FakeClassifier())
    chans = {"공모전-게시판": FakeForum(), "봇-로그": FakeText(), "알림": FakeText(),
             "제외된-공고": FakeText()}

    async def _channel(name):
        return chans[name]

    bot._channel = _channel  # type: ignore[method-assign]
    repo.kv_set("role:보안·CTF", "77")
    repo.kv_set("role:운영자", "9")
    repo.kv_set("forumtag:보안·CTF", "100")
    repo.kv_set("ch:공모전-게시판", "1")  # /설치가 끝난 상태
    return bot, chans


def test_intents_guilds_only(repo, settings):
    bot = RadarBot(settings, repo, [], FakeClassifier())
    assert bot.intents.value == discord.Intents(guilds=True).value


async def test_first_run_posts_backlog_thread_only(repo, settings, raw):
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    bot, ch = await make_bot(repo, settings, [raw])
    await bot.run_and_publish()
    forum = ch["공모전-게시판"]
    assert len(forum.threads) == 1
    t = forum.threads[0]
    assert t["name"].startswith("첫 수집 공고 목록 (") and "/공모전 게시" in t["content"]
    assert [e.title for e in t["embeds"]] == [raw.title]
    assert ch["알림"].sent == []
    assert repo.get(1).status == "stored"
    assert "첫 수집" in ch["봇-로그"].sent[-1][0]


async def test_later_run_posts_cards_mentions_excluded(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    seminar = replace(raw, source_url="u2", title="보안 세미나", organizer="다른곳")
    bot, ch = await make_bot(repo, settings, [raw, seminar])
    await bot.run_and_publish()
    forum = ch["공모전-게시판"]
    assert len(forum.threads) == 1
    t = forum.threads[0]
    assert t["applied_tags"] == [forum.available_tags[0]]
    assert t["view"].children[0].custom_id == "contest:1:join"
    c = repo.get(1)
    assert c.status == "posted" and c.forum_thread_id == 1000 and c.card_message_id == 5001
    alert = ch["알림"].sent
    assert len(alert) == 1 and alert[0][0].startswith("<@&77> 새 공고 1건") and alert[0][1].roles
    assert ch["제외된-공고"].sent[0][0] == "보안 세미나 · Dev-Event · 사전필터 제외"
    assert ch["봇-로그"].sent[-1][0].startswith("수집 완료 · 가져옴 2 · 신규 1 · 제외 1")


async def test_one_failed_post_does_not_stop_others(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    other = replace(raw, source_url="u2", title="CTF 대회", organizer="다른곳")
    bot, ch = await make_bot(repo, settings, [raw, other])
    ch["공모전-게시판"].fail_titles = {"2026 해커톤"}
    await bot.run_and_publish()
    assert repo.get(1).status == "ready" and repo.get(2).status == "posted"
    logs = [m for m, _ in ch["봇-로그"].sent]
    assert any("공고 #1 게시 실패" in m for m in logs)
    # 실패한 공고는 ready로 남아 다음 실행에서 다시 게시된다(멘션은 그때 한 번).
    ch["공모전-게시판"].fail_titles = set()
    ch["알림"].sent.clear()
    bot.collectors = [FakeCollector([])]
    await bot.run_and_publish()
    assert repo.get(1).status == "posted" and len(ch["공모전-게시판"].threads) == 2
    alert = ch["알림"].sent
    assert len(alert) == 1 and "1건" in alert[0][0] and "2026 해커톤" in alert[0][0]


async def test_failing_sources_mention_operator(repo, settings):
    repo.kv_set("first_run_done", "1")
    bot, ch = await make_bot(repo, settings, [])

    class Broken:
        name = "fake"

        async def fetch(self, client, today):
            raise RuntimeError("boom")

    bot.collectors = [Broken()]
    for _ in range(3):
        await bot.run_and_publish()
    last, mentions = ch["봇-로그"].sent[-1]
    assert last == "<@&9> 수집처 3회 연속 실패: fake" and mentions.roles


async def test_updates_go_to_apply_updates(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    bot, ch = await make_bot(repo, settings, [raw])
    await bot.run_and_publish()
    seen: dict[str, list] = {"notes": [], "titles": [], "cards": []}

    async def post_thread_note(cid, text):
        seen["notes"].append((cid, text))

    async def rename_thread(tid, name):
        seen["titles"].append((tid, name))

    async def edit_card(tid, mid, *, embed, view, attachments=None):
        seen["cards"].append((tid, mid))

    bot.post_thread_note = post_thread_note  # type: ignore[method-assign]
    bot.rename_thread = rename_thread  # type: ignore[method-assign]
    bot.edit_card = edit_card  # type: ignore[method-assign]
    bot.collectors = [FakeCollector([replace(raw, deadline=raw.deadline.replace(day=28))])]
    await bot.run_and_publish()
    assert seen["notes"] == [(1, "마감 연장 12.17 → 12.28")]
    assert seen["titles"][0][0] == 1000 and seen["cards"] == [(1000, 5001)]


def _classified(repo, raw, status, **kw):
    cid = repo.insert_contest(replace(raw, **kw), f"k{kw}")
    repo.set_classification(cid, Classification(is_it=True, tags=[Tag.SECURITY], summary=["요약"],
                                                fit_score=90, reason="적합"))
    repo.set_status(cid, status)
    return cid


async def test_orphaned_ready_contest_posted_next_run(repo, settings, raw):
    # 분류 후 게시 전에 죽은 공고(ready)는 다음 실행에서 게시되고 멘션된다.
    repo.kv_set("first_run_done", "1")
    cid = _classified(repo, raw, "ready")
    bot, ch = await make_bot(repo, settings, [])
    await bot.run_and_publish()
    c = repo.get(cid)
    assert c.status == "posted" and c.forum_thread_id == 1000
    assert len(ch["알림"].sent) == 1


async def test_stored_backlog_not_auto_posted(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    cid = _classified(repo, raw, "stored")
    bot, ch = await make_bot(repo, settings, [])
    await bot.run_and_publish()
    assert repo.get(cid).status == "stored" and ch["공모전-게시판"].threads == []
    assert ch["알림"].sent == []


async def test_run_skipped_before_setup(repo, settings, raw):
    bot, ch = await make_bot(repo, settings, [raw])
    repo._conn.execute("DELETE FROM kv WHERE key='ch:공모전-게시판'")
    await bot.run_and_publish()
    assert repo.is_first_run() and repo.recent_contests(1) == []
    assert ch["공모전-게시판"].threads == []


async def test_publish_manually_concurrent_posts_once(repo, settings, raw):
    import asyncio

    repo.kv_set("first_run_done", "1")
    cid = _classified(repo, raw, "stored")
    bot, ch = await make_bot(repo, settings, [])
    forum = ch["공모전-게시판"]
    real = forum.create_thread

    async def slow(**kw):
        await asyncio.sleep(0)
        return await real(**kw)

    forum.create_thread = slow
    results = await asyncio.gather(bot.publish_manually(cid), bot.publish_manually(cid))
    assert sorted(results) == [False, True]
    assert len(forum.threads) == 1 and len(ch["알림"].sent) == 1
    assert repo.get(cid).status == "posted"


async def test_post_backlog_sends_embeds_without_mentions(repo, settings, raw):
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    items = [replace(raw, source_url=f"u{i}", title=f"공고 {i}") for i in range(12)]
    bot, ch = await make_bot(repo, settings, items)
    await bot.run_and_publish()
    t = ch["공모전-게시판"].threads[0]
    assert len(t["embeds"]) == 10 and t["allowed_mentions"].everyone is False
    assert t["allowed_mentions"].users is False and t["allowed_mentions"].roles is False
    more = t["thread"].posts
    assert len(more) == 1 and len(more[0]["embeds"]) == 2
    assert more[0]["allowed_mentions"].roles is False


def _http_exc():
    return discord.HTTPException(SimpleNamespace(status=400, reason="Bad Request"), "bad embed")


async def test_post_backlog_falls_back_to_text_when_embeds_rejected(repo, settings, raw):
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    items = [replace(raw, source_url=f"u{i}", title=f"공고 {i}") for i in range(12)]
    bot, ch = await make_bot(repo, settings, items)
    forum = ch["공모전-게시판"]
    real_create = forum.create_thread
    calls: list[dict] = []

    async def create(*, name, **kw):
        calls.append(kw)
        if kw.get("embeds"):
            raise _http_exc()
        thread = await real_create(name=name, **kw)
        thread.thread.reject_embeds = True
        return thread

    forum.create_thread = create
    await bot.run_and_publish()
    assert len(calls) == 2 and calls[0]["embeds"] and not calls[1].get("embeds")
    t = forum.threads[0]
    assert "공고 " in t["content"] and len(t["content"]) <= 2000
    assert t["allowed_mentions"].everyone is False and t["allowed_mentions"].roles is False
    posts = t["thread"].posts
    assert len(posts) == 1 and "공고 " in posts[0]["content"] and not posts[0].get("embeds")
    assert posts[0]["allowed_mentions"].roles is False


async def test_post_backlog_attaches_placeholders(repo, settings, raw):
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    items = [replace(raw, source_url=f"u{i}", title=f"공고 {i}") for i in range(12)]
    bot, ch = await make_bot(repo, settings, items)
    await bot.run_and_publish()
    t = ch["공모전-게시판"].threads[0]
    assert [f.filename for f in t["files"]] == ["security.png"]
    more = t["thread"].posts
    assert [f.filename for f in more[0]["files"]] == ["security.png"]
    assert t["allowed_mentions"].roles is False and more[0]["allowed_mentions"].roles is False


async def test_post_backlog_fallback_sends_no_files(repo, settings, raw):
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    bot, ch = await make_bot(repo, settings, [raw])
    forum = ch["공모전-게시판"]
    real = forum.create_thread
    calls: list[dict] = []

    async def create(*, name, **kw):
        calls.append(kw)
        if kw.get("embeds"):
            raise _http_exc()
        return await real(name=name, **kw)

    forum.create_thread = create
    await bot.run_and_publish()
    assert calls[0]["files"] and "files" not in calls[1]


async def test_post_contest_attaches_placeholder_only_without_image(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    other = replace(raw, source_url="u2", title="CTF 대회", organizer="다른곳",
                    image_url="https://x.test/p.png")
    bot, ch = await make_bot(repo, settings, [raw, other])
    await bot.run_and_publish()
    by_name = {t["name"].split("] ")[1]: t for t in ch["공모전-게시판"].threads}
    assert by_name["2026 해커톤"]["file"].filename == "security.png"
    assert "file" not in by_name["CTF 대회"]


async def test_post_backlog_list_records_thread(repo, settings, raw):
    from datetime import date
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    bot, ch = await make_bot(repo, settings, [raw])

    async def boom(*a, **k):
        raise AssertionError("classifier must not be called")

    bot.classifier.classify = boom
    tid = await bot.post_backlog_list(date(2026, 12, 7))
    t = ch["공모전-게시판"].threads[0]
    assert tid == t["thread"].id and repo.kv_get("backlog_thread") == str(tid)
    assert t["allowed_mentions"].roles is False


async def test_post_backlog_list_records_thread_before_remaining_posts(repo, settings, raw):
    from datetime import date
    raw = replace(raw, deadline=raw.deadline.replace(year=2099))
    for i in range(12):
        _classified(repo, raw, "stored", source_url=f"u{i}", title=f"공고 {i}")
    bot, ch = await make_bot(repo, settings, [])
    forum = ch["공모전-게시판"]
    real = forum.create_thread

    async def create(*, name, **kw):
        res = await real(name=name, **kw)

        async def broken(*a, **k):
            raise RuntimeError("send down")

        res.thread.send = broken
        return res

    forum.create_thread = create
    try:
        await bot.post_backlog_list(date(2026, 12, 7))
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected failure")
    assert repo.kv_get("backlog_thread") == str(forum.threads[0]["thread"].id)


async def test_post_contest_tags_deadline_soon_immediately(repo, settings, raw):
    from datetime import timedelta

    from contest_radar.core.dates import today_kst
    repo.kv_set("first_run_done", "1")
    repo.kv_set("forumtag:마감임박", "200")
    cid = _classified(repo, raw, "ready", deadline=today_kst() + timedelta(days=2))
    bot, ch = await make_bot(repo, settings, [])
    assert await bot.post_contest(cid)
    tags = ch["공모전-게시판"].threads[0]["applied_tags"]
    assert {t.id for t in tags} == {100, 200}


async def test_apply_reclassify_refreshes_posted_cards_once(repo, settings, raw):
    from contest_radar.pipeline.rules import RuleClassifier
    cid = repo.insert_contest(raw, "k")
    repo.set_status(cid, "posted")
    repo.mark_posted(cid, 1000, 5001)
    bot, _ = await make_bot(repo, settings, [])
    bot.classifier = RuleClassifier()
    edits, synced = [], []

    async def edit_card(thread_id, message_id, *, embed, view, attachments=None):
        edits.append((thread_id, message_id, embed))

    async def sync_thread_tags(contest_id):
        synced.append(contest_id)

    bot.edit_card = edit_card  # type: ignore[method-assign]
    bot.sync_thread_tags = sync_thread_tags  # type: ignore[method-assign]
    await bot.apply_reclassify()
    assert [(t, m) for t, m, _ in edits] == [(1000, 5001)] and synced == [cid]
    assert "적합도" not in (edits[0][2].footer.text or "")
    await bot.apply_reclassify()  # 두 번째는 아무것도 안 한다
    assert len(edits) == 1 and synced == [cid]


async def test_apply_reclassify_creates_missing_forum_tags_before_sync(repo, settings, raw, monkeypatch):
    """'행사' 태그가 아직 없으면(옛 /설치) 태그를 먼저 만들고 기록한 뒤 스레드 태그를 맞춘다."""
    import contest_radar.discord_ui.bot as bot_mod
    from contest_radar.pipeline.rules import RuleClassifier
    cid = repo.insert_contest(raw, "k")
    repo.set_status(cid, "posted")
    repo.mark_posted(cid, 1000, 5001)
    bot, _ = await make_bot(repo, settings, [])
    bot.classifier = RuleClassifier()
    order: list[str] = []
    guild = object()
    monkeypatch.setattr(bot, "get_guild", lambda gid: guild)

    async def rewrite(g, created, result):
        assert g is guild
        order.append("rewrite")

    def record(g, r, created=None):
        order.append("record")
        r.kv_set("forumtag:행사", "300")

    async def edit_card(*a, **k):
        pass

    async def sync_thread_tags(contest_id):
        order.append("sync")

    monkeypatch.setattr(bot_mod, "_rewrite_forum_tags", rewrite)
    monkeypatch.setattr(bot_mod, "record_ids", record)
    bot.edit_card = edit_card  # type: ignore[method-assign]
    bot.sync_thread_tags = sync_thread_tags  # type: ignore[method-assign]
    await bot.apply_reclassify()
    assert order == ["rewrite", "record", "sync"]


async def test_ensure_forum_tags_skips_when_event_tag_recorded(repo, settings, monkeypatch):
    import contest_radar.discord_ui.bot as bot_mod
    bot, _ = await make_bot(repo, settings, [])
    repo.kv_set("forumtag:행사", "300")
    called = []

    async def rewrite(*a):
        called.append(a)

    monkeypatch.setattr(bot_mod, "_rewrite_forum_tags", rewrite)
    await bot.ensure_forum_tags()
    assert called == []


async def test_apply_reclassify_continues_after_one_card_fails(repo, settings, raw, monkeypatch):
    import contest_radar.discord_ui.bot as bot_mod
    from contest_radar.pipeline.rules import RuleClassifier
    ids = []
    for i in range(2):
        cid = repo.insert_contest(replace(raw, source_url=f"{raw.source_url}?{i}", title=f"{raw.title} {i}"), f"k{i}")
        repo.set_status(cid, "posted")
        repo.mark_posted(cid, 1000 + i, 5001 + i)
        ids.append(cid)
    bot, ch = await make_bot(repo, settings, [])
    repo.kv_set("forumtag:행사", "300")
    bot.classifier = RuleClassifier()
    synced = []

    async def refresh(b, contest_id):
        if contest_id == ids[0]:
            raise RuntimeError("boom")

    async def sync_thread_tags(contest_id):
        synced.append(contest_id)

    monkeypatch.setattr(bot_mod, "refresh_contest_card", refresh)
    bot.sync_thread_tags = sync_thread_tags  # type: ignore[method-assign]
    await bot.apply_reclassify()
    assert synced == [ids[1]]
    assert any(f"#{ids[0]}" in m for m, _ in ch["봇-로그"].sent)


async def test_reclassify_task_error_is_logged(repo, settings, caplog):
    import asyncio
    bot, _ = await make_bot(repo, settings, [])

    async def boom():
        raise RuntimeError("task boom")

    task = asyncio.create_task(boom())
    task.add_done_callback(bot._log_task_error)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert "task boom" in caplog.text
