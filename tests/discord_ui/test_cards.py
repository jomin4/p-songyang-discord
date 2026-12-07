from dataclasses import replace
from datetime import date

from contest_radar.db import Response
from contest_radar.discord_ui.cards import (
    build_backlog_posts,
    build_change_note,
    build_contest_embed,
    build_mention_batches,
    build_poster_card,
    forum_tag_names,
    thread_title,
)
from contest_radar.models import TAG_COLOR, Tag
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


TODAY = date(2026, 12, 15)  # contest 마감 12-17 -> D-2


def test_forum_tags_max_five(contest):
    assert len(forum_tag_names(with_cls(contest, tags=list(Tag)), TODAY)) == 5


def test_forum_tags_order(contest):
    c = replace(with_cls(contest, tags=[Tag.HACKATHON], format="online"), status="posted")
    assert forum_tag_names(c, TODAY) == ["마감임박", "해커톤", "온라인", "국내"]


def test_forum_tags_no_classification_is_etc(contest):
    c = replace(contest, classification=None)
    assert forum_tag_names(c, TODAY) == ["기타", "국내"]


def test_forum_tags_hybrid_has_no_format(contest):
    assert forum_tag_names(with_cls(contest, format="hybrid"), TODAY) == ["보안·CTF", "국내"]


def test_forum_tags_cap_drops_region(contest):
    c = replace(with_cls(contest, tags=[Tag.HACKATHON, Tag.GAME, Tag.AI], format="offline"),
                status="confirmed", region="overseas")
    names = forum_tag_names(c, TODAY)
    assert len(names) == 5 and "해외" not in names and names[0] == "참가확정"


def test_forum_tags_soon_only_when_posted_and_within_window(contest):
    assert "마감임박" not in forum_tag_names(contest, TODAY)  # stored
    assert "마감임박" not in forum_tag_names(replace(contest, status="posted"), date(2026, 12, 10))
    assert "마감임박" in forum_tag_names(replace(contest, status="posted"), date(2026, 12, 14))
    assert "마감임박" in forum_tag_names(replace(contest, status="posted"), date(2026, 12, 17))
    assert "마감임박" not in forum_tag_names(replace(contest, status="posted"), date(2026, 12, 18))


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


def _texts(posts):
    return "\n".join((p.content or "") for p in posts)


def _ids(posts):
    return [e.footer.text.split("#")[1].split(" ")[0] for p in posts for e in p.embeds]


def test_backlog_filters_and_sorts(contest):
    a = with_cls(replace(contest, id=1, deadline=date(2026, 12, 30)), fit_score=60)
    b = with_cls(replace(contest, id=2, deadline=date(2026, 12, 31)), fit_score=90)
    c = with_cls(replace(contest, id=3, deadline=date(2026, 12, 8)), fit_score=99)
    posts = build_backlog_posts([a, b, c], date(2026, 12, 5), 7)
    assert _ids(posts) == ["2", "1"]
    assert len(posts) == 1 and "/공모전 게시" in posts[0].content


def test_backlog_text_tail_chunks(contest):
    cs = [with_cls(replace(contest, id=i, deadline=date(2026, 12, 30)), fit_score=50) for i in range(100)]
    posts = build_backlog_posts(cs, date(2026, 12, 5), 7)
    assert len(posts) > 3 and all(len(p.content or "") <= 2000 for p in posts)
    assert sum(len(p.embeds) for p in posts) == 20


def test_poster_card_full(contest):
    c = with_cls(replace(contest, id=105, image_url="https://x.test/a.png", popularity="7,618명 등록",
                         location="온라인", deadline=date(2026, 12, 20)), fit_score=88, prize="1,000만원")
    e = build_poster_card(c, date(2026, 12, 5))
    assert e.color.value == TAG_COLOR[Tag.SECURITY]
    assert e.author.name == "보안·CTF · Dev-Event"
    assert e.title == c.title and e.url == c.source_url
    assert e.description == "마감 D-15 · 상금 1,000만원 · 7,618명 등록 · 온라인"
    assert e.thumbnail.url == "https://x.test/a.png"
    assert e.footer.text == "적합도 88 · #105 · /공모전 게시 105"


def test_poster_card_without_image_or_extras(contest):
    c = with_cls(replace(contest, deadline=date(2026, 12, 20), prize_text=None), prize=None)
    e = build_poster_card(c, date(2026, 12, 5))
    assert not e.thumbnail and e.description == "마감 D-15"


