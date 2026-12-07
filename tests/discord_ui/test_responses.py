import asyncio

import pytest

from contest_radar.discord_ui.views import (
    ROLE_CHOICES, ResponseLocked, apply_response, refresh_card)


def test_double_join_single_row(repo, posted_id):
    apply_response(repo, posted_id, 7, "join", "백엔드")
    apply_response(repo, posted_id, 7, "join", "보안")
    assert [(r.user_id, r.role) for r in repo.responses(posted_id)] == [(7, "보안")]


def test_locked_after_confirm(repo, posted_id):
    repo.set_status(posted_id, "confirmed")
    with pytest.raises(ResponseLocked):
        apply_response(repo, posted_id, 7, "join", None)


def test_locked_when_closed(repo, posted_id):
    repo.set_status(posted_id, "closed")
    with pytest.raises(ResponseLocked):
        apply_response(repo, posted_id, 7, "decline", None)


def test_change_join_to_decline_drops_role(repo, posted_id):
    apply_response(repo, posted_id, 7, "join", "AI")
    rows = apply_response(repo, posted_id, 7, "decline", "AI")
    assert [(r.choice, r.role) for r in rows] == [("decline", None)]


def test_role_choices():
    assert ROLE_CHOICES == ["프론트엔드", "백엔드", "보안", "기획/디자인", "AI", "아직 모름"]


def test_refresh_card_edits_embed_with_responses(repo, posted_id):
    apply_response(repo, posted_id, 7, "join", "보안")
    seen = {}

    class FakeMessage:
        async def edit(self, **kw):
            seen.update(kw)

    asyncio.run(refresh_card(repo, FakeMessage(), posted_id))
    text = " ".join(f.value or "" for f in seen["embed"].fields)
    assert "<@7>" in text and "보안" in text
    assert seen["allowed_mentions"].users is False


def test_refresh_card_safely_unarchives_thread_first(repo, posted_id):
    from types import SimpleNamespace

    from contest_radar.discord_ui.views import _refresh_card_safely

    calls = []

    class Thread:
        archived = True

        async def edit(self, **kw):
            calls.append(("thread", kw))
            self.archived = False

    class Message:
        async def edit(self, **kw):
            if thread.archived:
                raise RuntimeError("50083 archived")
            calls.append(("message", kw))

    async def log(msg):
        calls.append(("log", msg))

    thread = Thread()
    interaction = SimpleNamespace(channel=thread, client=SimpleNamespace(repo=repo, log=log))
    asyncio.run(_refresh_card_safely(interaction, Message(), posted_id))
    assert [c[0] for c in calls] == ["thread", "message"]
    assert calls[0][1] == {"archived": False}


def test_refresh_card_reattaches_placeholder(repo, posted_id):
    seen = {}

    class FakeMessage:
        async def edit(self, **kw):
            seen.clear()
            seen.update(kw)

    asyncio.run(refresh_card(repo, FakeMessage(), posted_id))
    assert [f.filename for f in seen["attachments"]] == ["etc.png"]
    assert seen["embed"].thumbnail.url == "attachment://etc.png"

    repo._conn.execute("UPDATE contests SET image_url=? WHERE id=?",
                       ("https://x.test/a.png", posted_id))
    asyncio.run(refresh_card(repo, FakeMessage(), posted_id))
    assert "attachments" not in seen
