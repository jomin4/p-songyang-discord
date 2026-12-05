# 공모전 레이더 디스코드 봇 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 국내·해외 IT 공모전/해커톤을 수집·LLM 분류해 디스코드 포럼에 카드로 올리고, 참여 의사 → 운영자 확정 → 일정 등록 → 프로젝트 채널 생성까지 자동화하는 상시 실행 봇.

**Architecture:** 한 개의 Python 프로세스(discord.py 봇)가 APScheduler로 수집 파이프라인을 돌린다. 순수 로직(수집 파싱, 정제, 필터, 분류, 카드/일정/채널 이름 계산)은 `contest_radar/core`·`pipeline`·`collectors`에 두고 단위 테스트한다. 디스코드 API 호출은 `contest_radar/discord_ui`의 얇은 어댑터에만 둔다. 상태는 SQLite 하나에 저장한다.

**Tech Stack:** Python 3.12, discord.py ≥2.4, APScheduler 3.x(AsyncIOScheduler), httpx, selectolax, anthropic SDK, pydantic v2, PyYAML, rapidfuzz, pytest + pytest-asyncio + respx, Docker Compose, Oracle Cloud Always Free ARM(오사카 리전).

**Spec:** `docs/superpowers/specs/2026-12-05-contest-radar-design.md` (실행자는 이 계획과 함께 반드시 읽는다)

## Global Constraints

- 시간대는 전부 `Asia/Seoul`. D-day, 예약 실행, 이벤트 시간 모두 KST 기준.
- 수집 예약: 매일 09:00, 13:00, 18:00, 22:00. 리마인드: 매일 09:05. 주간 다이제스트: 월요일 09:00. 토큰 사용량 보고: 월요일 09:10.
- LLM 모델 ID `claude-haiku-5-5`. 키는 `.env`의 `ANTHROPIC_API_KEY`(운영자 본인 키). LLM 코드 작성 전 `claude-api` 스킬을 읽는다.
- 1차 필터는 **제외만** 한다. 통과한 공고는 전부 LLM을 거친다.
- 역할 멘션은 `fit_score >= 70`인 공고만, 한 번의 실행에서 역할별 메시지 1개로 묶는다.
- 첫 실행: 저장만, 개별 게시·멘션 없음. 마감 7일 이상 남은 것만 적합도순 목록 1개로 게시.
- 리마인드: 참여 희망자 ≥1명이고 미확정인 공고만, 마감 D-7과 D-3에 한 번씩.
- 공모전 하나당 팀 하나. 확정은 `운영자` 역할 보유자만.
- 공고 변경(마감일, 대회일, 상금)은 카드 수정 + 스레드에 변경 내역 댓글, 재멘션 없음.
- 수집: robots.txt 준수, 요청 간 1초 이상 간격, User-Agent `contest-radar-bot/1.0`(개인정보 넣지 않음). 수집처 하나 실패가 다른 수집처를 막지 않는다. 같은 수집처 3회 연속 실패 시 `#봇-로그`에서 운영자 멘션.
- 비밀값(`DISCORD_TOKEN`, `ANTHROPIC_API_KEY`)은 `.env`에만 둔다. `.env`와 `data/`는 커밋하지 않는다.
- 사용자에게 보이는 디스코드 문구는 한국어.
- **Oracle 무료 티어 안에서만 설계한다(사용자 결정).** 인스턴스는 VM.Standard.A1.Flex 1 OCPU / 6GB, 부트 볼륨 50GB 하나만 쓴다(무료 한도는 A1 합계 4 OCPU/24GB, 블록 스토리지 합계 200GB). 로드밸런서, 유료 DB, 추가 블록 볼륨, 예약 IP 외 유료 리소스는 쓰지 않는다. 백업은 같은 VM의 로컬 디렉터리에 7일치만 순환 보관한다. Object Storage를 쓴다면 무료 20GB 안에서만 쓴다. 메모리는 컨테이너 기준 1GB 이하를 목표로 한다(`mem_limit: 1g`).

## Review Focus

1. **연도 없는 날짜, 연말 연도 넘김, "상시/미정"**: `12. 01(월) ~ 01. 15(목)` 같은 표기는 올바른 연도로 파싱되어야 한다(12월에 본 1월은 다음 해). 파싱할 수 없으면 `None`이 되고 예외로 죽지 않는다. → Task 3 테스트
2. **LLM 실패**(API 오류, 레이트 리밋, 스키마에 안 맞는 응답): 공고는 버려지지도, 빈 카드로 게시되지도 않는다. `pending_classification`으로 남아 다음 실행에서 다시 시도한다. → Task 7, 8 테스트
3. **봇 재시작 후 예전 카드 버튼**: 재시작 전에 올린 카드의 버튼도 계속 동작한다. custom_id에서 공고 ID를 파싱하는 동적 persistent 버튼을 쓴다. → Task 10 테스트
4. **디스코드 길이·개수 제한**: 임베드 제목 256, 필드 값 1024, 설명 4096, 전체 6000자. 포럼 글에 붙일 수 있는 태그 최대 5개. 채널 이름 100자. 긴 요약이나 참가 대상은 잘려도 게시는 실패하지 않는다. → Task 9, 12 테스트
5. **권한 없는 확정과 중복 클릭**: 운영자가 아닌 사람이 [확정]을 누르면 본인에게만 보이는 거절 메시지가 뜨고 상태는 그대로다. 참여 희망을 두 번 누르거나 확정을 두 번 처리해도 응답 중복이나 채널 중복 생성이 없다. → Task 11, 12 테스트

---

## File Structure

```
pyproject.toml, config.yaml, .env.example, .gitignore, Dockerfile, docker-compose.yml
deploy/oracle.md                      Oracle 서버 배포 절차
contest_radar/
  __main__.py                         진입점 (python -m contest_radar)
  config.py                           .env + config.yaml 로딩
  models.py                           RawContest, Classification, Contest, Tag
  db.py                               SQLite 스키마와 Repo
  core/dates.py                       한국어/영문 날짜 파싱, dday
  core/text.py                        잘라내기, 정규화, 채널 이름 슬러그
  collectors/base.py                  Collector 프로토콜, HTTP 클라이언트 생성
  collectors/{dev_event,devpost,ctftime,linkareer,wevity,thinkgood,contestkorea,itchio,mlh}.py
  pipeline/prefilter.py               제외 판정
  pipeline/dedupe.py                  중복 키, 중복 찾기
  pipeline/classify.py                Classifier 프로토콜, ClaudeClassifier
  pipeline/runner.py                  수집→정제→필터→분류 오케스트레이션
  discord_ui/cards.py                 임베드, 백로그 목록, 멘션 묶음 (순수 함수)
  discord_ui/schedule.py              EventSpec 계산, #일정 보드 렌더 (순수 함수)
  discord_ui/projects.py              채널 이름, 권한 계산, 킥오프 메시지 (순수 함수)
  discord_ui/bot.py                   봇 클래스, 스케줄러, 게시 어댑터, 로그
  discord_ui/setup_cmd.py             /설치, /알림설정
  discord_ui/views.py                 ContestButton(동적), 역할 선택, 확정 흐름, 모달
  discord_ui/project_cmds.py          /팀 추가·제외, /프로젝트 종료, /공모전 게시
  discord_ui/jobs.py                  리마인드, 다이제스트, 변경 반영, 사용량 보고
tests/ (위 구조를 따라감), tests/fixtures/ (수집처 실제 응답 샘플)
```

---

### Task 1: 프로젝트 뼈대, 설정, 모델

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `config.yaml`, `contest_radar/__init__.py`, `contest_radar/config.py`, `contest_radar/models.py`
- Test: `tests/test_config.py`, `tests/test_models.py`

