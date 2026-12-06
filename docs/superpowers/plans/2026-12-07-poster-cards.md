# 공고 카드 묶음(포스터) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 첫 수집 목록과 공고 카드를 이미지·인기도·장소가 들어간 카드(임베드) 묶음으로 보여 준다.

**Architecture:** `RawContest`/`Contest`/DB에 선택 칸 3개(`image_url`, `popularity`, `location`)를 추가하고, 수집기 7곳이 이미 받는 응답에서 값을 채운다. `cards.py`에 카드 한 장 빌더를 추가해 백로그 상위 20개를 임베드 10장씩 보내고, 개별 공고 카드에도 같은 데이터를 붙인다.

**Tech Stack:** Python 3.12, discord.py 2.6+, sqlite3, selectolax(lexbor), pytest + respx.

**Spec:** `docs/superpowers/specs/2026-12-07-poster-cards-design.md`

## Global Constraints

- 추가 HTTP 요청 금지: 이미 받아 오는 응답에서만 값을 꺼낸다. 위비티 이미지는 이미 받는 상세(최대 15건)에서만.
- `image_url`은 절대 `https://` URL이거나 None. `//`로 시작하면 `https:`를 붙인다. 이중 슬래시 경로(`.org//media`)는 하나로 정리한다.
- `popularity`/`location`은 짧은 한국어 문구(30자 이내)이거나 None. 숫자는 천 단위 쉼표.
- 기존 DB는 시작 시 `ALTER TABLE contests ADD COLUMN ...`을 멱등 실행해 이어 쓴다(이미 있으면 건너뜀). 기존 행은 NULL.
- 이미지·인기도·장소 변화는 변경 댓글 대상이 아니다(`_COMPARED_FIELDS` 그대로). 같은 수집처 갱신 때 새 값이 있으면 덮어쓴다(댓글 없음).
- 첫 수집 목록은 멘션 없음(`allowed_mentions` none) 유지. 사용자에게 보이는 문구는 한국어.
- 임베드 제한: 메시지당 10장, 메시지 합계 6000자. 넘으면 그 메시지의 장수를 줄인다.

## Review Focus

1. 이미지가 없는 공고: 카드에 썸네일이 빠지고 나머지는 정상 표시 → Task 3 테스트
2. 백로그가 0개/5개/25개일 때: 0개면 안내만, 5개면 카드 메시지 1개, 25개면 카드 10+10과 한 줄 목록 5줄 → Task 3 테스트
3. 기존 DB(새 칸 없음)로 시작: 마이그레이션 후 기존 공고 읽기·쓰기 정상 → Task 1 테스트
4. 셀렉터가 비거나 값이 이상한 항목(빈 logo, `srcset` 없음, 숫자 아닌 joined): None으로 두고 수집 계속 → Task 2 테스트
5. 10장 합계가 6000자를 넘는 긴 제목·상금: 장수를 줄여 전송 실패가 없음 → Task 3 테스트

---

### Task 1: 데이터 칸 추가와 DB 마이그레이션

**Files:**
- Modify: `contest_radar/models.py` (RawContest, Contest)
- Modify: `contest_radar/db.py` (SCHEMA, init_schema, insert_contest, _contest, update_fields)
- Modify: `contest_radar/pipeline/runner.py` (_apply_update)
- Test: `tests/test_db.py`, `tests/pipeline/test_runner.py` (기존 파일에 추가; 경로는 실제 위치에 맞춘다)

**Interfaces:**
- Produces: `RawContest.image_url: str | None = None`, `RawContest.popularity: str | None = None`, `RawContest.location: str | None = None` (기본값이 있으므로 dataclass 맨 뒤에 둔다). `Contest`도 같은 세 칸(기본 None).
- Produces: `Repo.init_schema()`가 기존 테이블에 없는 세 칸을 `ALTER TABLE ADD COLUMN`으로 추가.

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_insert_and_read_poster_fields`: 세 칸을 채운 RawContest를 넣고 `repo.get(id)`가 같은 값을 돌려준다.
  - `test_migrates_old_schema`: 세 칸 없는 옛 `contests` 테이블을 만든 DB 파일에 행 하나를 넣고, `Repo(path).init_schema()`를 두 번 호출해도 오류가 없으며 옛 행의 세 칸은 None.
  - `test_same_source_update_fills_poster_fields_without_change_note`: 같은 수집처 재수집에서 `image_url`만 새로 생기면 DB에는 저장되고 `result.updated`에는 들어가지 않는다.
- [ ] **Step 2:** `pytest tests -k "poster_fields or migrates_old_schema"` → FAIL
- [ ] **Step 3:** 구현. `_apply_update`는 같은 수집처일 때 세 칸 중 새 값이 있고 다르면 `update_fields`로 조용히 저장한 뒤 기존 비교 로직을 진행한다.
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: image, popularity and location fields with schema migration`

### Task 2: 수집기 7곳에서 값 채우기

**Files:**
- Modify: `contest_radar/collectors/devpost.py`, `ctftime.py`, `itchio.py`, `wevity.py`, `contestkorea.py`, `mlh.py`, `dev_event.py`
- Test: 각 `tests/collectors/test_<source>.py`에 추가(기존 fixture 사용)

