from __future__ import annotations

import discord

from contest_radar.discord_ui.setup_cmd import (
    FORUM_NAME,
    GUIDE_TEXT,
    RENAMES,
    SERVER_LAYOUT,
    CategorySpec,
    ChannelSpec,
    CleanupItem,
    Rename,
    SetupResult,
    cleanup_prompt,
    forum_tags_plan,
    merge_overwrites,
    overwrites_for,
    plan_cleanup,
    plan_order,
    plan_renames,
    plan_reorder,
    plan_setup,
    setup_reply,
)
from contest_radar.models import ALL_FORUM_TAGS, FORUM_TAG_EMOJI, TAG_LABELS

NEW_CATEGORIES = ["① 시작하기", "② 공모전 찾기", "③ 참가·진행", "④ 지난 프로젝트",
                  "💬 라운지", "🔒 운영"]


def _full_existing() -> set[tuple[str, str]]:
    return {(a.kind, a.name) for a in plan_setup(set())}


def test_plan_setup_idempotent():
    full = plan_setup(set())
    assert any(a.name == "공모전-게시판" and a.kind == "forum" for a in full)
    assert plan_setup({a.name for a in full}) == []


def test_full_plan_covers_spec_layout():
    full = plan_setup(set())
    by_kind: dict[str, set[str]] = {}
    for a in full:
        by_kind.setdefault(a.kind, set()).add(a.name)
    assert by_kind["category"] == set(NEW_CATEGORIES)
    assert by_kind["text"] == {"안내", "공지", "알림", "일정", "회의록", "잡담", "봇-로그",
                               "제외된-공고"}
    assert by_kind["forum"] == {"공모전-게시판"}
    assert by_kind["voice"] == {"회의실"}
    assert by_kind["role"] == {"운영자", "해커톤", "보안·CTF", "게임", "웹·앱", "AI·데이터"}
    assert by_kind["forumtag"] == set(ALL_FORUM_TAGS)


def test_channels_have_parent_category_and_categories_come_first():
    full = plan_setup(set())
    order = {(a.kind, a.name): i for i, a in enumerate(full)}
    for a in full:
        if a.kind in ("text", "forum", "voice"):
            assert a.parent is not None
            assert order[("category", a.parent)] < order[(a.kind, a.name)]
        if a.kind == "forumtag":
            assert a.parent == "공모전-게시판"
            assert order[("forum", "공모전-게시판")] < order[(a.kind, a.name)]
    alert = next(a for a in full if a.name == "알림")
    assert alert.parent == "② 공모전 찾기" and alert.kind == "text"


def test_plan_setup_roles_first():
    full = plan_setup(set())
    kinds = [a.kind for a in full]
    last_role = max(i for i, k in enumerate(kinds) if k == "role")
    first_cat = min(i for i, k in enumerate(kinds) if k == "category")
    assert last_role < first_cat


def test_plan_only_missing_items():
    plan = plan_setup({"공지", "봇-로그"}, existing_categories={"🔒 운영"},
                      existing_roles={"운영자"}, existing_tags={"국내"})
    names = {(a.kind, a.name) for a in plan}
    assert ("category", "🔒 운영") not in names and ("text", "공지") not in names
    assert ("role", "운영자") not in names and ("forumtag", "국내") not in names
    assert ("text", "알림") in names and ("forumtag", "해외") in names


def test_namespaces_are_separate():
    # 카테고리 "일정"이 있어도 채널 "일정"은 따로 만든다. 역할 "해커톤"과 포럼 태그 "해커톤"도 별개.
    plan = plan_setup(set(), existing_categories={"일정"}, existing_roles={"해커톤"},
                      existing_tags=set())
    names = {(a.kind, a.name) for a in plan}
    assert ("text", "일정") in names
    assert ("role", "해커톤") not in names and ("forumtag", "해커톤") in names


def test_layout_kv_keys():
    assert SERVER_LAYOUT.forum_tags == ALL_FORUM_TAGS
    keys = {(a.kind, a.name): a.kv_key for a in plan_setup(set())}
    assert keys[("forumtag", "보안·CTF")] == "forumtag:보안·CTF"
    assert keys[("role", "보안·CTF")] == "role:보안·CTF"
    assert keys[("forum", "공모전-게시판")] == "ch:공모전-게시판"
    assert keys[("category", "🔒 운영")] == "cat:🔒 운영"