**Interfaces:**
- Produces:
  - `Tag(StrEnum)`: `HACKATHON="hackathon"`, `SECURITY="security"`, `GAME="game"`, `WEBAPP="webapp"`, `AI="ai"`; `TAG_LABELS: dict[Tag,str]` = 해커톤 / 보안·CTF / 게임 / 웹·앱 / AI·데이터; `TAG_ROLE: dict[Tag,str]` = 해커톤 / 보안 / 게임 / 웹앱 / AI; `TAG_COLOR: dict[Tag,int]`
  - `Region = Literal["domestic","overseas"]`, 라벨 국내/해외
  - `@dataclass RawContest(source:str, source_url:str, title:str, organizer:str|None, region:Region, category_hint:str|None, deadline:date|None, event_start:date|None, event_end:date|None, prize_text:str|None, description:str)`
  - `class Classification(BaseModel)`: `is_it:bool, tags:list[Tag], summary:list[str]` (최대 3), `deadline:date|None, event_date:date|None, submission_date:date|None, prize:str|None, team_size:str|None, eligibility:str|None, format:Literal["online","offline","hybrid"]|None, fit_score:int` (0–100), `reason:str`
  - `ContestStatus = Literal["pending_classification","excluded","stored","posted","confirmed","closed"]`
  - `@dataclass Contest` = RawContest 필드 + `id:int, classification:Classification|None, status:ContestStatus, forum_thread_id:int|None, card_message_id:int|None, dedupe_key:str, created_at:datetime`
  - `Settings` (pydantic): `discord_token, anthropic_api_key, guild_id:int, db_path:Path="data/radar.db"`, `sources:dict[str,bool]`, `blacklist:list[str]`, `whitelist:list[str]`, `excluded_categories:list[str]`, `dedupe_threshold:int=90`, `mention_min_fit:int=70`, `backlog_min_days:int=7`, `ctftime_window_days:int=30`; `load_settings(env_path:Path, yaml_path:Path) -> Settings`

- [ ] **Step 1:** `git init`. `.gitignore`에 `.env`, `data/`, `__pycache__/`, `.venv/`를 넣는다. `pyproject.toml`에 Tech Stack 의존성과 `[tool.pytest.ini_options] asyncio_mode="auto"`를 넣는다. `.env.example`에 `DISCORD_TOKEN=`, `ANTHROPIC_API_KEY=`, `GUILD_ID=`를 넣는다. `config.yaml`에 수집처 9개(on/off), 키워드 목록(Task 4 값), 임계값을 넣는다.
- [ ] **Step 2: 실패하는 테스트 작성**

```python
def test_load_settings(tmp_path):
    (tmp_path/".env").write_text("DISCORD_TOKEN=t\nANTHROPIC_API_KEY=k\nGUILD_ID=1\n")
    (tmp_path/"c.yaml").write_text("sources: {devpost: true, wevity: false}\nblacklist: [포스터]\nwhitelist: [해커톤]\nexcluded_categories: []\n")
    s = load_settings(tmp_path/".env", tmp_path/"c.yaml")
    assert s.guild_id == 1 and s.sources["wevity"] is False
    assert s.mention_min_fit == 70 and s.backlog_min_days == 7

def test_classification_clamps():
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=["a"]*4, fit_score=50, reason="")
    with pytest.raises(ValidationError):
        Classification(is_it=True, tags=[], summary=[], fit_score=101, reason="")
```

- [ ] **Step 3:** `python -m pytest tests/test_config.py tests/test_models.py -v` → FAIL (모듈 없음)
- [ ] **Step 4:** `config.py`, `models.py` 구현. 이 단계에서는 `fit_score`를 `Field(ge=0, le=100)`, `summary`를 `max_length=3`으로 둔다.
- [ ] **Step 5:** 같은 명령 → PASS
- [ ] **Step 6:** 커밋 `chore: scaffold project, settings and models`

---

### Task 2: SQLite 저장소

**Files:**
- Create: `contest_radar/db.py`, `tests/conftest.py`
- Test: `tests/test_db.py`

`tests/conftest.py` 공용 픽스처. 이후 모든 Task가 사용한다:
- `settings`: 기본값 Settings
- `raw`: 해커톤 RawContest 하나(deadline 2026-12-17)
- `repo`: `Repo(":memory:")` + `init_schema()`
- `contest`: `raw`로 만든 Contest(id=1, 분류 있음, tags=[SECURITY], fit_score=80)
- `with_cls(contest, **fields) -> Contest`: 분류 필드만 바꾼 복사본을 돌려주는 헬퍼
- `fixture_text(name)`, `fixture_json(name)`: `tests/fixtures`의 파일을 읽는다
- `posted_id`, `confirmed_id`, `contest_id`, `posted_id_deadline_in_7_days`: repo에 해당 상태로 넣은 공고의 ID

**Interfaces:**
- Consumes: Task 1 모델
- Produces: `class Repo(path:Path|str)`. `":memory:"`도 지원한다. 메서드:
  - `init_schema() -> None`. 테이블: `contests`, `responses(contest_id,user_id,choice,role,updated_at, PK(contest_id,user_id))`, `projects(contest_id PK, channel_id, member_ids JSON, event_ids JSON, dates JSON, result, retrospective, archived_at)`, `fetch_logs`, `kv(key PK, value)`, `reminders_sent(contest_id, kind, PK both)`, `llm_usage(ran_at, input_tokens, output_tokens)`
  - `insert_contest(raw:RawContest, dedupe_key:str) -> int`
  - `get(contest_id:int) -> Contest`; `find_by_url(url:str) -> Contest|None`; `candidates_by_organizer(organizer:str|None) -> list[Contest]`
  - `update_fields(contest_id:int, **fields) -> None`
  - `set_classification(contest_id:int, c:Classification) -> None`; `set_status(contest_id:int, s:ContestStatus) -> None`; `set_post(contest_id:int, thread_id:int, message_id:int) -> None`
  - `upsert_response(contest_id:int, user_id:int, choice:Literal["join","decline"], role:str|None) -> None`; `responses(contest_id:int) -> list[Response]` (`Response(user_id, choice, role)`)
  - `create_project(contest_id:int, channel_id:int, member_ids:list[int], dates:dict) -> None`; `get_project(contest_id) -> Project|None`; `get_project_by_channel(channel_id) -> Project|None`; `update_project(contest_id, **fields)`
  - `posted_contest_ids() -> list[int]`; `pending_classification() -> list[Contest]`
  - `reminder_candidates(today:date) -> list[tuple[Contest,int]]` (미확정, 참여 희망 ≥1, 마감까지 7일 또는 3일, `reminders_sent`에 없음); `mark_reminder(contest_id, kind:str)`
  - `log_fetch(source, fetched:int, new:int, error:str|None)`; `consecutive_failures(source) -> int`
  - `kv_get(key)->str|None`, `kv_set(key, value)`; `is_first_run() -> bool` (`kv["first_run_done"]`가 없으면 True)
  - `add_llm_usage(input_tokens:int, output_tokens:int)`; `llm_usage_since(dt:datetime) -> tuple[int,int]`

- [ ] **Step 1: 실패하는 테스트 작성** (`tests/test_db.py`, 픽스처 `repo = Repo(":memory:"); repo.init_schema()`)

```python
def test_response_upsert_is_idempotent(repo, raw):
    cid = repo.insert_contest(raw, "k")
    repo.upsert_response(cid, 10, "join", "백엔드")
    repo.upsert_response(cid, 10, "join", "백엔드")
    repo.upsert_response(cid, 10, "decline", None)
    assert [(r.user_id, r.choice) for r in repo.responses(cid)] == [(10, "decline")]

def test_reminder_candidates(repo, raw):
    cid = repo.insert_contest(replace(raw, deadline=date(2026,12,12)), "k")
    repo.set_status(cid, "posted"); repo.upsert_response(cid, 1, "join", None)
    assert [(c.id, d) for c, d in repo.reminder_candidates(date(2026,12,5))] == [(cid, 7)]
    repo.mark_reminder(cid, "d7")
    assert repo.reminder_candidates(date(2026,12,5)) == []

def test_consecutive_failures(repo):
    for e in ["x", None, "x", "x", "x"]: repo.log_fetch("devpost", 0, 0, e)
    assert repo.consecutive_failures("devpost") == 3

def test_first_run_flag(repo):
    assert repo.is_first_run(); repo.kv_set("first_run_done", "1"); assert not repo.is_first_run()
```

