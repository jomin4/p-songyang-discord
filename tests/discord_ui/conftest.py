"""디스코드 UI 테스트용 가짜 객체. 실제 디스코드 호출은 없다."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from contest_radar.db import Repo
from contest_radar.discord_ui.schedule import EventSpec

OPERATOR_ROLE_ID = 9
SCHEDULE_CHANNEL_ID = 600


class FakeBot:
    """`projects.ProjectHost`를 흉내 낸다. 호출을 기록하고, `fail_once`로 한 번 실패시킬 수 있다."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        self.settings = SimpleNamespace(guild_id=1)
        self.sent: dict[str, list[str]] = {}
        self.sent_pings: dict[str, list[bool]] = {}
        self.channels: list[dict[str, Any]] = []
        self.messages: dict[int, dict[str, Any]] = {}
        self.edits: list[tuple[int, int, str]] = []
        self.pins: list[tuple[int, int]] = []
        self.threads: list[tuple[int, str]] = []
        self.events: list[tuple[EventSpec, str]] = []
        self.cards: list[dict[str, Any]] = []
        self.logs: list[str] = []
        self.access: list[tuple[int, int, bool]] = []
        self.event_edits: list[tuple[int, str]] = []
        self.moves: list[tuple[int, int]] = []
        self.thread_messages: dict[int, list[SimpleNamespace]] = {}
        self.renamed_threads: list[tuple[int, str]] = []
        self.edited_events: list[EventSpec] = []
        self.edited_event_ids: list[int] = []
        self.synced_tags: list[int] = []
        self.fail_once: set[str] = set()
        self._next_id = 10_000

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _maybe_fail(self, op: str) -> None:
        if op in self.fail_once:
            self.fail_once.discard(op)
            raise RuntimeError(f"{op} failed")

    @property
    def created_channels(self) -> int:
        return len(self.channels)

    def sent_to(self, channel_id: int) -> list[dict[str, Any]]:
        return [m for m in self.messages.values() if m["channel_id"] == channel_id]

    async def send_to_channel(self, name: str, content: str, *, ping_users: bool = False) -> None:
        self._maybe_fail("send_to_channel")
        self.sent.setdefault(name, []).append(content)
        self.sent_pings.setdefault(name, []).append(ping_users)

    async def log(self, msg: str, **kw: Any) -> None:
        self.logs.append(msg)

    async def create_project_channel(self, contest_id: int, name: str,
                                     plan: dict[str, Any]) -> int:
        self._maybe_fail("create_project_channel")
        marker = f"contest-radar:{contest_id}"
        for ch in self.channels:  # 실제 어댑터처럼 표식이 있는 채널은 재사용한다
            if ch.get("topic") == marker:
                return ch["id"]
        cid = self._id()
        self.channels.append({"id": cid, "name": name, "plan": plan, "topic": marker})
        return cid

    async def send_message(self, channel_id: int, content: str, *,
                           ping_users: bool = False) -> int:
        self._maybe_fail("send_message")
        mid = self._id()
        self.messages[mid] = {"channel_id": channel_id, "content": content,
                              "ping_users": ping_users}
        return mid

    async def edit_message(self, channel_id: int, message_id: int, content: str) -> bool:
        if message_id not in self.messages:
            return False
        self.messages[message_id]["content"] = content
        self.edits.append((channel_id, message_id, content))
        return True

    async def pin_message(self, channel_id: int, message_id: int) -> None:
        self._maybe_fail("pin_message")
        self.pins.append((channel_id, message_id))

    async def create_thread(self, channel_id: int, name: str) -> int:
        self._maybe_fail("create_thread")
        self.threads.append((channel_id, name))
        return self._id()

    async def create_event(self, spec: EventSpec, description: str) -> int:
        self._maybe_fail("create_event")
        self.events.append((spec, description))
        return self._id()

    async def edit_card(self, thread_id: int, message_id: int, *, embed: Any,
                        view: Any, attachments: Any = None) -> None:
        self._maybe_fail("edit_card")
        self.cards.append({"thread_id": thread_id, "message_id": message_id,
                           "embed": embed, "view": view, "attachments": attachments})

    async def sync_thread_tags(self, contest_id: int) -> None:
        self._maybe_fail("sync_thread_tags")
        self.synced_tags.append(contest_id)

    async def post_thread_note(self, contest_id: int, text: str) -> None:
        self._maybe_fail("post_thread_note")
        self.thread_messages.setdefault(contest_id, []).append(
            SimpleNamespace(content=text, allowed_mentions_none=True))

    async def rename_thread(self, thread_id: int, name: str) -> None:
        self._maybe_fail("rename_thread")
        self.renamed_threads.append((thread_id, name))

    async def edit_event(self, event_id: int, spec: EventSpec) -> None:
        self._maybe_fail("edit_event")
        self.edited_event_ids.append(event_id)
        self.edited_events.append(spec)

    async def set_member_access(self, channel_id: int, user_id: int, allow: bool) -> None:
        self._maybe_fail("set_member_access")
        self.access.append((channel_id, user_id, allow))

    async def edit_event_description(self, event_id: int, description: str) -> None:
        self._maybe_fail("edit_event_description")
        self.event_edits.append((event_id, description))

    async def move_channel(self, channel_id: int, category_id: int) -> None:
        self._maybe_fail("move_channel")
        self.moves.append((channel_id, category_id))


@pytest.fixture
def fake_bot(repo: Repo) -> FakeBot:
    repo.kv_set("role:운영자", str(OPERATOR_ROLE_ID))
    repo.kv_set("ch:일정", str(SCHEDULE_CHANNEL_ID))
    return FakeBot(repo)