def test_layout_names():
    assert FORUM_NAME == "공모전-게시판" and SERVER_LAYOUT.forum == FORUM_NAME
    cats = SERVER_LAYOUT.categories
    assert [c.name for c in cats] == NEW_CATEGORIES
    assert [c.private for c in cats] == [False] * 5 + [True]
    layout = {c.name: list(c.channels) for c in cats}
    assert layout["① 시작하기"] == [ChannelSpec("안내", readonly=True),
                                  ChannelSpec("공지", readonly=True)]
    assert layout["② 공모전 찾기"] == [ChannelSpec("공모전-게시판", "forum"), ChannelSpec("알림")]
    assert layout["③ 참가·진행"] == [ChannelSpec("일정"), ChannelSpec("회의록"),
                                  ChannelSpec("회의실", "voice")]
    assert layout["④ 지난 프로젝트"] == []
    assert layout["💬 라운지"] == [ChannelSpec("잡담")]
    assert layout["🔒 운영"] == [ChannelSpec("봇-로그"), ChannelSpec("제외된-공고")]
    assert SERVER_LAYOUT.roles[0] == "운영자"


# --- 이름 변경 ---

OLD_NAMES = {("forum", "신규-공모전"), ("text", "새-공고-알림"), ("text", "일반"),
             ("category", "운영"), ("category", "공모전 레이더"),
             ("category", "진행 중 프로젝트"), ("category", "지난 프로젝트"),
             ("role", "보안"), ("role", "웹앱"), ("role", "AI")}


def test_renames_table():
    assert RENAMES == (
        Rename("forum", "신규-공모전", "공모전-게시판"),
        Rename("text", "새-공고-알림", "알림"),
        Rename("text", "일반", "잡담"),
        Rename("category", "운영", "🔒 운영"),
        Rename("category", "공모전 레이더", "② 공모전 찾기"),
        Rename("category", "진행 중 프로젝트", "③ 참가·진행"),
        Rename("category", "지난 프로젝트", "④ 지난 프로젝트"),
        Rename("role", "보안", "보안·CTF"),
        Rename("role", "웹앱", "웹·앱"),
        Rename("role", "AI", "AI·데이터"),
    )
    assert RENAMES[0].old_key == "ch:신규-공모전" and RENAMES[0].new_key == "ch:공모전-게시판"
    assert RENAMES[3].old_key == "cat:운영" and RENAMES[7].new_key == "role:보안·CTF"


def test_plan_renames_basic():
    assert plan_renames(OLD_NAMES) == list(RENAMES)


def test_plan_renames_idempotent():
    new = _full_existing()
    assert plan_renames(new) == []
    assert plan_setup({n for _, n in new}, existing_categories={n for k, n in new
                                                                if k == "category"},
                      existing_roles={n for k, n in new if k == "role"},
                      existing_tags=set(ALL_FORUM_TAGS)) == []


def test_rename_skipped_when_target_exists():
    plan = plan_renames({("text", "새-공고-알림"), ("text", "알림")})
    assert plan == []


def test_voice_general_not_renamed():
    assert plan_renames({("voice", "일반")}) == []
    assert plan_renames({("text", "일반")}) == [Rename("text", "일반", "잡담")]


# --- 권한 ---

class _Obj:
    def __init__(self, oid: int) -> None:
        self.id = oid

    def __hash__(self) -> int:
        return self.id

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Obj) and other.id == self.id


class _Guild:
    def __init__(self) -> None:
        self.default_role = _Obj(1)