- [ ] **Step 2:** `python -m pytest tests/test_db.py -v` → FAIL
- [ ] **Step 3:** `db.py` 구현. 표준 `sqlite3`, `row_factory=sqlite3.Row`, `PRAGMA journal_mode=WAL`. Classification은 JSON 컬럼(`model_dump_json`)에 저장한다.
- [ ] **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: sqlite repository`

---

### Task 3: 날짜·텍스트 유틸, 중복 제거

**Files:**
- Create: `contest_radar/core/dates.py`, `contest_radar/core/text.py`, `contest_radar/pipeline/dedupe.py`
- Test: `tests/core/test_dates.py`, `tests/core/test_text.py`, `tests/pipeline/test_dedupe.py`

**Interfaces:**
- Produces:
  - `parse_kr_range(text:str, today:date) -> tuple[date|None, date|None]`: `"12. 01(월) ~ 12. 15(월)"`, `"2026.12.01 ~ 2026.12.15"`, `"~ 12/15"`, `"상시"`, `"미정"`을 처리한다.
  - `parse_any_date(text:str, today:date) -> date|None`
  - `dday(target:date|None, today:date) -> str`: `"D-12"`, `"D-DAY"`, `"마감"`, `None`이면 `"-"`
  - `today_kst() -> date`, `KST = ZoneInfo("Asia/Seoul")`
  - `truncate(s:str|None, n:int) -> str` (넘치면 끝을 `…`로)
  - `normalize_title(s:str) -> str` (소문자, 괄호·회차·연도·"제N회" 제거, 공백 정리)
  - `dedupe_key(title:str, organizer:str|None) -> str`
  - `find_duplicate(repo:Repo, raw:RawContest, threshold:int) -> Contest|None`: URL이 같으면 바로 중복. 아니면 같은 주최의 후보 중 `rapidfuzz.fuzz.token_set_ratio(normalize_title)`가 `>= threshold`인 것. 주최가 None이면 전체 최근 90일 후보와 비교한다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_year_rollover():
    assert parse_kr_range("12. 20(일) ~ 01. 15(목)", date(2026,12,5)) == (date(2026,12,20), date(2027,1,15))
    assert parse_kr_range("01. 03 ~ 01. 20", date(2026,12,5)) == (date(2027,1,3), date(2027,1,20))

def test_unparseable_returns_none():
    assert parse_kr_range("상시 모집", date(2026,12,5)) == (None, None)
    assert parse_any_date("미정", date(2026,12,5)) is None

def test_dday():
    t = date(2026,12,5)
    assert dday(date(2026,12,17), t) == "D-12" and dday(t, t) == "D-DAY"
    assert dday(date(2026,12,1), t) == "마감" and dday(None, t) == "-"

def test_truncate(): assert truncate("가"*2000, 1024) == "가"*1023 + "…"

def test_duplicate_by_title(repo, raw):
    repo.insert_contest(replace(raw, title="제5회 2026 대학생 해킹방어대회", organizer="KISA"), "x")
    dup = replace(raw, title="2026 대학생 해킹방어대회 (예선)", organizer="KISA", source_url="https://other")
    assert find_duplicate(repo, dup, 90) is not None
    assert find_duplicate(repo, replace(dup, title="AI 아이디어 공모전"), 90) is None
```

- [ ] **Step 2:** → FAIL
- [ ] **Step 3:** 구현. 연도가 없는 날짜는 `today` 기준으로 정한다. 그 날짜가 `today`보다 60일 넘게 과거면 다음 해로 본다. 범위의 끝이 시작보다 앞서면 끝을 다음 해로 올린다.
- [ ] **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: date parsing, text utils and dedupe`

---

### Task 4: 1차 필터 (제외 전용)

**Files:**
- Create: `contest_radar/pipeline/prefilter.py`
- Test: `tests/pipeline/test_prefilter.py`

**Interfaces:**
- Produces: `prefilter(raw:RawContest, s:Settings) -> Literal["exclude","pass"]`. 규칙: `category_hint`가 `s.excluded_categories`에 들어 있으면 exclude. 제목+설명에 블랙리스트 단어가 있고 화이트리스트 단어가 없으면 exclude. 나머지는 pass.
- `config.yaml` 기본값:
  - `blacklist`: 포스터, 디자인 공모, 수기, 글쓰기, 에세이, 시 공모, 영상, UCC, 숏폼, 마케팅, 서포터즈, 기자단, 사진, 슬로건, 네이밍, 캐릭터, 웹툰, 캘리그라피, 홍보대사
  - `whitelist`: 해커톤, hackathon, 개발, 프로그래밍, 코딩, SW, 소프트웨어, 앱, 웹, 게임, game jam, 보안, CTF, 해킹, AI, 인공지능, 데이터, 알고리즘, 로봇, 임베디드, 블록체인

- [ ] **Step 1: 실패하는 테스트 작성**

```python
@pytest.mark.parametrize("title,expected", [
    ("2026 환경보호 포스터 공모전", "exclude"),
    ("청소년 수기 공모전", "exclude"),
    ("AI 서비스 홍보 영상 공모전", "pass"),      # 화이트리스트(AI)가 있어 LLM에 맡긴다
    ("글로벌 해커톤 2027", "pass"),
    ("스마트시티 아이디어 공모", "pass"),        # 애매하면 통과
])
def test_prefilter(settings, raw, title, expected):
    assert prefilter(replace(raw, title=title, description=""), settings) == expected
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 (대소문자 무시) · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: exclusion prefilter`

---

### Task 5: 수집기 기반 + Dev-Event

**Files:**
- Create: `contest_radar/collectors/base.py`, `contest_radar/collectors/dev_event.py`, `tests/fixtures/dev_event_readme.md`
- Test: `tests/collectors/test_dev_event.py`

**Interfaces:**
- Produces:
  - `class Collector(Protocol)`: `name: str`; `async def fetch(self, client:httpx.AsyncClient, today:date) -> list[RawContest]`
  - `make_client() -> httpx.AsyncClient` (User-Agent는 Global Constraints 값, timeout 20초, `follow_redirects=True`)
  - `async def polite_get(client, url, **kw) -> httpx.Response`: 같은 호스트에 요청할 때 1초 이상 간격을 둔다.
  - `REGISTRY: dict[str, Callable[[Settings], Collector]]`: 각 수집기 모듈이 등록한다.
  - `DevEventCollector(name="dev_event")`: `https://raw.githubusercontent.com/brave-people/Dev-Event/master/README.md`를 가져와 항목별로 제목, 링크, 분류, 주최, 접수 기간을 파싱한다. `region="domestic"`, `category_hint`는 분류 값(예: "해커톤", "컨퍼런스")이다.

- [ ] **Step 1:** 실제 README를 한 번 내려받아 `tests/fixtures/dev_event_readme.md`로 저장한다. 해커톤 항목이 2개 이상 들어 있는 부분만 남긴다.
- [ ] **Step 2: 실패하는 테스트 작성** (respx로 URL을 모킹하고 픽스처를 반환)

