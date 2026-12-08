# 규칙 기반 수집·분류 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AI 분류를 규칙 분류로 바꾸고, 사용자가 고른 카테고리만 수집해 B안 카드로 게시한다.

**Architecture:** `Classifier` 프로토콜은 그대로 두고 `RuleClassifier`(사이트 고정 태그 + 제목 키워드 + 사이트 분류 보충)를 꽂는다. AI 코드·의존성을 지우고, 카드는 값 있는 칸만 보이게 다시 그린다. 시작 시 한 번 기존 공고를 다시 분류한다.

**Tech Stack:** Python 3.12, discord.py 2.6+, pydantic 2, selectolax, httpx, pytest(+asyncio, respx), Playwright(개발 스크립트만).

**Spec:** docs/superpowers/specs/2026-12-08-rule-based-collection-design.md

## Global Constraints

- 테스트: `.venv/Scripts/python -m pytest -q tests/collectors` 와 `.venv/Scripts/python -m pytest -q --ignore=tests/collectors` 를 따로 돌린다(conftest 충돌).
- 비밀 값은 `.env`에만. 출력·커밋 금지.
- 포럼 태그 이름(정확히): 해커톤, 보안·CTF, 게임, 웹·앱, AI·데이터, 기타, 국내, 해외, 온라인, 오프라인, 마감임박, 참가확정, **행사**(새로, 이모지 🎤). 합계 13개.
- 포럼 태그 순서: 상태(참가확정/마감임박) → 행사 → 분야(없으면 기타) → 방식 → 지역, 최대 5개.
- 위비티 카테고리 id: `(20, 21, 22)`.
- config.yaml `excluded_categories: [모임, 교육, 부트캠프]`.
- kv 키 `rules_v1` (다시 분류 1회 표시).
- 태그 없는 공고도 자동 게시('기타'), 멘션 없음.
- 카드 문구는 한국어. 커밋 메시지 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. 영문 약어 오탐: "Daily", "webinar", "apple" 같은 제목에 AI·웹·앱 태그가 붙지 않아야 한다 → Task 1 테스트.
2. 예전 AI JSON(요약·적합도·이유 포함)이 새 모델로 그대로 읽혀야 한다 → Task 1 테스트.
3. 위비티 카테고리 3개에 같은 공고가 겹쳐도 한 번만 수집 → Task 4 테스트.
4. 다시 분류가 두 번 돌지 않고, posted/confirmed 상태를 바꾸지 않으며, AI가 뽑은 마감을 잃지 않음 → Task 5 테스트.
5. 값이 없는 칸이 카드에 "-"로 나오지 않아야 한다 → Task 3 테스트.

---

### Task 1: 모델과 규칙 분류기

**Files:**
- Modify: `contest_radar/models.py`
- Create: `contest_radar/pipeline/rules.py`
- Test: `tests/pipeline/test_rules.py`, `tests/test_models.py`

**Interfaces:**
- Produces:
  - `Classification.kind: Literal["contest","event"] = "contest"`, `fit_score: int = Field(default=0, ge=0, le=100)`, `reason: str = ""`
  - `models.EVENT_LABEL = "행사"`, `FORUM_TAG_EMOJI["행사"] = "🎤"`, `ALL_FORUM_TAGS`에 `EVENT_LABEL`을 상태 라벨 앞 아무 곳에 포함(13개)
  - `rules.SOURCE_TAGS: dict[str, Tag]` = ctftime→SECURITY, devpost→HACKATHON, mlh→HACKATHON, itchio→GAME
  - `rules.KEYWORDS: dict[Tag, tuple[str, ...]]` (spec 1절 목록)
  - `rules.EVENT_KINDS = ("컨퍼런스", "세미나")`
  - `rules.field_tags(raw: RawContest) -> list[Tag]`
  - `rules.event_format(location: str | None) -> Literal["online","offline"] | None`
  - `class RuleClassifier: async def classify(self, raw: RawContest) -> Classification`

- [ ] **Step 1: 실패하는 테스트**

