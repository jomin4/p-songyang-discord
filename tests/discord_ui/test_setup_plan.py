from __future__ import annotations

from contest_radar.discord_ui.setup_cmd import SERVER_LAYOUT, plan_setup
from contest_radar.models import TAG_LABELS


def test_plan_setup_idempotent():
    full = plan_setup(set())
    assert any(a.name == "신규-공모전" and a.kind == "forum" for a in full)
    assert plan_setup({a.name for a in full}) == []


def test_full_plan_covers_spec_layout():
    full = plan_setup(set())
    by_kind: dict[str, set[str]] = {}
    for a in full:
        by_kind.setdefault(a.kind, set()).add(a.name)
    assert by_kind["category"] == {"운영", "공모전 레이더", "일정", "회의",
                                   "진행 중 프로젝트", "지난 프로젝트"}
    assert by_kind["text"] == {"공지", "봇-로그", "새-공고-알림", "마감-임박", "주간-다이제스트",
                               "제외된-공고", "일정", "회의록"}
    assert by_kind["forum"] == {"신규-공모전"}
    assert by_kind["voice"] == {"회의실"}
    assert by_kind["role"] == {"운영자", "해커톤", "보안·CTF", "게임", "웹·앱", "AI·데이터"}
    assert by_kind["forumtag"] == set(TAG_LABELS.values()) | {"국내", "해외"}


def test_channels_have_parent_category_and_categories_come_first():
    full = plan_setup(set())
    order = {(a.kind, a.name): i for i, a in enumerate(full)}
    for a in full:
        if a.kind in ("text", "forum", "voice"):
            assert a.parent is not None
            assert order[("category", a.parent)] < order[(a.kind, a.name)]
        if a.kind == "forumtag":
            assert a.parent == "신규-공모전"
            assert order[("forum", "신규-공모전")] < order[(a.kind, a.name)]
    alert = next(a for a in full if a.name == "새-공고-알림")
    assert alert.parent == "공모전 레이더" and alert.kind == "text"


def test_plan_only_missing_items():
    plan = plan_setup({"공지", "봇-로그"}, existing_categories={"운영"},
                      existing_roles={"운영자"}, existing_tags={"국내"})
    names = {(a.kind, a.name) for a in plan}
    assert ("category", "운영") not in names and ("text", "공지") not in names
    assert ("role", "운영자") not in names and ("forumtag", "국내") not in names
    assert ("text", "마감-임박") in names and ("forumtag", "해외") in names


def test_namespaces_are_separate():
    # 카테고리 "일정"이 있어도 채널 "일정"은 따로 만든다. 역할 "해커톤"과 포럼 태그 "해커톤"도 별개.
    plan = plan_setup(set(), existing_categories={"일정"}, existing_roles={"해커톤"},
                      existing_tags=set())
    names = {(a.kind, a.name) for a in plan}
    assert ("category", "일정") not in names and ("text", "일정") in names
    assert ("role", "해커톤") not in names and ("forumtag", "해커톤") in names


def test_layout_kv_keys():
    assert SERVER_LAYOUT.forum_tags[:5] == tuple(TAG_LABELS.values())
    keys = {(a.kind, a.name): a.kv_key for a in plan_setup(set())}
    assert keys[("forumtag", "보안·CTF")] == "forumtag:보안·CTF"
    assert keys[("role", "보안·CTF")] == "role:보안·CTF"
    assert keys[("forum", "신규-공모전")] == "ch:신규-공모전"
    assert keys[("category", "운영")] == "cat:운영"