```python
async def test_parses_items(respx_mock, fixture_text):
    respx_mock.get(DEV_EVENT_URL).respond(text=fixture_text("dev_event_readme.md"))
    async with make_client() as c:
        items = await DevEventCollector().fetch(c, date(2026,12,5))
    assert len(items) >= 2
    first = items[0]
    assert first.title and first.source_url.startswith("http") and first.source == "dev_event"
    assert all(i.region == "domestic" for i in items)
    assert any(i.deadline is not None for i in items)
```

- [ ] **Step 3:** → FAIL · **Step 4:** 구현. 날짜는 `parse_kr_range`로 파싱한다. 형식이 깨진 항목 하나는 건너뛰고 경고 로그만 남긴다. · **Step 5:** → PASS
- [ ] **Step 6:** 커밋 `feat: collector base and Dev-Event collector`

---

### Task 6: Devpost, CTFtime 수집기

**Files:**
- Create: `contest_radar/collectors/devpost.py`, `contest_radar/collectors/ctftime.py`, `tests/fixtures/devpost.json`, `tests/fixtures/ctftime.json`
- Test: `tests/collectors/test_devpost.py`, `tests/collectors/test_ctftime.py`

**Interfaces:**
- Consumes: Task 5의 `Collector`, `polite_get`, `REGISTRY`
- Produces:
  - `DevpostCollector(name="devpost")`: `https://devpost.com/api/hackathons?status[]=upcoming&status[]=open&page=N`, 최대 3페이지. 필드 매핑: `title`, `url`, `organization_name`→organizer, `submission_period_dates`→deadline(끝 날짜), `prize_amount`(HTML 태그 제거)→prize_text, `themes[].name`→description. `region="overseas"`, `category_hint="hackathon"`.
  - `CtftimeCollector(name="ctftime")`: `https://ctftime.org/api/v1/events/?limit=100&start=<now>&finish=<now+ctftime_window_days>`. `weight > 0`인 것만 남긴다. `start`→event_start, `finish`→event_end, deadline=event_start, `organizers[0].name`→organizer, `ctftime_url`→source_url. `onsite`이면 description에 장소를 붙인다. `region="overseas"`, `category_hint="ctf"`. 다만 description이나 location에 Korea/한국이 있으면 `"domestic"`.

- [ ] **Step 1:** 두 API의 실제 응답을 한 번 받아 픽스처로 저장한다(각 3~5건).
- [ ] **Step 2: 실패하는 테스트 작성**

```python
async def test_devpost(respx_mock, fixture_json):
    respx_mock.get(url__startswith="https://devpost.com/api/hackathons").respond(json=fixture_json("devpost.json"))
    items = await DevpostCollector().fetch(make_client(), date(2026,12,5))
    assert items and all(i.region == "overseas" and "<" not in (i.prize_text or "") for i in items)

async def test_ctftime_drops_zero_weight(respx_mock, fixture_json, settings):
    data = fixture_json("ctftime.json"); data[0]["weight"] = 0
    respx_mock.get(url__startswith="https://ctftime.org/api").respond(json=data)
    items = await CtftimeCollector(settings).fetch(make_client(), date(2026,12,5))
    assert data[0]["title"] not in [i.title for i in items]
    assert all(i.event_start for i in items)
```

- [ ] **Step 3:** → FAIL · **Step 4:** 구현 · **Step 5:** → PASS
- [ ] **Step 6:** 커밋 `feat: Devpost and CTFtime collectors`

---

### Task 7: LLM 분류기

**Files:**
- Create: `contest_radar/pipeline/classify.py`
- Test: `tests/pipeline/test_classify.py`

**Interfaces:**
- Consumes: `RawContest`, `Classification`, `Repo.add_llm_usage`
- Produces:
  - `class Classifier(Protocol)`: `async def classify(self, raw:RawContest) -> Classification`
  - `class ClassificationError(Exception)`
  - `ClaudeClassifier(client:anthropic.AsyncAnthropic, repo:Repo, model:str="claude-haiku-5-5")`: `record_classification` 도구 하나를 정의하고 `tool_choice`로 강제 호출한다. 도구의 `input_schema`는 `Classification.model_json_schema()`다. 응답을 `Classification.model_validate`로 검증하고, 실패하면 `ClassificationError`를 낸다. API 오류도 `ClassificationError`로 감싼다. `usage`는 `repo.add_llm_usage`로 기록한다.
  - 시스템 프롬프트에 넣는 것: 스펙 3절의 포함/제외 기준, 태그 정의, "애매한 기획서형은 is_it=true에 fit_score를 낮게", 요약은 한국어 3줄 이하, 날짜는 ISO 형식에 연도 추론 기준일(오늘), fit_score 기준(소프트웨어공학과 대학생 3~4인 팀이 개발로 참여할 수 있는가). 세부 문구는 빌더가 정한다.

- [ ] **Step 1: 실패하는 테스트 작성** (anthropic 클라이언트를 가짜 객체로 대체)

```python
async def test_parses_tool_output(repo, raw, fake_anthropic):
    fake_anthropic.reply_tool({"is_it": True, "tags": ["security"], "summary": ["a","b"], "fit_score": 90, "reason": "CTF"}, usage=(1200, 150))
    c = await ClaudeClassifier(fake_anthropic, repo).classify(raw)
    assert c.tags == [Tag.SECURITY] and c.fit_score == 90
    assert repo.llm_usage_since(datetime(2000,1,1)) == (1200, 150)

async def test_invalid_output_raises(repo, raw, fake_anthropic):
    fake_anthropic.reply_tool({"is_it": "maybe"}, usage=(10, 1))
    with pytest.raises(ClassificationError):
        await ClaudeClassifier(fake_anthropic, repo).classify(raw)

async def test_api_error_raises(repo, raw, fake_anthropic):
    fake_anthropic.raise_error(anthropic.RateLimitError)
    with pytest.raises(ClassificationError):
        await ClaudeClassifier(fake_anthropic, repo).classify(raw)
```

- [ ] **Step 2:** → FAIL · **Step 3:** `claude-api` 스킬을 읽은 뒤 구현한다. · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: Claude Haiku classifier`

---

### Task 8: 파이프라인 러너

**Files:**
- Create: `contest_radar/pipeline/runner.py`
- Test: `tests/pipeline/test_runner.py`

**Interfaces:**
- Consumes: Task 2–7
- Produces:
  - `@dataclass RunResult(first_run:bool, new_posts:list[int], excluded:list[int], updated:list[tuple[int, dict[str, tuple[Any, Any]]]], errors:dict[str,str], failing_sources:list[str])`. `updated`의 dict는 `{"deadline": (old, new)}` 형태다. `failing_sources`는 3회 연속 실패한 수집처다.
  - `async def run_collection(repo:Repo, collectors:list[Collector], classifier:Classifier, s:Settings, today:date) -> RunResult`
  - 순서:
    1. 수집기를 하나씩 실행한다. 예외가 나면 `errors`에 넣고 `log_fetch`한다.
    2. 수집된 공고마다 `find_duplicate`를 실행한다. 중복이면 deadline, event_start, prize_text를 비교해 달라진 값을 `update_fields`하고 `updated`에 넣는다(상태가 posted나 confirmed일 때만 넣는다). 중복이 아니면 `insert_contest`로 넣는다(`pending_classification`).
    3. 새 공고에 `prefilter`를 적용해 exclude면 `excluded` 상태로 바꾼다.
    4. `repo.pending_classification()` 전체를 분류한다. 이전 실행에서 실패한 것도 다시 시도한다. 성공하고 `is_it`이면, 첫 실행이면 `stored`, 아니면 `new_posts`에 넣는다(상태 변경은 게시 어댑터가 `posted`로 한다). `is_it=False`면 `excluded`. `ClassificationError`가 나면 `pending_classification` 상태로 둔다.
    5. 첫 실행이었다면 마지막에 `kv_set("first_run_done","1")`.

- [ ] **Step 1: 실패하는 테스트 작성** (가짜 수집기와 가짜 분류기 사용)

```python
async def test_failed_classification_retried(repo, settings, raw):
    cls = FakeClassifier(fail_first=True)
    repo.kv_set("first_run_done", "1")
    r1 = await run_collection(repo, [FakeCollector([raw])], cls, settings, date(2026,12,5))
    assert r1.new_posts == [] and repo.pending_classification()
    r2 = await run_collection(repo, [FakeCollector([])], cls, settings, date(2026,12,5))
    assert len(r2.new_posts) == 1