```python
# tests/pipeline/test_rules.py
import pytest
from dataclasses import replace
from contest_radar.models import Tag
from contest_radar.pipeline.rules import RuleClassifier, field_tags, event_format

def r(raw, **kw): return replace(raw, **kw)

def test_source_fixed_tag(raw):
    assert field_tags(r(raw, source="ctftime", title="Some CTF 2027", category_hint="ctf")) == [Tag.SECURITY]
    assert field_tags(r(raw, source="itchio", title="Cozy Jam", category_hint="game jam")) == [Tag.GAME]

def test_title_keywords_in_order(raw):
    tags = field_tags(r(raw, source="wevity", title="2026 AI 해커톤", category_hint=None))
    assert tags == [Tag.HACKATHON, Tag.AI]

def test_ascii_acronym_needs_word_boundary(raw):
    for t in ("Daily Challenge", "webinar series", "apple festival", "Paint contest", "웹툰 공모전"):
        assert field_tags(r(raw, source="wevity", title=t, category_hint=None)) == []

def test_category_fallback_only_when_no_keyword(raw):
    assert field_tags(r(raw, source="wevity", title="2026 공공 서비스 공모전",
                        category_hint="광고/마케팅, 웹/모바일/IT")) == [Tag.WEBAPP]
    assert field_tags(r(raw, source="thinkgood", title="과학 경진대회",
                        category_hint="게임/소프트웨어, 과학")) == []

def test_description_is_not_searched(raw):
    assert field_tags(r(raw, source="linkareer", title="물리 탐구 대회", category_hint="과학/공학",
                        description="AI 해커톤 게임 앱")) == []

def test_event_format():
    assert event_format("온라인") == "online"
    assert event_format("오프라인 · 서울 강남구") == "offline"
    assert event_format(None) is None and event_format("미정") is None

async def test_classify_event_kind_and_defaults(raw):
    cls = await RuleClassifier().classify(
        r(raw, source="dev_event", title="AI 컨퍼런스 2026", category_hint="컨퍼런스", location="온라인"))
    assert cls.is_it and cls.kind == "event" and cls.tags == [Tag.AI]
    assert cls.format == "online" and cls.summary == [] and cls.fit_score == 0 and cls.reason == ""

async def test_classify_contest_kind(raw):
    cls = await RuleClassifier().classify(r(raw, source="dev_event", title="해커톤", category_hint="해커톤"))
    assert cls.kind == "contest" and cls.tags == [Tag.HACKATHON]
```

```python
# tests/test_models.py 에 추가
def test_old_ai_json_still_loads():
    old = '{"is_it":true,"tags":["ai"],"summary":["a"],"fit_score":80,"reason":"r"}'
    c = Classification.model_validate_json(old)
    assert c.kind == "contest" and c.fit_score == 80

def test_forum_tags_include_event():
    assert "행사" in ALL_FORUM_TAGS and len(ALL_FORUM_TAGS) == 13 and FORUM_TAG_EMOJI["행사"] == "🎤"
```

- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/pipeline/test_rules.py tests/test_models.py` → ImportError/FAIL
- [ ] **Step 3: 구현** — `field_tags`: 소스 고정 → 키워드(소문자 `title + " " + (category_hint or "")`, 영문은 `prefilter._contains`와 같은 경계 정규식, 한글 '웹'은 '웹툰'일 때 맞추지 않는다) → 비었으면 hint에 `웹/모바일/IT` 포함 시 WEBAPP, dev_event hint `해커톤` 시 HACKATHON. 중복 제거, 순서 유지. `classify`는 kind = event if source=="dev_event" and hint in EVENT_KINDS.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, 이어서 `--ignore=tests/collectors` 전체 PASS
- [ ] **Step 5: 커밋** `feat: rule-based classifier and event kind`

### Task 2: AI 코드 제거

**Files:**
- Modify: `contest_radar/pipeline/classify.py`(→ `Classifier` 프로토콜과 `ClassificationError`만), `contest_radar/__main__.py`, `contest_radar/config.py`, `contest_radar/db.py`, `contest_radar/discord_ui/bot.py`, `contest_radar/discord_ui/jobs.py`, `pyproject.toml`, `README.md`, `.env.example`(있으면)
- Delete: `tests/pipeline/test_classify.py`, `tests/pipeline/conftest.py`의 FakeAnthropic(다른 픽스처가 없으면 파일째)
- Test: `tests/test_config.py`, `tests/test_startup.py`, `tests/test_db.py`, `tests/discord_ui/test_jobs.py`

**Interfaces:**
- Consumes: `RuleClassifier` (Task 1)
- Produces: `REQUIRED_ENV = ("DISCORD_TOKEN", "GUILD_ID")`; `Settings`에 `anthropic_api_key`, `mention_min_fit` 없음; `register_jobs(scheduler, collect, remind, digest)` (usage_report 인자 제거)

- [ ] **Step 1: 테스트 수정** — `test_config`: ANTHROPIC_API_KEY 없이 `missing_required_env == []`, `load_settings` 성공. `test_db`/`test_jobs`: llm_usage·usage report 테스트 삭제. `test_startup`: `main`이 `RuleClassifier`로 봇을 만든다(기존 패턴대로 monkeypatch).
- [ ] **Step 2: 실패 확인** — `--ignore=tests/collectors` 실행, 수정한 테스트 FAIL
- [ ] **Step 3: 구현** — 위 파일에서 anthropic import·ClaudeClassifier·SYSTEM_PROMPT·`add_llm_usage`·`llm_usage_since`·`run_usage_report`·`build_usage_report`·`USAGE_REPORT_CRON`·`usage_report` 메서드 삭제. `llm_usage` CREATE TABLE 문은 남긴다. pyproject dependencies에서 `anthropic` 삭제. README의 API 키 안내를 "AI 없이 규칙으로 분류" 설명으로 바꾼다. `grep -rn anthropic contest_radar tests` 결과가 비어야 한다.
- [ ] **Step 4: 통과 확인** — 두 테스트 명령 모두 PASS
- [ ] **Step 5: 커밋** `refactor: remove AI classifier and anthropic dependency`

### Task 3: 카드 B안, 포럼 태그, 멘션

**Files:**
- Modify: `contest_radar/discord_ui/cards.py`, `contest_radar/discord_ui/bot.py`(`excluded_line`, `_send_mentions`), `contest_radar/discord_ui/projects.py`(`kickoff_message`)
- Test: `tests/discord_ui/test_cards.py`, `test_publish_plan.py`, `test_projects.py`, `test_bot_publish.py`

**Interfaces:**
- Consumes: `Classification.kind`, `EVENT_LABEL` (Task 1)
- Produces: `build_mention_batches(contests: list[Contest], role_ids: dict[Tag, int]) -> list[str]` (min_fit 인자 제거); `excluded_line(c) -> str` = `제목 · 출처 · 사전필터 제외`

- [ ] **Step 1: 실패하는 테스트**

```python
def test_card_shows_only_filled_fields(contest):
    c = with_cls(replace(contest, prize_text=None, popularity=None, location=None, organizer=None,
                         event_start=None), summary=[], prize=None, event_date=None)
    e = build_contest_embed(c, [], TODAY)
    names = [f.name for f in e.fields]
    assert "총 상금" not in names and "팀 구성" not in names and "참가 대상" not in names
    assert all(f.value != "-" for f in e.fields)
    assert "적합도" not in (e.footer.text or "") and f"#{c.id}" in e.footer.text

def test_card_field_order(contest):
    c = replace(contest, prize_text="1천만원", organizer="KISA", location="온라인", popularity="조회 10")
    names = [f.name for f in build_contest_embed(c, [], TODAY).fields][:6]
    assert names[:2] == ["접수 마감", "대회일"] and names.index("상금") < names.index("장소") < names.index("주최")

def test_event_card_label(contest):
    c = with_cls(contest, kind="event")
    e = build_contest_embed(c, [], TODAY)
    assert e.description.startswith("🎤 행사") and "행사일" in [f.name for f in e.fields]

def test_forum_tags_event_first_after_status(contest):
    c = replace(with_cls(contest, kind="event", tags=[Tag.AI], format="online"), status="posted")
    assert forum_tag_names(c, FAR_TODAY)[:3] == ["행사", "AI·데이터", "온라인"]

def test_untagged_contest_gets_etc_and_no_mention(contest):
    c = with_cls(contest, tags=[])
    assert "기타" in forum_tag_names(c, TODAY)
    assert build_mention_batches([c], {t: 1 for t in Tag}) == []