def test_overwrites_readonly_and_private():
    g, op, bot = _Guild(), _Obj(2), _Obj(3)
    ro = overwrites_for(ChannelSpec("안내", readonly=True), g, op, bot)
    assert set(ro) == {g.default_role, bot}
    assert ro[g.default_role].send_messages is False
    assert ro[g.default_role].create_public_threads is False
    assert ro[bot].send_messages is True

    pv = overwrites_for(CategorySpec("🔒 운영", private=True), g, op, bot)
    assert set(pv) == {g.default_role, op, bot}
    assert pv[g.default_role].view_channel is False
    for who in (op, bot):
        assert pv[who].view_channel is True and pv[who].send_messages is True

    assert overwrites_for(ChannelSpec("잡담"), g, op, bot) == {}
    assert overwrites_for(CategorySpec("💬 라운지"), g, op, bot) == {}
    # 운영자 역할을 못 찾으면 봇과 @everyone만
    assert set(overwrites_for(CategorySpec("🔒 운영", private=True), g, None, bot)) == {
        g.default_role, bot}


def test_merge_overwrites_only_when_changed():
    every, bot, other = _Obj(1), _Obj(3), _Obj(9)
    keep = discord.PermissionOverwrite(attach_files=False)
    current = {every: discord.PermissionOverwrite(add_reactions=False), other: keep}
    desired = {every: discord.PermissionOverwrite(send_messages=False),
               bot: discord.PermissionOverwrite(send_messages=True)}
    merged = merge_overwrites(current, desired)
    assert merged is not None
    assert merged[every].send_messages is False and merged[every].add_reactions is False
    assert merged[bot].send_messages is True and merged[other] == keep
    assert merge_overwrites(merged, desired) is None
    assert merge_overwrites(current, {}) is None


# --- 순서 ---

def test_plan_order_wanted_first_then_rest():
    cur = ["채팅 채널", "운영", "공모전 레이더", "③"]
    assert plan_order(cur, ["①", "공모전 레이더", "③", "운영"]) == [
        "공모전 레이더", "③", "운영", "채팅 채널"]
    assert plan_order(["a", "b", "x"], ["a", "b"]) is None


def test_plan_order_groups_allow_others_elsewhere():
    # 다른 카테고리의 채널은 앞에 있어도 된다. 같은 카테고리 안에서는 레이아웃 채널이 먼저.
    group = {"x": "기본", "a": "①", "b": "①", "p": "①"}
    assert plan_order(["x", "a", "b", "p"], ["a", "b"], group) is None
    assert plan_order(["x", "p", "a", "b"], ["a", "b"], group) == ["a", "b", "x", "p"]
    assert plan_order(["b", "a"], ["a", "b"], {"a": "①", "b": "①"}) == ["a", "b"]


# --- 포럼 태그 ---

def test_forum_tags_plan_keeps_existing_and_adds_missing():
    existing = [("해커톤", None), ("국내", "🇰🇷"), ("직접만든태그", "⭐")]
    out = forum_tags_plan(existing, ALL_FORUM_TAGS, FORUM_TAG_EMOJI)
    assert out is not None
    names = [n for n, _ in out]
    assert names[:3] == ["해커톤", "국내", "직접만든태그"]
    assert set(names) == set(ALL_FORUM_TAGS) | {"직접만든태그"} and len(names) == 13
    assert dict(out)["해커톤"] == "🏆" and dict(out)["직접만든태그"] == "⭐"
    assert forum_tags_plan(out, ALL_FORUM_TAGS, FORUM_TAG_EMOJI) is None


def test_forum_tags_plan_ignores_variation_selector():
    full = [(n, FORUM_TAG_EMOJI[n].replace("️", "")) for n in ALL_FORUM_TAGS]
    assert forum_tags_plan(full, ALL_FORUM_TAGS, FORUM_TAG_EMOJI) is None


# --- 안내글 ---

def test_guide_text_korean_and_short():
    assert len(GUIDE_TEXT) <= 2000
    for s in ("/알림설정", "/공모전 게시", "①", "②", "③", "④", "공모전-게시판", "알림"):
        assert s in GUIDE_TEXT
    assert "해커톤, 보안·CTF, 게임, 웹·앱, AI·데이터" in GUIDE_TEXT


def test_tag_labels_still_first_in_forum_tags():
    assert SERVER_LAYOUT.forum_tags[:5] == tuple(TAG_LABELS.values())