async def test_first_run_stores_without_posting(repo, settings, raw):
    r = await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, date(2026,12,5))
    assert r.first_run and r.new_posts == [] and not repo.is_first_run()

async def test_collector_failure_isolated(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    r = await run_collection(repo, [BrokenCollector("wevity"), FakeCollector([raw])], FakeClassifier(), settings, date(2026,12,5))
    assert "wevity" in r.errors and len(r.new_posts) == 1

async def test_deadline_change_reported(repo, settings, raw):
    repo.kv_set("first_run_done", "1")
    await run_collection(repo, [FakeCollector([raw])], FakeClassifier(), settings, date(2026,12,5))
    repo.set_status(1, "posted")
    r = await run_collection(repo, [FakeCollector([replace(raw, deadline=date(2026,12,24))])], FakeClassifier(), settings, date(2026,12,5))
    assert r.updated == [(1, {"deadline": (raw.deadline, date(2026,12,24))})]
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: collection pipeline runner`

---

### Task 9: 카드·목록·멘션 렌더링 (순수 함수)

**Files:**
- Create: `contest_radar/discord_ui/cards.py`
- Test: `tests/discord_ui/test_cards.py`

**Interfaces:**
- Consumes: `Contest`, `Response`, `dday`, `truncate`, `TAG_*`
- Produces:
  - `build_contest_embed(c:Contest, responses:list[Response], today:date, project_channel_id:int|None=None) -> discord.Embed`. 스펙 6절 템플릿을 따른다.
    - author: `"{수집처} · {국내/해외}"`
    - title(링크 포함)
    - description: 태그 라벨, D-day, AI 요약(줄바꿈)
    - 인라인 필드 6개: 접수 마감, 대회일, 총 상금, 팀 구성, 참가 대상, 방식
    - footer: `"AI 적합도 {n} · {reason}"`
    - "참여 희망" 필드: `"<@id> (역할)"` 목록, 없으면 `"아직 없음"`
    - 색은 첫 태그의 `TAG_COLOR`
    - 확정 뒤에는 "확정 · <#channel>" 필드를 추가한다.
    - 모든 값은 Review Focus 4의 제한으로 자른다.
  - `forum_tag_names(c:Contest) -> list[str]`: 태그 라벨 + 국내/해외 라벨, 최대 5개
  - `thread_title(c:Contest) -> str`: `"[{D-day}] {title}"`, 최대 100자
  - `build_backlog_message(contests:list[Contest], today:date, min_days:int) -> list[str]`: 마감까지 `min_days`일 이상 남은 것을 fit_score 내림차순으로 `"`#id` [태그] 제목 · 마감 D-n · 적합도 n"` 한 줄씩. 2000자 단위로 나눈다. 맨 위에 `/공모전 게시 <id>` 안내를 붙인다.
  - `build_mention_batches(contests:list[Contest], role_ids:dict[Tag,int], min_fit:int) -> list[str]`: 역할별로 `"<@&role> 새 공고 N건: 제목1, 제목2…"`. min_fit 미만은 제외한다.
  - `build_change_note(changes:dict[str, tuple]) -> str`: 예 `"마감 연장 12.17 → 12.24"`. 라벨은 deadline=마감, event_start=대회일, prize_text=상금. 마감이 늘었으면 "연장", 줄었으면 "변경".

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_embed_limits(contest):
    c = with_cls(contest, summary=["가"*3000], eligibility="나"*3000)
    e = build_contest_embed(c, [], date(2026,12,5))
    assert len(e) <= 6000 and len(e.title) <= 256 and all(len(f.value) <= 1024 for f in e.fields)

def test_embed_shows_responses(contest):
    e = build_contest_embed(contest, [Response(1,"join","보안"), Response(2,"decline",None)], date(2026,12,5))
    joined = next(f for f in e.fields if f.name.startswith("참여 희망"))
    assert "<@1> (보안)" in joined.value and "<@2>" not in joined.value

def test_forum_tags_max_five(contest):
    assert len(forum_tag_names(with_cls(contest, tags=list(Tag)))) == 5

def test_mentions_respect_min_fit(contest):
    hi, lo = with_cls(contest, tags=[Tag.SECURITY], fit_score=80), with_cls(contest, tags=[Tag.SECURITY], fit_score=50)
    out = build_mention_batches([hi, lo], {Tag.SECURITY: 99}, 70)
    assert out == [f"<@&99> 새 공고 1건: {hi.title}"]

def test_backlog_filters_and_sorts(contest):
    a = with_cls(replace(contest, id=1, deadline=date(2026,12,30)), fit_score=60)
    b = with_cls(replace(contest, id=2, deadline=date(2026,12,31)), fit_score=90)
    c = with_cls(replace(contest, id=3, deadline=date(2026,12,8)), fit_score=99)
    text = "\n".join(build_backlog_message([a, b, c], date(2026,12,5), 7))
    assert text.index("`#2`") < text.index("`#1`") and "`#3`" not in text

def test_change_note():
    assert build_change_note({"deadline": (date(2026,12,17), date(2026,12,24))}) == "마감 연장 12.17 → 12.24"
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: contest card and message rendering`

---

### Task 10: 봇 코어, /설치, 게시, 동적 버튼, 예약 수집

**Files:**
- Create: `contest_radar/__main__.py`, `contest_radar/discord_ui/bot.py`, `contest_radar/discord_ui/setup_cmd.py`, `contest_radar/discord_ui/views.py` (버튼 라우팅까지만)
- Test: `tests/discord_ui/test_views_ids.py`, `tests/discord_ui/test_setup_plan.py`

**Interfaces:**
- Consumes: Task 8 `run_collection`, Task 9 렌더러, Task 2 `Repo`
- Produces:
  - `parse_custom_id(cid:str) -> tuple[int, Literal["join","decline","confirm"]] | None`: 형식은 `contest:{id}:{action}`
  - `class ContestButton(discord.ui.DynamicItem[discord.ui.Button], template=r"contest:(?P<id>\d+):(?P<action>join|decline|confirm)")`: 재시작해도 `bot.add_dynamic_items(ContestButton)` 한 번으로 모든 예전 카드가 동작한다. 처리는 Task 11/12의 `on_join`, `on_decline`, `on_confirm`으로 넘긴다.
  - `contest_view(contest_id:int, locked:bool=False) -> discord.ui.View` (timeout=None)
  - `SERVER_LAYOUT`: 스펙 5절의 카테고리, 채널, 포럼 태그, 역할 목록을 데이터로 정의한다. `plan_setup(existing_names:set[str]) -> list[SetupAction]`은 없는 것만 만들도록 계산한다(멱등).
  - `/설치` (서버 관리자 전용): `plan_setup` 결과를 실행한다. 생성된 ID를 `kv`에 `ch:신규-공모전`, `role:보안`, `forumtag:보안·CTF` 같은 키로 저장한다.
  - `class RadarBot(commands.Bot)`:
    - `setup_hook`: 동적 아이템 등록, 슬래시 명령 길드 동기화, `AsyncIOScheduler(timezone=KST)` 시작
    - `async def post_contest(contest_id:int) -> None`: 포럼에 스레드를 만든다(제목 `thread_title`, 태그 `forum_tag_names`→kv의 태그 ID, 임베드, `contest_view`). 그 뒤 `set_post`, `set_status("posted")`.
    - `async def run_and_publish() -> None`: `run_collection` → 첫 실행이면 백로그 메시지 게시. 아니면 `new_posts`마다 `post_contest` + 멘션 묶음 게시. `excluded`는 `#제외된-공고`에 한 줄씩. `updated`는 Task 15로 넘긴다. 수집 요약과 오류는 `#봇-로그`, `failing_sources`가 있으면 운영자 역할 멘션.
    - `async def log(msg:str) -> None` (`#봇-로그`)
  - `python -m contest_radar` → `load_settings` → `RadarBot.run`. 인텐트는 `guilds`만 쓴다(멤버 선택은 UserSelect가 처리하므로 members 인텐트는 필요 없다).

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_parse_custom_id():
    assert parse_custom_id("contest:42:join") == (42, "join")
    assert parse_custom_id("contest:x:join") is None and parse_custom_id("other") is None

def test_plan_setup_idempotent():
    full = plan_setup(set())
    assert any(a.name == "신규-공모전" and a.kind == "forum" for a in full)
    assert plan_setup({a.name for a in full}) == []
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5: 테스트 서버 수동 확인.** 개인 테스트 디스코드 서버를 만들고 Developer Portal에서 봇을 초대한다. 권한: Manage Channels, Manage Roles, Manage Events, Create Events, Manage Threads, Create Public Threads, Send Messages, Send Messages in Threads, Embed Links, Mention Everyone(역할 멘션용), Pin Messages, Read Message History. 그 뒤 확인할 것:
  - `/설치` 실행 시 스펙 5절 구성이 생기고, 두 번 실행해도 중복이 생기지 않는다.
  - 운영자가 수동 실행 명령(개발용 `/수집 지금`)을 실행하면 첫 실행에는 백로그 목록, 두 번째 실행부터는 개별 카드가 올라온다.
  - 봇을 재시작한 뒤 예전 카드의 버튼을 눌러도 "interaction failed"가 나지 않는다.
- [ ] **Step 6:** 커밋 `feat: bot core, setup command, posting and scheduler`

---

### Task 11: 참여 희망 / 거절

**Files:**
- Modify: `contest_radar/discord_ui/views.py`
- Test: `tests/discord_ui/test_responses.py`

**Interfaces:**
- Consumes: `Repo.upsert_response`, `build_contest_embed`
- Produces:
  - `ROLE_CHOICES = ["프론트엔드","백엔드","보안","기획/디자인","AI","아직 모름"]`
  - `async def on_join(interaction, contest_id)`: 본인에게만 보이는 역할 Select를 띄운다. 선택하면 `upsert_response(join, role)` → 카드 임베드를 다시 그린다 → 본인에게만 `"참여 희망으로 등록했어요 (역할)"`을 보낸다.
  - `async def on_decline(interaction, contest_id)`: 바로 `upsert_response(decline)` → 카드를 다시 그린다 → 본인에게만 확인 메시지.
  - `apply_response(repo, contest_id, user_id, choice, role) -> list[Response]`: 순수 로직. 상태가 `confirmed`/`closed`면 `ResponseLocked` 예외(카드 버튼이 잠겨 있어도 오래된 클라이언트 대비).

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_double_join_single_row(repo, posted_id):
    apply_response(repo, posted_id, 7, "join", "백엔드"); apply_response(repo, posted_id, 7, "join", "보안")
    assert [(r.user_id, r.role) for r in repo.responses(posted_id)] == [(7, "보안")]

def test_locked_after_confirm(repo, posted_id):
    repo.set_status(posted_id, "confirmed")
    with pytest.raises(ResponseLocked): apply_response(repo, posted_id, 7, "join", None)
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 테스트 서버에서 두 계정으로 눌러 본다. 카드 "참여 희망" 필드가 갱신되는지, 의사를 바꿀 수 있는지 확인한다.
- [ ] **Step 6:** 커밋 `feat: join and decline buttons`

---

### Task 12: 운영자 확정 → 일정 등록 → 프로젝트 채널

**Files:**
- Create: `contest_radar/discord_ui/schedule.py`, `contest_radar/discord_ui/projects.py`
- Modify: `contest_radar/discord_ui/views.py`
- Test: `tests/discord_ui/test_schedule.py`, `tests/discord_ui/test_projects.py`, `tests/discord_ui/test_confirm.py`

**Interfaces:**
- Consumes: Task 2, 3, 9, 11
- Produces:
  - `is_operator(member_role_ids:list[int], operator_role_id:int) -> bool`
  - `@dataclass ProjectDates(deadline:date|None, event_start:date|None, event_end:date|None, submission:date|None, location:str|None)`. `parse_modal_dates(values:dict[str,str], today:date) -> ProjectDates`는 빈 값을 None으로, 형식 `YYYY-MM-DD` 또는 `MM-DD`를 받는다. 잘못된 값이면 `ValueError(필드명)`.
  - `@dataclass EventSpec(name:str, start:datetime, end:datetime, location:str)`; `build_event_specs(title:str, d:ProjectDates, now:datetime) -> list[EventSpec]`
    - 접수 마감: 당일 09:00–23:59 KST, 이름 `"[접수 마감] {title}"`
    - 대회: event_start 09:00 ~ (event_end or event_start) 23:59, 이름 `"[대회] {title}"`
    - 제출일: 당일 09:00–23:59, 이름 `"[제출] {title}"`
    - 값이 None이거나 시작이 `now`보다 과거면 만들지 않는다. location이 None이면 `"온라인"`. 이름은 100자로 자른다.
  - `render_schedule_board(items:list[tuple[date,str,list[int]]], today:date) -> str`: 이번 달과 다음 달의 일정을 날짜순으로 `"12.17 (목) [접수 마감] 제목 — <@1> <@2>"`. 비어 있으면 `"예정된 일정이 없어요"`.
  - `project_channel_name(c:Contest, today:date) -> str`: `"{yy}-{태그역할명}-{짧은이름}"`. 짧은이름은 `slugify_short(title)`(한글·영숫자만, 최대 12자, 공백은 `-`). 전체 소문자, 100자 이하.
  - `channel_overwrites_plan(member_ids:list[int], operator_role_id:int) -> dict[str, list[int] | ...]`: @everyone은 보기 거부, 멤버와 운영자 역할은 보기·쓰기 허용. 어댑터가 `discord.PermissionOverwrite`로 바꾼다.
  - `kickoff_message(c:Contest, d:ProjectDates, member_ids:list[int]) -> str`: 공고 요약, 일정, 역할 분담표(멤버별 Task 11의 희망 역할), 제출물 체크리스트(빈 체크박스 `- [ ] 참가 신청`, `- [ ] 팀 구성 확정`, `- [ ] 최종 제출`).
  - `PROJECT_THREADS = ["아이디어", "기술 스택", "회의록"]`
  - `async def on_confirm(interaction, contest_id)` 흐름:
    1. `is_operator`가 아니면 본인에게만 `"확정은 운영자만 할 수 있어요"`를 보내고 끝낸다.
    2. 이미 `confirmed`면 본인에게만 기존 채널 링크를 보내고 끝낸다(멱등).
    3. 본인에게만 보이는 메시지로 UserSelect(최대 4명, 기본값은 참여 희망자)와 [다음] 버튼을 띄운다.
    4. [다음]을 누르면 모달이 뜬다. 입력 5칸: 접수 마감, 대회 시작, 대회 종료, 제출일, 장소/URL. 기본값은 분류 결과다.
    5. 모달을 제출하면 `confirm_project(...)`를 실행한다.
  - `async def confirm_project(bot, contest_id, member_ids, dates) -> int` (channel_id): 순서와 멱등성 요구사항은 아래와 같다.
    1. DB에서 `get_project`가 있으면 그 채널 ID를 반환한다.
    2. 채널을 만들고 권한을 준다 → `create_project` → 킥오프 메시지를 보내고 고정 → 스레드 3개 생성.
    3. 서버 이벤트(external)를 만들고 ID를 저장한다. 이벤트 설명에 팀원 멘션 문자열을 넣는다.
    4. 카드를 다시 그린다(확정 필드, 버튼 잠금) → `set_status("confirmed")` → `#일정` 보드를 갱신한다.
    5. 중간에 실패하면 `#봇-로그`에 기록한다. 다시 실행할 때는 이미 저장된 단계를 건너뛰게 한다(`projects.dates` JSON에 완료 단계 표시).
  - `async def refresh_schedule_board(bot) -> None`: 확정된 프로젝트들의 날짜와 멤버로 보드를 렌더해, `kv["msg:schedule_board"]` 메시지를 수정한다(없으면 새로 보내고 고정).

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_non_operator_rejected(): assert not is_operator([1, 2], 99) and is_operator([99], 99)

def test_event_specs_skip_past_and_missing():
    now = datetime(2026,12,5,10,tzinfo=KST)
    d = ProjectDates(deadline=date(2026,12,4), event_start=date(2027,1,9), event_end=None, submission=None, location=None)
    specs = build_event_specs("해킹방어대회", d, now)
    assert [s.name for s in specs] == ["[대회] 해킹방어대회"]
    assert specs[0].start == datetime(2027,1,9,9,tzinfo=KST) and specs[0].end == datetime(2027,1,9,23,59,tzinfo=KST)
    assert specs[0].location == "온라인"

def test_modal_dates_invalid():
    with pytest.raises(ValueError, match="대회 시작"):
        parse_modal_dates({"접수 마감": "", "대회 시작": "13-45", "대회 종료": "", "제출일": "", "장소/URL": ""}, date(2026,12,5))

def test_channel_name(contest):
    c = with_cls(replace(contest, title="2026 대학생 사이버보안 해킹방어대회 (예선)"), tags=[Tag.SECURITY])
    name = project_channel_name(c, date(2026,12,5))
    assert name.startswith("26-보안-") and len(name) <= 100 and " " not in name

def test_schedule_board_two_months():
    items = [(date(2026,12,17), "[접수 마감] A", [1]), (date(2027,2,1), "[대회] B", [2])]
    out = render_schedule_board(items, date(2026,12,5))
    assert "12.17 (목) [접수 마감] A — <@1>" in out and "B" not in out

async def test_confirm_project_idempotent(fake_bot, repo, posted_id):
    a = await confirm_project(fake_bot, posted_id, [1, 2], ProjectDates(None, None, None, None, None))
    b = await confirm_project(fake_bot, posted_id, [1, 2], ProjectDates(None, None, None, None, None))
    assert a == b and fake_bot.created_channels == 1
```

(`fake_bot`은 채널 생성, 메시지 전송, 이벤트 생성 호출을 기록하는 테스트용 가짜 객체다. `tests/discord_ui/conftest.py`에 둔다.)

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 테스트 서버에서 확인한다.
  - 운영자가 아닌 계정으로 확정 버튼을 누르면 거절된다.
  - 운영자 계정으로 확정하면 채널이 생기고(팀원과 운영자만 보임), 킥오프 메시지가 고정되며, 스레드 3개가 생긴다.
  - 서버 이벤트가 등록되고 `#일정` 보드가 갱신된다.
  - 카드 버튼이 잠긴다.
- [ ] **Step 6:** 커밋 `feat: operator confirmation, events and project channels`

---

### Task 13: 팀 변경, 프로젝트 종료

**Files:**
- Create: `contest_radar/discord_ui/project_cmds.py`
- Test: `tests/discord_ui/test_project_cmds.py`

**Interfaces:**
- Consumes: `get_project_by_channel`, `update_project`, `channel_overwrites_plan`, `refresh_schedule_board`, `kickoff_message`
- Produces:
  - `/팀 추가 user:@멤버`, `/팀 제외 user:@멤버`: 운영자 전용이고, 프로젝트 채널 안에서만 동작한다. 멤버 목록을 바꾸면 채널 권한, 고정된 킥오프 메시지(역할 분담표), 서버 이벤트 설명, `#일정` 보드를 갱신한다.
  - `change_members(current:list[int], add:int|None, remove:int|None) -> list[int]`: 순수 함수. 중복 없이 바꾸고, 최대 4명을 넘으면 `ValueError("팀은 최대 4명")`.
  - `/프로젝트 종료`: 운영자 전용. 모달로 결과(수상/참가/미제출, 자유 입력)와 한 줄 회고를 받는다 → `update_project(result, retrospective, archived_at)` → 채널을 "지난 프로젝트" 카테고리로 옮긴다 → 공고 `closed` → 카드에 결과를 표시하고 `#일정` 보드를 갱신한다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_change_members():
    assert change_members([1, 2], 3, None) == [1, 2, 3]
    assert change_members([1, 2], 2, None) == [1, 2]
    assert change_members([1, 2], None, 1) == [2]
    with pytest.raises(ValueError): change_members([1, 2, 3, 4], 5, None)
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 테스트 서버에서 확인한다.
  - 팀원을 추가하거나 빼면 그 계정이 채널을 볼 수 있게 되거나 못 보게 된다.
  - 프로젝트를 종료하면 채널이 "지난 프로젝트"로 이동한다.
- [ ] **Step 6:** 커밋 `feat: team edits and project close`

---

### Task 14: 리마인드, 주간 다이제스트

**Files:**
- Create: `contest_radar/discord_ui/jobs.py`
- Modify: `contest_radar/discord_ui/bot.py` (스케줄 등록)
- Test: `tests/discord_ui/test_jobs.py`

**Interfaces:**
- Consumes: `reminder_candidates`, `mark_reminder`, `responses`, `dday`
- Produces:
  - `build_reminder(c:Contest, days:int, joiner_ids:list[int]) -> str`: `"⏰ D-7 · {title} — <@1> <@2> 아직 확정 전이에요. 카드: {thread link}"`
  - `async def run_reminders(bot, today)`: 매일 09:05. 대상마다 `#마감-임박`에 메시지를 보내고 `mark_reminder(id, "d7"|"d3")`.
  - `build_digest(deadlines_this_week:list[Contest], schedule_items:list[tuple[date,str,list[int]]], today:date) -> str`: 이번 주(월~일) 마감인 게시 공고 목록(D-day, 참여 희망 수)과 진행 중 프로젝트 일정. 둘 다 비어 있으면 `"이번 주는 조용하네요"`.
  - `async def run_digest(bot, today)`: 월요일 09:00 `#주간-다이제스트`.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
async def test_reminder_sent_once(fake_bot, repo, posted_id_deadline_in_7_days):
    repo.upsert_response(posted_id_deadline_in_7_days, 1, "join", None)
    await run_reminders(fake_bot, date(2026,12,5)); await run_reminders(fake_bot, date(2026,12,5))
    assert len(fake_bot.sent["마감-임박"]) == 1 and "<@1>" in fake_bot.sent["마감-임박"][0]

async def test_no_reminder_without_joiners(fake_bot, repo, posted_id_deadline_in_7_days):
    await run_reminders(fake_bot, date(2026,12,5))
    assert fake_bot.sent.get("마감-임박", []) == []

def test_digest_week_window(contest):
    mon = date(2026,12,7)
    inside = replace(contest, id=1, deadline=date(2026,12,13)); outside = replace(contest, id=2, deadline=date(2026,12,14))
    out = build_digest([inside, outside], [], mon)
    assert inside.title in out and outside.title not in out
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현 · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: deadline reminders and weekly digest`

---

### Task 15: 공고 변경 반영, /공모전 게시, /알림설정, 사용량 보고

**Files:**
- Modify: `contest_radar/discord_ui/jobs.py`, `contest_radar/discord_ui/project_cmds.py`, `contest_radar/discord_ui/setup_cmd.py`, `contest_radar/discord_ui/bot.py`
- Test: `tests/discord_ui/test_updates.py`

**Interfaces:**
- Consumes: `RunResult.updated`, `build_change_note`, `build_event_specs`, `post_contest`
- Produces:
  - `async def apply_updates(bot, updated:list[tuple[int,dict]])`: 카드 임베드와 스레드 제목(D-day)을 수정하고, 스레드에 `build_change_note` 댓글을 단다(멘션 없음, `allowed_mentions=none`). 공고가 `confirmed`이고 deadline이나 event_start가 바뀌었으면 해당 서버 이벤트 시간을 고친다. 변경된 값은 `projects.dates`에도 반영하고 `#일정` 보드를 갱신한다.
  - `/공모전 게시 id:<int>`: 운영자 전용. `stored` 상태만 게시할 수 있다(다른 상태면 이유를 본인에게만 알린다). 멘션 규칙은 정상 게시와 같다.
  - `/알림설정`: 본인에게만 보이는 다중 Select(해커톤, 보안, 게임, 웹앱, AI). 선택한 역할은 부여하고, 선택을 해제한 역할은 회수한다.
  - `build_usage_report(input_tokens:int, output_tokens:int) -> str`: `"지난 7일 LLM 사용량: 입력 N / 출력 M 토큰"`. 요금 계산은 하지 않는다(단가가 바뀔 수 있으므로).
  - `async def run_usage_report(bot, now)`: 월요일 09:10 `#봇-로그`.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
async def test_update_comment_without_mentions(fake_bot, repo, posted_id):
    await apply_updates(fake_bot, [(posted_id, {"deadline": (date(2026,12,17), date(2026,12,24))})])
    msg = fake_bot.thread_messages[posted_id][-1]
    assert msg.content == "마감 연장 12.17 → 12.24" and msg.allowed_mentions_none

async def test_confirmed_update_moves_event(fake_bot, repo, confirmed_id):
    await apply_updates(fake_bot, [(confirmed_id, {"deadline": (date(2026,12,17), date(2026,12,24))})])
    assert fake_bot.edited_events[-1].start.date() == date(2026,12,24)

def test_post_command_only_stored(repo, contest_id):
    repo.set_status(contest_id, "posted")
    assert can_post_manually(repo.get(contest_id)) == (False, "이미 게시된 공고예요")
```

- [ ] **Step 2:** → FAIL · **Step 3:** 구현(`can_post_manually(c:Contest) -> tuple[bool, str|None]` 포함) · **Step 4:** → PASS
- [ ] **Step 5:** 커밋 `feat: contest updates, manual post, alert roles and usage report`

---

### Task 16: 우선순위 2 수집처

**Files:**
- Create: `contest_radar/collectors/{linkareer,wevity,thinkgood,contestkorea,itchio,mlh}.py`, 각 픽스처
- Test: `tests/collectors/test_<name>.py` (수집처마다 1개)

**Interfaces:**
- Consumes: Task 5 `Collector`, `polite_get`, `REGISTRY`
- Produces: 수집처마다 Collector 하나. `category_hint`는 사이트의 분류명을 그대로 넣는다(제외 판단은 prefilter의 `excluded_categories`가 한다).
  - linkareer: 브라우저 개발자 도구로 목록 페이지가 부르는 GraphQL 쿼리를 확인해 그대로 호출한다. 공모전 카테고리 중 IT·SW와 과학·공학만. `region="domestic"`.
  - wevity: `https://www.wevity.com/?c=find&s=1&gub=1&cidx=20` (웹/모바일/IT) 목록 1~2페이지 + 상세 페이지의 접수 기간과 주최.
  - thinkgood(씽굿), contestkorea: IT·과학/공학 카테고리 목록. 실제 URL은 구현하면서 확인해 config.yaml 주석에 남긴다.
  - itchio: `https://itch.io/jams/upcoming`, 게임잼. `category_hint="game jam"`, `region="overseas"`.
  - mlh: 올해 시즌 이벤트 페이지. `category_hint="hackathon"`, `region="overseas"`.
- 수집처마다 robots.txt를 먼저 확인한다. 목록 경로가 금지되어 있으면 그 수집기는 만들지 않고 `config.yaml`에서 `false`로 두며, 이유를 주석으로 남긴다.

- [ ] **Step 1:** 수집처마다 실제 응답을 픽스처로 저장한다.
- [ ] **Step 2:** 수집처마다 실패하는 테스트를 작성한다. Task 6과 같은 형태로 다음을 검증한다:
  - 결과가 1건 이상이다.
  - `title`, `source_url`, `source`가 비어 있지 않다.
  - `region`이 올바르다.
  - 날짜 필드가 하나라도 파싱된다.
- [ ] **Step 3:** → FAIL · **Step 4:** 구현 · **Step 5:** → PASS
- [ ] **Step 6:** 수집처 하나마다 커밋한다. 예: `feat: wevity collector`

---

### Task 17: Docker 배포, Oracle 서버 가이드

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `deploy/oracle.md`, `README.md`

**Interfaces:**
- Produces:
  - `Dockerfile`: `python:3.12-slim`(멀티 아키텍처 이미지라 서버 ARM에서 그대로 빌드된다). `pip install .`, `CMD ["python","-m","contest_radar"]`, `TZ=Asia/Seoul`.
  - `docker-compose.yml`: 서비스 `radar`, `env_file: .env`, 볼륨 `./data:/app/data`, `./config.yaml:/app/config.yaml:ro`, `restart: unless-stopped`, `mem_limit: 1g`, 로그 로테이션(`max-size: 10m`, `max-file: 3`). 봇은 밖으로만 연결하므로 열어 둘 포트가 없다.
  - `deploy/oracle.md`에 담을 절차:
    1. 오사카 리전, Ampere A1 Flex(1 OCPU / 6GB면 충분), Ubuntu 24.04로 인스턴스를 만든다.
    2. SSH 키를 등록한다. 인바운드는 22번 포트만 연다.
    3. Docker와 compose 플러그인을 설치한다.
    4. 저장소를 clone하고 `.env`를 작성한다.
    5. `docker compose up -d --build`
    6. 업데이트는 `git pull && docker compose up -d --build`
    7. 백업은 `data/radar.db`를 주기적으로 복사한다(cron 예시 포함).
    8. 무료 계정이 사용량이 적은 인스턴스를 회수하지 않도록, 종량제 전환을 권장한다는 메모를 남긴다. 종량제로 전환했다면 Billing에서 예산 알림(월 1 USD)을 만들어, 실수로 유료 리소스가 생기면 바로 알 수 있게 한다.
    9. 무료 한도 점검표: A1 1 OCPU/6GB, 부트 볼륨 50GB, 추가 리소스 없음. 화면에서 "Always Free-eligible" 표시를 확인하는 방법도 적는다.
  - `README.md`: Discord Developer Portal에서 봇 만들기, Task 10의 권한 목록, 초대 URL 만들기, `/설치` 실행 순서, config.yaml 설명.

- [ ] **Step 1:** 로컬에서 `docker compose up --build`로 실행하고, 테스트 서버에서 봇이 온라인이 되는지 확인한다. 로그에 `Logged in as` 줄이 나와야 한다.
- [ ] **Step 2:** `python -m pytest -q`로 전체 테스트를 실행한다 → 모두 PASS.
- [ ] **Step 3:** Oracle 서버에 배포하고 실제 서버에서 `/설치`를 실행한다. 다음 예약 수집 시각에 첫 실행 백로그 목록이 올라오는지 확인한다.
- [ ] **Step 4:** 커밋 `chore: docker deployment and Oracle guide`