**Interfaces:**
- Consumes: Task 1의 `RawContest` 세 칸.
- 매핑은 spec의 "수집처별 매핑" 표를 그대로 따른다. 필드 경로: Devpost `thumbnail_url`/`registrations_count`/`displayed_location.location`; CTFtime `logo`/`participants`/`onsite`+`location`; itch.io `div.jam_cover img`의 `srcset` 2x(없으면 `src`)/`.jam_stats .number`; 위비티 상세 `.thumb img[src]`(+`https://www.wevity.com`)/목록 `div.read`; 콘테스트코리아 `span.icon_like`; MLH `formatLabel`+`location`; Dev-Event `분류` 태그 중 온라인/오프라인(…).
- 문구: Devpost "N명 등록", CTFtime "N팀", itch.io "N명 참가", 위비티 "조회 N", 콘테스트코리아 "관심 N". 장소: "온라인" 또는 "오프라인 · <장소>" (MLH는 formatLabel 그대로 + 장소).

- [ ] **Step 1: 실패하는 테스트 작성** — 수집처마다 fixture 첫 항목의 세 칸 기대값을 단언(실제 fixture 값을 읽어 정확한 문자열로). 추가로:
  - `test_ctftime_empty_logo_is_none`, `test_devpost_protocol_relative_thumbnail_gets_https`, `test_itchio_without_srcset_uses_src`, `test_wevity_list_only_item_has_no_image`(상세 실패 시 image None, 수집 계속).
- [ ] **Step 2:** `pytest tests/collectors -q` → 새 테스트 FAIL
- [ ] **Step 3:** 구현. 값 추출 실패는 None(예외로 항목을 버리지 않는다).
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: collect images, popularity and location from sources`

### Task 3: 카드 묶음 빌더와 백로그 게시

**Files:**
- Modify: `contest_radar/discord_ui/cards.py`
- Modify: `contest_radar/discord_ui/bot.py` (`_post_backlog`)
- Test: `tests/discord_ui/test_cards.py`, `tests/discord_ui/test_bot_publish.py`

**Interfaces:**
- Consumes: Task 1의 `Contest` 세 칸, 기존 `TAG_COLOR`, `TAG_LABELS`, `SOURCE_NAMES`, `effective_deadline`, `dday`, `truncate`, `chunk_text`.
- Produces:
  - `build_poster_card(c: Contest, today: date) -> discord.Embed` — 색: 첫 태그 `TAG_COLOR`; author `"<분야> · <수집처 이름>"`; title `truncate(c.title, 256)` + url; description 한 줄 `"마감 D-15 · 상금 … · <popularity> · <location>"`(없는 항목 생략, 상금은 `cl.prize or c.prize_text`); `image_url` 있으면 `set_thumbnail`; footer `"적합도 88 · #105 · /공모전 게시 105"`.
  - `build_backlog_posts(contests: list[Contest], today: date, min_days: int) -> list[BacklogPost]` — `BacklogPost = (content: str | None, embeds: list[discord.Embed])`(NamedTuple). 기존 필터·정렬을 그대로 쓰고: 첫 글 `content`=안내 문구 + 상위 1~10위 카드, 둘째 글 11~20위 카드, 21위부터 기존 한 줄 형식 텍스트(chunk_text). 한 글의 임베드 합이 6000자를 넘으면 넘치는 카드를 다음 글로 미룬다. 0개면 안내 한 글만.
  - `build_contest_embed`: `image_url` 있으면 `set_thumbnail`; `popularity`/`location` 있으면 inline 필드 "인기"/"장소" 추가.
  - 기존 `build_backlog_message`는 제거하고 호출부를 교체(다른 호출부가 있으면 함께).
- `_post_backlog`: 첫 `BacklogPost`로 `forum.create_thread(name=..., content=..., embeds=..., allowed_mentions=_NO_MENTIONS)`, 나머지는 `thread.send(content=..., embeds=..., allowed_mentions=_NO_MENTIONS)`.

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_poster_card_full`: 세 칸과 상금이 있는 공고 → 색, author, description에 네 항목, thumbnail url, footer 문자열 단언.
  - `test_poster_card_without_image_or_extras`: 셋 다 None → thumbnail 없음, description은 `"마감 D-…"`만.
  - `test_backlog_posts_counts`: 0개 → 1글(임베드 0), 5개 → 1글(임베드 5), 25개 → 글 3개 이상, 임베드 10 + 10, 나머지 텍스트에 `#id` 5줄.
  - `test_backlog_posts_respect_6000_limit`: 제목 256자·상금 긴 공고 12개 → 모든 글의 `sum(len(e) for e in embeds) <= 6000`이고 카드 총 12장 유지(20위 안이므로).
  - `test_contest_embed_has_thumbnail_and_extra_fields`.
  - `test_post_backlog_sends_embeds_without_mentions` (FakeBot): create_thread에 embeds가 전달되고 allowed_mentions가 none.
- [ ] **Step 2:** `pytest tests/discord_ui -q` → 새 테스트 FAIL
- [ ] **Step 3:** 구현
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: poster-style card bundle for backlog list and contest cards`
- [ ] **Step 6: 수동 확인(사용자):** 봇 재시작 후 DB 백업 → 새 DB로 `/설치`·`/수집 지금` → `#신규-공모전` 첫 수집 목록이 카드로 보이는지.