def test_setup_reply_counts_and_noop():
    assert setup_reply(SetupResult()) == "이미 모두 설치되어 있어요."
    r = SetupResult(renamed=["보안→보안·CTF", "운영→🔒 운영"], created=["안내"],
                    moved=["공지"], failed=["AI→AI·데이터 이름 변경"])
    text = setup_reply(r)
    assert "이름 변경 2개" in text and "새로 만듦 1개" in text and "이동·순서 1개" in text
    assert "AI→AI·데이터 이름 변경" in text and len(text) <= 2000
    assert setup_reply(SetupResult(failed=["안내글 고정"])) != "이미 모두 설치되어 있어요."


# --- 정리 후보 ---

def test_plan_cleanup_candidates():
    channels = [
        (1, "text", "마감-임박", 10), (2, "text", "주간-다이제스트", 10),
        (3, "voice", "일반", 11), (4, "text", "일반", 11),
        (5, "text", "알림", 12), (6, "text", "잡담", 13), (7, "voice", "회의실", 14),
        (8, "forum", "공모전-게시판", 12), (9, "voice", "마감-임박", 11),
    ]
    categories = [
        (20, "일정", 0), (21, "채팅", 0), (22, "옛 카테고리", 3),   # 채널이 남은 옛 카테고리 제외
        (23, "💬 라운지", 0), (24, "🔒 운영", 0),                   # 새 레이아웃 이름 제외
    ]
    threads = [
        (30, "첫 수집 공고 목록 (12-06)"), (31, "첫 수집 공고 목록 (12-07)"),
        (32, "일반 스레드"),
    ]
    got = plan_cleanup(channels, categories, threads, backlog_thread_id=31)
    assert {(i.kind, i.id) for i in got} == {
        ("channel", 1), ("channel", 2), ("channel", 3),
        ("category", 20), ("category", 21), ("thread", 30)}
    assert all(isinstance(i, CleanupItem) and i.label for i in got)
    assert plan_cleanup([], [], [(31, "첫 수집 공고 목록")], 31) == []
    assert [i.id for i in plan_cleanup([], [], [(31, "첫 수집 공고 목록")], None)] == [31]


def test_plan_cleanup_category_holding_only_candidates_goes_same_pass():
    channels = [(3, "voice", "일반", 11), (4, "text", "마감-임박", 12), (5, "text", "채팅", 12),
                (6, "voice", "회의실", 14)]
    categories = [(11, "음성 채널", 1),   # 자식이 지워질 `일반`뿐
                  (12, "채팅 채널", 2),   # 후보 아닌 자식 `채팅`이 남음
                  (14, "③ 참가·진행", 1)]  # 레이아웃 이름
    got = plan_cleanup(channels, categories, [], None)
    assert {(i.kind, i.id) for i in got} == {("channel", 3), ("channel", 4), ("category", 11)}


def test_plan_cleanup_thread_label_has_mention_to_tell_twins_apart():
    got = plan_cleanup([], [], [(30, "첫 수집 공고 목록 (12-06)"), (31, "첫 수집 공고 목록 (12-06)")],
                       None)
    assert [i.label for i in got] == [f"스레드 첫 수집 공고 목록 (12-06) <#{n}>" for n in (30, 31)]


# --- 위치 변경 최소화 ---

def test_plan_reorder_sends_only_changed_entries():
    members = [(1, 0, 10), (2, 1, 10), (3, 2, 10), (4, 3, 11)]  # (id, position, category)
    # 이미 목표 상태 -> 아무것도 보내지 않는다
    assert plan_reorder(members, [1, 2, 3, 4], {1: 10, 2: 10, 3: 10, 4: 11}) == []
    # 3과 4만 자리를 바꾼다 -> 1·2는 빠진다
    assert plan_reorder(members, [1, 2, 4, 3], {}) == [
        {"id": 4, "position": 2}, {"id": 3, "position": 3}]
    # 순서는 맞고 카테고리만 옮길 항목
    out = plan_reorder(members, [1, 2, 3, 4], {2: 11})
    assert out == [{"id": 2, "position": 1, "parent_id": 11, "lock_permissions": False}]