def test_mentions_ignore_fit_score(contest):
    c = with_cls(contest, tags=[Tag.AI], fit_score=0)
    assert build_mention_batches([c], {Tag.AI: 9})[0].startswith("<@&9>")

def test_backlog_sorted_by_deadline(...):  # 마감 가까운 순, 같으면 id 순; 포스터 카드 푸터에 '적합도' 없음
```

(`TODAY`/`FAR_TODAY`는 test_cards.py의 기존 상수·픽스처를 쓴다. 이름이 다르면 그 파일의 것을 따른다.)

- [ ] **Step 2: 실패 확인** — `--ignore=tests/collectors` FAIL
- [ ] **Step 3: 구현**
  - 상세 카드 머리줄: `[🎤 행사 · ]분야라벨들 · D-day`. 필드는 값이 있을 때만, 순서: 접수 마감(마감이 있을 때), 대회일/행사일(`_event_text`가 "-"가 아닐 때), 상금, 장소(location 또는 format 라벨), 주최, 인기. 참여 희망·확정 칸 유지. 푸터 `#{id} · {출처}`.
  - 상금은 `c.prize_text or cl.prize`, 대회일은 `c.event_start or cl.event_date`, 마감은 `effective_deadline` 그대로.
  - 포스터 카드 푸터 `#{id} · /공모전 게시 {id}`, 목록 줄에서 적합도 제거, 정렬 키 `(effective_deadline, id)`.
  - `forum_tag_names`: 상태 다음에 `cl.kind == "event"`면 `EVENT_LABEL`.
  - `kickoff_message`에서 요약 줄 삭제. `publish_manually` 독스트링의 "적합도 기준" 문구 정리.
- [ ] **Step 4: 통과 확인** — 두 테스트 명령 PASS
- [ ] **Step 5: 커밋** `feat: B-plan cards without AI fields, event forum tag`

### Task 4: 수집 범위

**Files:**
- Modify: `contest_radar/collectors/wevity.py`, `config.yaml`
- Test: `tests/collectors/test_wevity.py`

**Interfaces:**
- Produces: `wevity.CATEGORY_IDS = (20, 21, 22)`; `list_url(page: int, cidx: int = 20) -> str` (`?c=find&s=1&gub=1&cidx={cidx}`, 2쪽부터 `&gp={page}`); `detail_url(ix)`는 그대로.

- [ ] **Step 1: 실패하는 테스트** — respx로 cidx 20·21·22의 1쪽에 같은 목록 픽스처(`wevity_list.html`)를 돌려주고 2쪽은 빈 목록: `fetch` 결과의 source_url이 중복 없이 픽스처 항목 수와 같다. `list_url(1, 21)`·`list_url(2, 22)` 문자열 검사. 상세 요청은 전체 합계 15건 이하.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/collectors/test_wevity.py` FAIL
- [ ] **Step 3: 구현** — `fetch`가 `for cidx in CATEGORY_IDS: for page in 1..MAX_LIST_PAGES`로 돌며 `found.setdefault(ix, item)`. config.yaml: `excluded_categories: [모임, 교육, 부트캠프]`, `mention_min_fit` 줄 삭제, wevity 주석을 `cidx=20,21,22`로.
- [ ] **Step 4: 통과 확인** — 두 테스트 명령 PASS
- [ ] **Step 5: 커밋** `feat: collect wevity IT, game/software, science categories; keep dev-event conferences`

### Task 5: 기존 공고 한 번 다시 분류

**Files:**
- Create: `contest_radar/pipeline/reclassify.py`
- Modify: `contest_radar/discord_ui/bot.py`(setup_hook 뒤 첫 준비 때 실행)
- Test: `tests/pipeline/test_reclassify.py`

**Interfaces:**
- Consumes: `RuleClassifier`, `prefilter`, `Repo`
- Produces:
  - `RULES_KEY = "rules_v1"`
  - `async def reclassify_all(repo: Repo, classifier: Classifier, s: Settings) -> list[int]` — 다시 분류한 posted/confirmed 공고 id 목록. 이미 `rules_v1`이 있으면 `[]`.
  - `RadarBot.apply_reclassify() -> None` — `reclassify_all` 후 돌려받은 id마다 `refresh_card`와 `sync_thread_tags`. 예외는 로그만.

- [ ] **Step 1: 실패하는 테스트**

```python
async def test_pending_stored_excluded_are_reclassified(repo, settings, raw): ...
    # pending 1, stored 1, excluded(dev_event 세미나) 1 → 모두 stored, 블랙리스트 제목은 excluded