def test_backlog_posts_counts(contest):
    def mk(n):
        return [with_cls(replace(contest, id=i + 1, deadline=date(2026, 12, 30)), fit_score=100 - i)
                for i in range(n)]
    today = date(2026, 12, 5)
    p0 = build_backlog_posts([], today, 7)
    assert len(p0) == 1 and p0[0].embeds == [] and p0[0].content
    p5 = build_backlog_posts(mk(5), today, 7)
    assert len(p5) == 1 and len(p5[0].embeds) == 5
    p25 = build_backlog_posts(mk(25), today, 7)
    assert len(p25) >= 3 and [len(p.embeds) for p in p25[:2]] == [10, 10]
    tail = "\n".join(p.content for p in p25[2:])
    assert tail.count("`#") == 5 and all(not p.embeds for p in p25[2:])


def test_backlog_posts_respect_6000_limit(contest):
    cs = [with_cls(replace(contest, id=i + 1, title="가" * 256, deadline=date(2026, 12, 30),
                           popularity="나" * 60, location="다" * 60),
                   fit_score=90 - i, prize="라" * 500) for i in range(12)]
    posts = build_backlog_posts(cs, date(2026, 12, 5), 7)
    assert all(sum(len(e) for e in p.embeds) <= 6000 for p in posts)
    assert sum(len(p.embeds) for p in posts) == 12


def test_contest_embed_has_thumbnail_and_extra_fields(contest):
    c = replace(contest, image_url="https://x.test/a.png", popularity="N명", location="온라인")
    e = build_contest_embed(c, [], date(2026, 12, 5))
    assert e.thumbnail.url == "https://x.test/a.png"
    names = [f.name for f in e.fields]
    assert "인기" in names and "장소" in names
    plain = build_contest_embed(contest, [], date(2026, 12, 5))
    assert not plain.thumbnail and "인기" not in [f.name for f in plain.fields]


def test_change_note():
    assert build_change_note({"deadline": (date(2026, 12, 17), date(2026, 12, 24))}) == "마감 연장 12.17 → 12.24"
    assert build_change_note({"deadline": (date(2026, 12, 24), date(2026, 12, 17))}) == "마감 변경 12.24 → 12.17"
    assert build_change_note({"prize_text": ("a", "b")}) == "상금 변경 a → b"


def test_deadline_fallback_consistent_in_title_and_backlog(contest):
    # 공고에 마감이 없으면 카드처럼 분류 결과의 마감을 쓴다.
    c = with_cls(replace(contest, deadline=None), deadline=date(2099, 1, 1))
    assert thread_title(c).startswith("[D-")
    posts = build_backlog_posts([c], date(2026, 12, 5), 7)
    assert _ids(posts) == [str(c.id)] and "마감 D-" in posts[0].embeds[0].description


def test_source_names_cover_all_collectors(contest):
    from contest_radar.discord_ui.cards import SOURCE_NAMES

    assert SOURCE_NAMES == {
        "dev_event": "Dev-Event", "devpost": "Devpost", "ctftime": "CTFtime",
        "linkareer": "링커리어", "wevity": "위비티", "thinkgood": "씽굿",
        "contestkorea": "콘테스트코리아", "itchio": "itch.io", "mlh": "MLH",
    }
    e = build_contest_embed(replace(contest, source="wevity"), [], date(2026, 12, 5))
    assert e.author.name == "위비티 · 국내"


def test_backlog_posts_overflow_defers_cards(contest, monkeypatch):
    from contest_radar.discord_ui import cards

    limit = 1500
    monkeypatch.setattr(cards, "EMBED_TOTAL", limit)
    cs = [with_cls(replace(contest, id=i + 1, title="가" * 256, deadline=date(2026, 12, 30),
                           popularity="나" * 60, location="다" * 60),
                   fit_score=100 - i, prize="라" * 500) for i in range(25)]
    posts = build_backlog_posts(cs, date(2026, 12, 5), 7)
    card_posts = [p for p in posts if p.embeds]
    assert len(card_posts) > 2  # 10+10 분할보다 더 잘게 나뉜다
    assert all(sum(len(e) for e in p.embeds) <= limit for p in card_posts)
    assert _ids(posts) == [str(i) for i in range(1, 21)]  # 순위 순서, 중복·누락 없음
    tail = [p for p in posts if not p.embeds and p.content != cards.BACKLOG_HEADER]
    assert "\n".join(p.content for p in tail).count("`#") == 5
