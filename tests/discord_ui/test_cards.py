from dataclasses import replace
from datetime import date

from contest_radar.db import Response
from contest_radar.discord_ui.cards import (
    build_backlog_message,
    build_change_note,
    build_contest_embed,
    build_mention_batches,
    forum_tag_names,
    thread_title,
)
from contest_radar.models import Tag
from tests.conftest import with_cls


def test_embed_basics(contest):
    e = build_contest_embed(contest, [], date(2026, 12, 5))
    assert e.author.name == "Dev-Event · 국내"
    assert e.title == contest.title and e.url == contest.source_url
    assert [f.name for f in e.fields[:6]] == ["접수 마감", "대회일", "총 상금", "팀 구성", "참가 대상", "방식"]
    assert e.footer.text == "AI 적합도 80 · 적합"
    assert "D-12" in e.description and "보안·CTF" in e.description
    assert e.fields[-1].value == "아직 없음"


def test_embed_limits(contest):
    c = with_cls(contest, summary=["가" * 3000], eligibility="나" * 3000, reason="다" * 3000, prize="라" * 3000)
    c = replace(c, title="마" * 500)
    e = build_contest_embed(c, [Response(i, "join", "보안") for i in range(300)], date(2026, 12, 5), 5)
    assert len(e) <= 6000 and len(e.title) <= 256 and all(len(f.value) <= 1024 for f in e.fields)
    assert len(e.description) <= 4096


def test_embed_shows_responses(contest):
    e = build_contest_embed(contest, [Response(1, "join", "보안"), Response(2, "decline", None)], date(2026, 12, 5))
    joined = next(f for f in e.fields if f.name.startswith("참여 희망"))
    assert "<@1> (보안)" in joined.value and "<@2>" not in joined.value


def test_embed_confirmed_field(contest):
    e = build_contest_embed(contest, [], date(2026, 12, 5), 123)
    assert "<#123>" in e.fields[-1].value and e.fields[-1].name.startswith("확정")


def test_embed_color_and_format(contest):
    c = with_cls(contest, format="hybrid")
    e = build_contest_embed(c, [], date(2026, 12, 5))
    assert e.color.value == 0xE74C3C
    assert next(f for f in e.fields if f.name == "방식").value == "온·오프라인"


def test_forum_tags_max_five(contest):
    assert len(forum_tag_names(with_cls(contest, tags=list(Tag)))) == 5


def test_thread_title(contest):
    assert thread_title(contest).startswith("[D-")
    assert len(thread_title(replace(contest, title="가" * 300))) <= 100


def test_mentions_respect_min_fit(contest):
    hi, lo = with_cls(contest, tags=[Tag.SECURITY], fit_score=80), with_cls(contest, tags=[Tag.SECURITY], fit_score=50)
    out = build_mention_batches([hi, lo], {Tag.SECURITY: 99}, 70)
    assert out == [f"<@&99> 새 공고 1건: {hi.title}"]


def test_mentions_split_long(contest):
    c = replace(contest, title="가" * 150)
    out = build_mention_batches([c] * 30, {Tag.SECURITY: 99}, 70)
    assert len(out) > 1 and all(len(m) <= 2000 for m in out)


def test_backlog_filters_and_sorts(contest):
    a = with_cls(replace(contest, id=1, deadline=date(2026, 12, 30)), fit_score=60)
    b = with_cls(replace(contest, id=2, deadline=date(2026, 12, 31)), fit_score=90)
    c = with_cls(replace(contest, id=3, deadline=date(2026, 12, 8)), fit_score=99)
    msgs = build_backlog_message([a, b, c], date(2026, 12, 5), 7)
    text = "\n".join(msgs)
    assert text.index("`#2`") < text.index("`#1`") and "`#3`" not in text
    assert "/공모전 게시" in msgs[0]


def test_backlog_chunks(contest):
    cs = [with_cls(replace(contest, id=i, deadline=date(2026, 12, 30)), fit_score=50) for i in range(100)]
    msgs = build_backlog_message(cs, date(2026, 12, 5), 7)
    assert len(msgs) > 1 and all(len(m) <= 2000 for m in msgs)


def test_change_note():
    assert build_change_note({"deadline": (date(2026, 12, 17), date(2026, 12, 24))}) == "마감 연장 12.17 → 12.24"
    assert build_change_note({"deadline": (date(2026, 12, 24), date(2026, 12, 17))}) == "마감 변경 12.24 → 12.17"
    assert build_change_note({"prize_text": ("a", "b")}) == "상금 변경 a → b"


def test_deadline_fallback_consistent_in_title_and_backlog(contest):
    # 공고에 마감이 없으면 카드처럼 분류 결과의 마감을 쓴다.
    c = with_cls(replace(contest, deadline=None), deadline=date(2099, 1, 1))
    assert thread_title(c).startswith("[D-")
    msgs = build_backlog_message([c], date(2026, 12, 5), 7)
    assert f"`#{c.id}`" in msgs[0] and "마감 D-" in msgs[0]


def test_source_names_cover_all_collectors(contest):
    from contest_radar.discord_ui.cards import SOURCE_NAMES

    assert SOURCE_NAMES == {
        "dev_event": "Dev-Event", "devpost": "Devpost", "ctftime": "CTFtime",
        "linkareer": "링커리어", "wevity": "위비티", "thinkgood": "씽굿",
        "contestkorea": "콘테스트코리아", "itchio": "itch.io", "mlh": "MLH",
    }
    e = build_contest_embed(replace(contest, source="wevity"), [], date(2026, 12, 5))
    assert e.author.name == "위비티 · 국내"
