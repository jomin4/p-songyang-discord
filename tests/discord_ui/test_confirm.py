"""확정 버튼 흐름과 Task 11 응답 처리를 가짜 interaction으로 확인한다."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import discord
import pytest

from contest_radar.discord_ui import projects, views
from contest_radar.discord_ui.schedule import MODAL_FIELDS
from contest_radar.models import Classification, Tag
from tests.discord_ui.conftest import OPERATOR_ROLE_ID


class FakeResponse:
    def __init__(self, events: list) -> None:
        self.events = events
        self.sent: list[tuple[str | None, dict[str, Any]]] = []
        self.edited: list[dict[str, Any]] = []
        self.modals: list[discord.ui.Modal] = []
        self.deferred = False

    async def send_message(self, content=None, **kw):
        self.events.append("respond")
        self.sent.append((content, kw))

    async def edit_message(self, **kw):
        self.events.append("respond")
        self.edited.append(kw)

    async def send_modal(self, modal):
        self.events.append("respond")
        self.modals.append(modal)

    async def defer(self, **kw):
        self.events.append("respond")
        self.deferred = True


class FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def send(self, content, **kw):
        self.sent.append((content, kw))


class FakeCard:
    def __init__(self, events: list, fail: bool = False) -> None:
        self.events = events
        self.fail = fail
        self.edits: list[dict[str, Any]] = []

    async def edit(self, **kw):
        self.events.append("card")
        if self.fail:
            raise RuntimeError("card gone")
        self.edits.append(kw)


class FakeInteraction:
    def __init__(self, bot, *, role_ids=(), user_id=1, message=None) -> None:
        self.events: list[str] = []
        self.client = bot
        self.user = SimpleNamespace(id=user_id, roles=[SimpleNamespace(id=r) for r in role_ids])
        self.message = message
        self.response = FakeResponse(self.events)
        self.followup = FakeFollowup()


def _operator(bot, **kw) -> FakeInteraction:
    return FakeInteraction(bot, role_ids=[OPERATOR_ROLE_ID], **kw)


def _children(view: discord.ui.View, cls):
    return [c for c in view.children if isinstance(c, cls)]


# --- 확정 ---
async def test_non_operator_confirm_rejected(fake_bot, repo, posted_id):
    it = FakeInteraction(fake_bot, role_ids=[1, 2])
    await views.on_confirm(it, posted_id)
    assert it.response.sent == [("확정은 운영자만 할 수 있어요", {"ephemeral": True})]
    assert repo.get(posted_id).status == "posted" and fake_bot.created_channels == 0


async def test_confirmed_returns_existing_channel(fake_bot, repo, posted_id):
    await projects.confirm_project(fake_bot, posted_id, [1], projects.ProjectDates(
        None, None, None, None, None))
    ch = repo.get_project(posted_id).channel_id
    it = _operator(fake_bot)
    await views.on_confirm(it, posted_id)
    (content, kw), = it.response.sent
    assert f"<#{ch}>" in content and kw["ephemeral"] and "view" not in kw
    assert fake_bot.created_channels == 1


async def test_operator_gets_user_select_with_joiners(fake_bot, repo, posted_id):
    for uid in (11, 12, 13, 14, 15):
        repo.upsert_response(posted_id, uid, "join", None)
    repo.upsert_response(posted_id, 16, "decline", None)
    it = _operator(fake_bot)
    await views.on_confirm(it, posted_id)
    (_, kw), = it.response.sent
    assert kw["ephemeral"]
    (select,) = _children(kw["view"], discord.ui.UserSelect)
    assert select.max_values == 4
    assert [d.id for d in select.default_values] == [11, 12, 13, 14]
    (button,) = _children(kw["view"], discord.ui.Button)
    assert button.label == "다음"


async def _open_modal(fake_bot, posted_id, picked=None) -> discord.ui.Modal:
    it = _operator(fake_bot)
    await views.on_confirm(it, posted_id)
    view = it.response.sent[0][1]["view"]
    (select,) = _children(view, discord.ui.UserSelect)
    if picked is not None:
        select._values = [SimpleNamespace(id=u) for u in picked]
    (button,) = _children(view, discord.ui.Button)
    nxt = _operator(fake_bot)
    await button.callback(nxt)
    (modal,) = nxt.response.modals
    return modal


async def test_next_opens_modal_with_classification_defaults(fake_bot, repo, posted_id):
    repo.set_classification(posted_id, Classification(
        is_it=True, tags=[Tag.SECURITY], summary=["s"], fit_score=80, reason="r",
        submission_date=date(2026, 12, 28)))
    repo.upsert_response(posted_id, 11, "join", None)
    modal = await _open_modal(fake_bot, posted_id)
    labels = _children(modal, discord.ui.Label)
    assert [lb.text for lb in labels] == list(MODAL_FIELDS)
    inputs = [lb.component for lb in labels]
    assert all(isinstance(t, discord.ui.TextInput) for t in inputs)
    assert not any(t.required for t in inputs)
    assert [t.default for t in inputs] == ["2026-12-17", "2026-12-20", "2026-12-21",
                                          "2026-12-28", None]


async def test_next_without_members_asks_to_pick(fake_bot, repo, posted_id):
    it = _operator(fake_bot)
    await views.on_confirm(it, posted_id)
    (button,) = _children(it.response.sent[0][1]["view"], discord.ui.Button)
    nxt = _operator(fake_bot)
    await button.callback(nxt)
    assert nxt.response.modals == []
    assert nxt.response.sent[0][1]["ephemeral"]


def _fill(modal, **by_label: str) -> None:
    for lb in _children(modal, discord.ui.Label):
        lb.component._value = by_label.get(lb.text, "")


async def test_modal_invalid_date_names_field(fake_bot, repo, posted_id):
    repo.upsert_response(posted_id, 11, "join", None)
    modal = await _open_modal(fake_bot, posted_id)
    _fill(modal, **{"대회 시작": "13-45"})
    sub = _operator(fake_bot)
    await modal.on_submit(sub)
    (content, kw), = sub.response.sent
    assert "대회 시작" in content and kw["ephemeral"]
    assert fake_bot.created_channels == 0


async def test_modal_submit_confirms_with_picked_members(fake_bot, repo, posted_id):
    repo.upsert_response(posted_id, 11, "join", None)
    modal = await _open_modal(fake_bot, posted_id, picked=[21, 22])
    _fill(modal, **{"접수 마감": "2030-01-05"})
    sub = _operator(fake_bot)
    await modal.on_submit(sub)
    assert sub.response.deferred
    p = repo.get_project(posted_id)
    assert p.member_ids == [21, 22] and p.dates["deadline"] == "2030-01-05"
    (content, kw), = sub.followup.sent
    assert f"<#{p.channel_id}>" in content and kw["ephemeral"]
    assert repo.get(posted_id).status == "confirmed"


async def test_modal_submit_failure_reports_and_resume_on_confirm(fake_bot, repo, posted_id):
    repo.upsert_response(posted_id, 11, "join", None)
    modal = await _open_modal(fake_bot, posted_id)
    _fill(modal)
    fake_bot.fail_once.add("create_thread")
    sub = _operator(fake_bot)
    await modal.on_submit(sub)
    (content, kw), = sub.followup.sent
    assert "오류" in content and kw["ephemeral"]
    assert repo.get(posted_id).status == "posted"

    again = _operator(fake_bot)  # 다시 누르면 선택 화면 없이 이어서 진행한다
    await views.on_confirm(again, posted_id)
    assert again.response.deferred and again.response.sent == []
    assert repo.get(posted_id).status == "confirmed" and fake_bot.created_channels == 1
    assert f"<#{repo.get_project(posted_id).channel_id}>" in again.followup.sent[0][0]


async def test_confirm_syncs_tags(fake_bot, repo, posted_id):
    repo.upsert_response(posted_id, 11, "join", None)
    dates = projects.ProjectDates(deadline=date(2030, 1, 5), event_start=None, event_end=None, submission=None, location="")
    ch = await projects.confirm_project(fake_bot, posted_id, [11], dates)
    assert fake_bot.synced_tags == [posted_id] and ch


async def test_confirm_survives_tag_sync_failure(fake_bot, repo, posted_id):
    repo.upsert_response(posted_id, 11, "join", None)
    fake_bot.fail_once.add("sync_thread_tags")
    dates = projects.ProjectDates(deadline=date(2030, 1, 5), event_start=None, event_end=None, submission=None, location="")
    ch = await projects.confirm_project(fake_bot, posted_id, [11], dates)
    assert ch == repo.get_project(posted_id).channel_id
    assert repo.get(posted_id).status == "confirmed" and fake_bot.logs


# --- Task 11: 먼저 응답하고, 카드 갱신 실패는 기록만 ---
async def test_join_select_edits_card_message_not_its_own(fake_bot, repo, posted_id):
    card = FakeCard([])
    it = FakeInteraction(fake_bot, message=card, user_id=7)
    await views.on_join(it, posted_id)
    (_, kw), = it.response.sent
    (select,) = _children(kw["view"], discord.ui.Select)
    assert select.card is card

    pick = FakeInteraction(fake_bot, user_id=7, message=SimpleNamespace(name="ephemeral"))
    card.events = pick.events
    select._values = ["보안"]
    await select.callback(pick)
    assert pick.events == ["respond", "card"]
    assert "보안" in pick.response.edited[0]["content"]
    text = " ".join(f.value for f in card.edits[0]["embed"].fields)
    assert "<@7> (보안)" in text


async def test_join_select_card_failure_is_logged(fake_bot, repo, posted_id):
    card = FakeCard([], fail=True)
    it = FakeInteraction(fake_bot, message=card, user_id=7)
    await views.on_join(it, posted_id)
    (select,) = _children(it.response.sent[0][1]["view"], discord.ui.Select)
    select._values = ["AI"]
    pick = FakeInteraction(fake_bot, user_id=7)
    await select.callback(pick)
    assert pick.response.edited and fake_bot.logs
    assert repo.responses(posted_id)[0].role == "AI"


@pytest.mark.parametrize("fail", [False, True])
async def test_decline_responds_before_card_refresh(fake_bot, repo, posted_id, fail):
    it = FakeInteraction(fake_bot, user_id=7)
    it.message = FakeCard(it.events, fail=fail)
    await views.on_decline(it, posted_id)
    assert it.events == ["respond", "card"]
    assert it.response.sent == [("거절로 등록했어요", {"ephemeral": True})]
    assert bool(fake_bot.logs) is fail
