"""예시 이미지(256x256 PNG) 6장을 만든다. 결과물은 저장소에 커밋되어 있어 평소엔 돌릴 필요가 없다.

필요한 것: `pip install pillow` (런타임 의존성이 아니라 이 스크립트에서만 쓴다)
사용: python scripts/make_placeholders.py --font C:/Windows/Fonts/malgunbd.ttf
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from contest_radar.models import ETC_LABEL, TAG_COLOR, TAG_LABELS, Tag

SIZE = 256
WHITE = (255, 255, 255)
ETC_COLOR = 0x95A5A6
OUT = Path(__file__).resolve().parent.parent / "contest_radar" / "assets" / "placeholders"
CX, CY = SIZE // 2, 86  # 도형 중심


def _star(d: ImageDraw.ImageDraw) -> None:
    pts = []
    for i in range(10):
        r = 52 if i % 2 == 0 else 22
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((CX + r * math.cos(a), CY + r * math.sin(a)))
    d.polygon(pts, fill=WHITE)


def _shield(d: ImageDraw.ImageDraw) -> None:
    d.polygon([(CX - 42, CY - 46), (CX + 42, CY - 46), (CX + 42, CY + 4),
               (CX, CY + 54), (CX - 42, CY + 4)], fill=WHITE)


def _gamepad(d: ImageDraw.ImageDraw, color: int) -> None:
    d.rounded_rectangle((CX - 56, CY - 30, CX + 56, CY + 30), radius=28, fill=WHITE)
    bg = (color >> 16 & 255, color >> 8 & 255, color & 255)
    d.rectangle((CX - 38, CY - 4, CX - 14, CY + 4), fill=bg)
    d.rectangle((CX - 30, CY - 12, CX - 22, CY + 12), fill=bg)
    d.ellipse((CX + 14, CY - 12, CX + 26, CY), fill=bg)
    d.ellipse((CX + 28, CY, CX + 40, CY + 12), fill=bg)


def _window(d: ImageDraw.ImageDraw, color: int) -> None:
    d.rounded_rectangle((CX - 54, CY - 40, CX + 54, CY + 40), radius=8, fill=WHITE)
    bg = (color >> 16 & 255, color >> 8 & 255, color & 255)
    d.rectangle((CX - 54, CY - 20, CX + 54, CY - 16), fill=bg)


def _chip(d: ImageDraw.ImageDraw, color: int) -> None:
    bg = (color >> 16 & 255, color >> 8 & 255, color & 255)
    d.rounded_rectangle((CX - 34, CY - 34, CX + 34, CY + 34), radius=8, fill=WHITE)
    for k in (-20, 0, 20):  # 핀: 좌우 / 위아래
        d.rectangle((CX - 50, CY + k - 3, CX - 34, CY + k + 3), fill=WHITE)
        d.rectangle((CX + 34, CY + k - 3, CX + 50, CY + k + 3), fill=WHITE)
        d.rectangle((CX + k - 3, CY - 50, CX + k + 3, CY - 34), fill=WHITE)
        d.rectangle((CX + k - 3, CY + 34, CX + k + 3, CY + 50), fill=WHITE)
    d.rectangle((CX - 16, CY - 16, CX + 16, CY + 16), fill=bg)


def _dots(d: ImageDraw.ImageDraw) -> None:
    for k in (-40, 0, 40):
        d.ellipse((CX + k - 14, CY - 14, CX + k + 14, CY + 14), fill=WHITE)


SPECS: list[tuple[str, int, str]] = [
    (t.value, TAG_COLOR[t], TAG_LABELS[t]) for t in Tag
] + [("etc", ETC_COLOR, ETC_LABEL)]


def make(name: str, color: int, label: str, font_path: str) -> Image.Image:
    img = Image.new("RGB", (SIZE, SIZE), (color >> 16 & 255, color >> 8 & 255, color & 255))
    d = ImageDraw.Draw(img)
    shape = {"hackathon": lambda: _star(d), "security": lambda: _shield(d),
             "game": lambda: _gamepad(d, color), "webapp": lambda: _window(d, color),
             "ai": lambda: _chip(d, color), "etc": lambda: _dots(d)}[name]
    shape()
    size = 44
    font = ImageFont.truetype(font_path, size)
    while d.textlength(label, font=font) > SIZE - 32 and size > 20:
        size -= 2
        font = ImageFont.truetype(font_path, size)
    d.text((CX, 188), label, font=font, fill=WHITE, anchor="mm")
    return img


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--font", required=True, help="굵은 한글 TTF 경로")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, color, label in SPECS:
        make(name, color, label, args.font).save(OUT / f"{name}.png")
        print("wrote", OUT / f"{name}.png")


if __name__ == "__main__":
    main()