def test_plan_reorder_result_is_target_order_even_with_gappy_positions():
    members = [(1, 0, 10), (2, 5, 10), (3, 6, 10)]
    target = [3, 1, 2]
    pos = {cid: p for cid, p, _ in members}
    for e in plan_reorder(members, target, {}):
        pos[e["id"]] = e["position"]
    assert sorted(pos, key=lambda c: pos[c]) == target


# --- /정리 확인 메시지 ---

def test_cleanup_prompt_short_list_shows_all():
    items = [CleanupItem("channel", i, f"채널 #{i}") for i in range(3)]
    shown, text = cleanup_prompt(items)
    assert shown == items and "아래 3개" in text and "외 " not in text


def test_cleanup_prompt_caps_shown_items_and_says_how_many_remain():
    items = [CleanupItem("channel", i, "채널 #" + "가" * 40) for i in range(100)]
    shown, text = cleanup_prompt(items)
    assert len(text) <= 2000 and 0 < len(shown) < 100
    assert shown == items[:len(shown)]
    assert f"아래 {len(shown)}개" in text and f"외 {100 - len(shown)}개는 다음 /정리에서" in text
    assert text.count("\n- ") == len(shown)


# --- 정리 버튼 ---

class _DelObj:
    def __init__(self, fail=False):
        self.fail, self.deleted = fail, False

    async def delete(self, **kw):
        if self.fail:
            raise RuntimeError("no")
        self.deleted = True


class _CleanResp:
    def __init__(self):
        self.sent, self.edited = [], []

    async def send_message(self, content=None, **kw):
        self.sent.append(content)

    async def edit_message(self, **kw):
        self.edited.append(kw)


class _CleanFollow:
    def __init__(self):
        self.sent = []

    async def send(self, content, **kw):
        self.sent.append(content)


async def test_cleanup_button_rechecks_operator_and_deletes_only_candidates(repo):
    from types import SimpleNamespace

    from contest_radar.discord_ui.setup_cmd import _CleanupView
    repo.kv_set("role:운영자", "9")
    items = [CleanupItem("channel", 1, "채널 #마감-임박"), CleanupItem("thread", 2, "스레드 옛"),
             CleanupItem("category", 3, "빈 카테고리 x")]
    objs = {("channel", 1): _DelObj(), ("thread", 2): _DelObj(fail=True), ("category", 3): _DelObj(),
            ("channel", 99): _DelObj()}  # 후보 밖
    view = _CleanupView(repo, items, objs)
    button = view.children[0]
    assert button.style is discord.ButtonStyle.danger

    def inter(roles):
        return SimpleNamespace(user=SimpleNamespace(roles=[SimpleNamespace(id=r) for r in roles]),
                               response=_CleanResp(), followup=_CleanFollow())

    bad = inter([])
    await button.callback(bad)
    assert "운영자" in bad.response.sent[0] and not any(o.deleted for o in objs.values())

    ok = inter([9])
    await button.callback(ok)
    assert objs[("channel", 1)].deleted and objs[("category", 3)].deleted
    assert not objs[("channel", 99)].deleted
    assert "2개를 지웠어요" in ok.followup.sent[0] and "스레드 옛" in ok.followup.sent[0]


def _cleanup_inter(roles):
    from types import SimpleNamespace
    return SimpleNamespace(
        user=SimpleNamespace(roles=[SimpleNamespace(id=r) for r in roles]),
        guild=SimpleNamespace(), response=_CleanDefer(), followup=_CleanFollowKw())


class _CleanDefer(_CleanResp):
    async def defer(self, **kw):
        pass


class _CleanFollowKw:
    def __init__(self):
        self.sent = []

    async def send(self, content, **kw):
        self.sent.append((content, kw))


async def test_cleanup_command_gather_failure_sends_ephemeral_error(repo, monkeypatch):
    from contest_radar.discord_ui import setup_cmd
    repo.kv_set("role:운영자", "9")

    async def boom(*a, **k):
        raise RuntimeError("api down")

    monkeypatch.setattr(setup_cmd, "gather_cleanup", boom)
    cmd = setup_cmd.make_cleanup_command(repo)
    it = _cleanup_inter([9])
    await cmd.callback(it)
    (text, kw), = it.followup.sent
    assert text == setup_cmd.CLEANUP_GATHER_FAILED and kw["ephemeral"] is True