async def test_posted_keeps_status_and_returns_id(repo, settings, raw): ...
async def test_ai_deadline_kept_when_raw_missing(repo, settings, raw): ...
    # raw.deadline None + 예전 분류 deadline 있음 → 새 분류 deadline 유지, prize/format/event_date도 같음
async def test_runs_once(repo, settings, raw):
    assert await reclassify_all(...) is not None
    assert repo.kv_get("rules_v1") == "1"
    assert await reclassify_all(...) == []
```

- [ ] **Step 2: 실패 확인** — `--ignore=tests/collectors` FAIL
- [ ] **Step 3: 구현** — 대상: `contests_with_status`로 pending_classification·stored·excluded·posted·confirmed. 앞 셋은 `prefilter == "exclude"`면 excluded, 아니면 분류 저장 후 stored. 뒤 둘은 분류만 저장. 옛 분류의 `deadline/event_date/prize/format`은 새 값이 None이고 원본 필드(deadline/event_start/prize_text/location)가 비었을 때만 옮긴다. 끝에 `kv_set(RULES_KEY, "1")`. 봇: `setup_hook` 마지막에 `asyncio.create_task(self._reclassify_when_ready())` — `await self.wait_until_ready()` 후 `apply_reclassify`, run_lock 안에서.
- [ ] **Step 4: 통과 확인** — 두 테스트 명령 PASS
- [ ] **Step 5: 커밋** `feat: one-time rule reclassification of existing contests`

### Task 6: 사이트별 스냅샷과 매핑 문서

**Files:**
- Create: `scripts/snapshot_sources.py`, `docs/sources/README.md`, `docs/sources/<site>.md` ×9, `docs/sources/img/<site>.png`(가능한 사이트)

**Interfaces:**
- `snapshot_sources.py`: Playwright `chromium.launch(channel="msedge")`(headless), 사이트마다 `{url, regions: [(field, css_selector)]}` 정의. 페이지를 연 뒤 각 셀렉터의 첫 요소(목록이면 첫 3개 항목)에 고정 색 테두리와 이름표를 JS로 씌우고 `docs/sources/img/<site>.png`로 저장. 실패한 사이트는 이유를 출력하고 넘어간다.
- 색: 제목 #e74c3c, 마감 #e67e22, 행사일 #f1c40f, 상금 #2ecc71, 주최 #3498db, 분류 #9b59b6, 이미지 #ff6fae, 인기·장소 #95a5a6.

- [ ] **Step 1:** 개발 도구 설치 `.venv/Scripts/python -m pip install playwright` (브라우저 다운로드 없이 설치된 Edge 사용). pyproject `dev` extra에 `playwright` 추가.
- [ ] **Step 2:** 스크립트 작성. 셀렉터는 각 수집기 코드의 것을 그대로 쓴다(공모전코리아 `div.list_style_2 > ul > li`, 위비티 `div.sub-tit`/`div.day`/`div.organ`, itch.io `.jam_stats .number` 등). API 사이트(CTFtime, Devpost, MLH, 링커리어, 씽굿, Dev-Event)는 같은 정보가 보이는 사람용 목록 페이지에서 해당 영역 셀렉터를 정한다.
- [ ] **Step 3:** 실행 `.venv/Scripts/python scripts/snapshot_sources.py` — 만들어진 그림을 열어 색 상자가 해당 영역에 있는지 확인.
- [ ] **Step 4:** 문서 작성 — README 표(사이트, 수집 URL, 방식, 카테고리, 채워지는 필드, 그림 링크). 사이트별 문서: URL, 요청 방식, 필드 ↔ 영역(셀렉터·JSON 키) 표, 분류 규칙(Task 1 기준), 그림이 없으면 사유.
- [ ] **Step 5: 커밋** `docs: per-site collection maps with annotated snapshots`
