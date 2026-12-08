"""수집처마다 사람이 보는 목록 화면을 찍고, 봇이 가져오는 영역에 필드별 색 상자를 씌운다.

개발용 도구다(런타임 의존성 아님). 설치된 Edge를 headless로 쓰므로 브라우저를 따로 받지 않는다.

    .venv/Scripts/python -m pip install playwright
    .venv/Scripts/python scripts/snapshot_sources.py            # 전부
    .venv/Scripts/python scripts/snapshot_sources.py wevity     # 하나만

결과: docs/sources/img/<site>.png. 로그인·봇 확인 화면이 뜨는 사이트는 건너뛰고 이유를 출력한다.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "sources" / "img"

# 필드별 고정 색(문서 범례와 같다).
COLORS = {
    "제목": "#e74c3c", "마감": "#e67e22", "행사일": "#f1c40f", "상금": "#2ecc71",
    "주최": "#3498db", "분류": "#9b59b6", "이미지": "#ff6fae", "인기": "#95a5a6", "장소": "#7f8c8d",
}
ITEMS = 3  # 항목 몇 개에 칠할지


@dataclass(frozen=True)
class Region:
    field: str
    css: str | None = None  # 항목 안에서 찾을 셀렉터
    text: str | None = None  # 또는 이 정규식에 맞는 가장 작은 하위 요소


@dataclass(frozen=True)
class Site:
    name: str
    url: str
    item: str  # 목록 한 칸
    regions: tuple[Region, ...]
    blocked_title: str | None = None  # 이 문구가 제목에 있으면 봇 확인 화면


SITES: tuple[Site, ...] = (
    Site("contestkorea", "https://www.contestkorea.com/sub/list.php?int_gbn=1&Txt_bcode=030310001",
         "div.list_style_2 > ul > li", (
             Region("제목", "div.title a span.txt"), Region("분류", "span.category"),
             Region("주최", "ul.host li.icon_1"), Region("마감", "span.step-1"), Region("인기", "span.icon_like"))),
    Site("wevity", "https://www.wevity.com/?c=find&s=1&gub=1&cidx=20", "ul.list > li", (
        Region("제목", "div.tit a"), Region("분류", "div.sub-tit"), Region("주최", "div.organ"),
        Region("마감", "div.day"), Region("인기", "div.read"))),
    Site("thinkgood", "https://www.thinkcontest.com/thinkgood/user/contest/index.do", "tr.contentitem", (
        Region("제목", "div.tit"), Region("분류", "div.category p"), Region("주최", "td:nth-child(3)"),
        Region("마감", "td:nth-child(5)"))),
    Site("linkareer", "https://linkareer.com/list/contest?filterBy_categoryIDs=35&filterBy_status=OPEN",
         "div[class*=ActivityListCardItem__StyledWrapper]", (
             Region("제목", "h5.activity-title"), Region("주최", "p.organization-name"),
             Region("마감", "[class*=SecondInfoText] > div:nth-child(1)"), Region("이미지", "div.image-wrapper"))),
    Site("dev_event", "https://github.com/brave-people/Dev-Event", "article.markdown-body li", (
        Region("제목", "strong a"), Region("분류", text=r"^분류:"), Region("주최", text=r"^주최:"),
        Region("마감", text=r"^접수:"), Region("행사일", text=r"^일시:"))),
    Site("ctftime", "https://ctftime.org/event/list/upcoming", "table.table tr", (
        Region("제목", "td:nth-child(1) a"), Region("행사일", "td:nth-child(2)"),
        Region("장소", "td:nth-child(4)"), Region("인기", "td:nth-child(7)"))),
    Site("itchio", "https://itch.io/jams/upcoming", "div.jam", (
        Region("제목", "h3 a"), Region("이미지", "div.jam_cover"), Region("주최", "div.hosted_by"),
        Region("행사일", "div.timestmap"), Region("인기", ".jam_stats"))),
    Site("mlh", "https://www.mlh.com/seasons/2027/events", "a.block.rounded-card", (
        Region("제목", "h4"), Region("이미지", "img"), Region("행사일", text=r"^[A-Z]{3} \d{2}"),
        Region("장소", "div.flex.flex-col.gap-2 > div:nth-child(2) span.truncate"), Region("장소", "span[title]"))),
    Site("devpost", "https://devpost.com/hackathons", ".hackathon-tile", (
        Region("제목", "h3"),), blocked_title="잠시만"),
)

# 항목마다 영역을 찾아 색 상자와 이름표를 그리고, 칠한 범위(문서 좌표)를 돌려준다.
DRAW_JS = r"""
({item, regions, colors, limit}) => {
  const pick = (root, r) => {
    if (r.css) return root.querySelector(r.css);
    const re = new RegExp(r.text);
    let best = null;
    for (const el of root.querySelectorAll('*')) {
      const t = (el.innerText || '').trim();
      if (re.test(t) && (!best || best.contains(el))) best = el;
    }
    return best;
  };
  const items = [...document.querySelectorAll(item)].filter(it => pick(it, regions[0])).slice(0, limit);
  const box = {x1: 1e9, y1: 1e9, x2: 0, y2: 0};
  let drawn = 0;
  for (const it of items) {
    const ir = it.getBoundingClientRect();
    box.x1 = Math.min(box.x1, ir.left + scrollX); box.y1 = Math.min(box.y1, ir.top + scrollY);
    box.x2 = Math.max(box.x2, ir.right + scrollX); box.y2 = Math.max(box.y2, ir.bottom + scrollY);
    for (const r of regions) {
      const el = pick(it, r);
      if (!el) continue;
      const b = el.getBoundingClientRect();
      if (!b.width || !b.height) continue;
      const c = colors[r.field];
      const d = document.createElement('div');
      Object.assign(d.style, {position: 'absolute', left: (b.left + scrollX - 2) + 'px',
        top: (b.top + scrollY - 2) + 'px', width: (b.width + 4) + 'px', height: (b.height + 4) + 'px',
        border: `3px solid ${c}`, background: c + '22', zIndex: 2147483646, pointerEvents: 'none',
        boxSizing: 'border-box', borderRadius: '4px'});
      const tag = document.createElement('span');
      tag.textContent = r.field;
      Object.assign(tag.style, {position: 'absolute', right: '-3px', top: '-20px', background: c,
        color: '#fff', font: 'bold 12px sans-serif', padding: '1px 5px', borderRadius: '3px',
        whiteSpace: 'nowrap'});
      d.appendChild(tag);
      document.body.appendChild(d);
      drawn++;
    }
  }
  return {items: items.length, drawn, box};
}
"""


def snap(page, site: Site) -> str:
    page.goto(site.url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(5000)
    if site.blocked_title and site.blocked_title in page.title():
        return "봇 확인 화면이 떠서 건너뜀(CAPTCHA는 풀지 않는다)"
    res = page.evaluate(DRAW_JS, {"item": site.item, "colors": COLORS, "limit": ITEMS,
                                  "regions": [{"field": r.field, "css": r.css, "text": r.text}
                                              for r in site.regions]})
    if not res["items"]:
        return "목록 항목을 찾지 못함(화면 구조가 바뀌었을 수 있음)"
    b = res["box"]
    pad = 30
    clip = {"x": max(0, b["x1"] - pad), "y": max(0, b["y1"] - pad),
            "width": min(1400, b["x2"] - b["x1"] + 2 * pad), "height": min(2400, b["y2"] - b["y1"] + 2 * pad)}
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f"{site.name}.png"), clip=clip, full_page=True)
    return f"저장: 항목 {res['items']}개, 상자 {res['drawn']}개"


def main(names: list[str]) -> int:
    sites = [s for s in SITES if not names or s.name in names]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1600}, locale="ko-KR")
        for site in sites:
            try:
                print(f"{site.name}: {snap(page, site)}")
            except PlaywrightError as e:
                print(f"{site.name}: 실패 {e.message.splitlines()[0]}")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