async def test_cleanup_command_button_deletes_only_shown_items(repo, monkeypatch):
    from contest_radar.discord_ui import setup_cmd
    repo.kv_set("role:운영자", "9")
    items = [CleanupItem("channel", i, "채널 #" + "가" * 40) for i in range(100)]
    objs = {("channel", i): _DelObj() for i in range(100)}

    async def fake(*a, **k):
        return items, objs

    monkeypatch.setattr(setup_cmd, "gather_cleanup", fake)
    cmd = setup_cmd.make_cleanup_command(repo)
    it = _cleanup_inter([9])
    await cmd.callback(it)
    (text, kw), = it.followup.sent
    view = kw["view"]
    assert len(text) <= 2000 and "다음 /정리에서" in text
    assert view.items == items[:len(view.items)] and 0 < len(view.items) < 100
    ok = _cleanup_inter([9])
    await view.children[0].callback(ok)
    assert sum(o.deleted for o in objs.values()) == len(view.items)


# --- 안내글 고정 ---

class _GuideMsg:
    def __init__(self, pinned, content):
        self.id, self.pinned, self.content = 7, pinned, content
        self.pins, self.edits = 0, 0

    async def edit(self, content):
        self.edits += 1
        self.content = content

    async def pin(self, **kw):
        self.pins += 1


def _guide_channel(msg):
    class FakeText(discord.TextChannel):
        def __init__(self):  # noqa: PLW0231
            self.sent = []

        async def fetch_message(self, mid):
            return msg

        async def send(self, content, **kw):
            m = _GuideMsg(False, content)
            self.sent.append(m)
            return m

    return FakeText()


async def test_guide_pinned_on_retry_when_found_message_is_unpinned(repo, monkeypatch):
    from contest_radar.discord_ui import setup_cmd
    msg = _GuideMsg(False, GUIDE_TEXT)  # 지난번 고정 실패로 남은 글
    repo.kv_set(setup_cmd.GUIDE_MSG_KEY, "7")
    ch = _guide_channel(msg)
    monkeypatch.setattr(setup_cmd, "_find", lambda *a, **k: ch)
    result = SetupResult()
    await setup_cmd._post_guide(None, repo, {}, result)
    assert msg.pins == 1 and msg.edits == 0 and not result.failed


async def test_guide_already_pinned_is_untouched(repo, monkeypatch):
    from contest_radar.discord_ui import setup_cmd
    msg = _GuideMsg(True, GUIDE_TEXT)
    repo.kv_set(setup_cmd.GUIDE_MSG_KEY, "7")
    ch = _guide_channel(msg)
    monkeypatch.setattr(setup_cmd, "_find", lambda *a, **k: ch)
    result = SetupResult()
    await setup_cmd._post_guide(None, repo, {}, result)
    assert msg.pins == 0 and not result.changed


async def test_guide_new_post_is_pinned(repo, monkeypatch):
    from contest_radar.discord_ui import setup_cmd
    ch = _guide_channel(None)
    monkeypatch.setattr(setup_cmd, "_find", lambda *a, **k: ch)
    await setup_cmd._post_guide(None, repo, {}, SetupResult())
    assert ch.sent[0].pins == 1 and repo.kv_get(setup_cmd.GUIDE_MSG_KEY) == "7"


def test_split_reorder_one_parent_change_per_request():
    from contest_radar.discord_ui.setup_cmd import split_reorder
    payload = [
        {"id": 1, "position": 0},
        {"id": 2, "position": 1, "parent_id": 10, "lock_permissions": False},
        {"id": 3, "position": 2, "parent_id": 11, "lock_permissions": False},
        {"id": 4, "position": 3},
    ]
    parts = split_reorder(payload)
    assert parts == [[payload[1]], [payload[2]], [payload[0], payload[3]]]
    assert all(sum("parent_id" in d for d in p) <= 1 for p in parts)
    assert split_reorder([]) == []
