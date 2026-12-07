import struct
from dataclasses import replace
from datetime import date

import pytest

from contest_radar.discord_ui.cards import (
    PLACEHOLDER_DIR, build_backlog_posts, build_contest_embed, build_poster_card,
    placeholder_file, placeholder_name,
)
from contest_radar.models import Classification, Tag
from tests.conftest import with_cls

NAMES = ["hackathon", "security", "game", "webapp", "ai", "etc"]


@pytest.mark.parametrize("name", NAMES)
def test_placeholder_assets_exist(name):
    data = (PLACEHOLDER_DIR / f"{name}.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    assert struct.unpack(">II", data[16:24]) == (256, 256)


def test_placeholder_name_and_file(contest):
    assert placeholder_name(replace(contest, image_url="https://x.test/a.png")) is None
    assert placeholder_name(contest) == "security.png"
    assert placeholder_name(replace(contest, classification=None)) == "etc.png"
    f1, f2 = placeholder_file("game.png"), placeholder_file("game.png")
    assert f1 is not f2 and f1.filename == "game.png"


def test_poster_card_placeholder_thumbnail(contest):
    today = date(2026, 12, 5)
    c = replace(with_cls(contest, tags=[Tag.GAME]), image_url=None)
    assert build_poster_card(c, today).thumbnail.url == "attachment://game.png"
    none = replace(contest, classification=Classification(
        is_it=True, tags=[], summary=["s"], fit_score=50, reason="r"), image_url=None)
    assert build_poster_card(none, today).thumbnail.url == "attachment://etc.png"
    with_img = replace(contest, image_url="https://x.test/a.png")
    assert build_poster_card(with_img, today).thumbnail.url == "https://x.test/a.png"


def test_contest_embed_placeholder_thumbnail(contest):
    e = build_contest_embed(replace(contest, image_url=None), [], date(2026, 12, 5))
    assert e.thumbnail.url == "attachment://security.png"
    e = build_contest_embed(replace(contest, image_url="https://x.test/a.png"), [], date(2026, 12, 5))
    assert e.thumbnail.url == "https://x.test/a.png"


def test_backlog_posts_all_cards(contest):
    tags = [Tag.GAME, Tag.AI, Tag.WEBAPP]
    cs = [with_cls(replace(contest, id=i + 1, deadline=date(2026, 12, 30),
                           image_url=None if i % 4 else "https://x.test/a.png"),
                   fit_score=100 - i, tags=[tags[i % 3]]) for i in range(25)]
    posts = build_backlog_posts(cs, date(2026, 12, 5), 7)
    assert sum(len(p.embeds) for p in posts) == 25
    assert all(p.embeds for p in posts)
    for p in posts:
        used = []
        for e in p.embeds:
            u = e.thumbnail.url
            if u and u.startswith("attachment://") and u[13:] not in used:
                used.append(u[13:])
        assert list(p.files) == used
