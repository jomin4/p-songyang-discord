# 서버 정리(채널 흐름·태그·전체 카드) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 채널을 사용 흐름 순서로 정리하고, 태그를 통일·확장하고, 첫 수집 목록 전체를 예시 이미지가 있는 카드로 보여 준다.

**Architecture:** 태그 규칙은 `models.py` 상수와 `cards.forum_tag_names`(공고 상태에서 계산)로 모은다. 예시 이미지는 패키지 안 PNG를 메시지에 첨부하고 임베드 썸네일을 `attachment://`로 건다. `/설치`는 이름 변경 표(순수 함수로 계획) → 생성 → 이동·권한 → 태그 재작성 → 안내글 순으로 멱등 실행한다. 새 운영자 명령 `/공모전 목록`(API 없이 재게시)과 `/정리`(삭제 후보 + 버튼)를 더한다.

**Tech Stack:** Python 3.12, discord.py 2.6+, sqlite3, pytest. Pillow는 예시 이미지 생성 스크립트에서만(런타임 의존성 아님).

**Spec:** `docs/superpowers/specs/2026-12-07-server-reorg-design.md`

## Global Constraints

- 사용자에게 보이는 문구는 한국어.
- 채널·카테고리·역할·태그는 **절대 자동 삭제하지 않는다.** 삭제는 `/정리`의 버튼을 운영자가 눌렀을 때만.
- 모든 채널·카테고리·역할 조회는 kv의 ID 기준(`ch:`, `cat:`, `role:`, `forumtag:` + **새 이름**). 이름 변경 후 옛 키는 지운다.
- `/설치`는 멱등: 두 번째 실행은 아무것도 바꾸지 않는다.
- 첫 수집 목록·재게시 목록은 멘션 없음(`allowed_mentions` none). `/공모전 목록`은 분류 API를 부르지 않는다.
- 임베드: 메시지당 10장, 합계 6000자. 첨부 파일은 메시지당 서로 다른 예시 이미지만(최대 6개).
- 포럼 태그는 스레드당 최대 5개, 서버 전체 20개 이하. 태그 이름은 텍스트만, 아이콘은 `ForumTag.emoji`.
- 새 이름(정확히 이 문자열):
  - 카테고리: `① 시작하기`, `② 공모전 찾기`, `③ 참가·진행`, `④ 지난 프로젝트`, `💬 라운지`, `🔒 운영`
  - 채널: `안내`, `공지`, `공모전-게시판`(포럼), `알림`, `일정`, `회의록`, `회의실`(음성), `잡담`, `봇-로그`, `제외된-공고`
  - 분야 태그 = 알림 역할: `해커톤`, `보안·CTF`, `게임`, `웹·앱`, `AI·데이터`; 그 밖의 태그: `기타`, `국내`, `해외`, `온라인`, `오프라인`, `마감임박`, `참가확정`
  - 태그 아이콘: 🏆 해커톤, 🛡️ 보안·CTF, 🎮 게임, 🌐 웹·앱, 🤖 AI·데이터, 📦 기타, 🇰🇷 국내, 🌏 해외, 💻 온라인, 📍 오프라인, ⏰ 마감임박, ✅ 참가확정

## Review Focus

1. `/설치`를 두 번 실행: 두 번째 계획이 비어 있다 → Task 3 `test_plan_renames_idempotent`
2. 사용자가 `#알림`을 이미 손으로 만든 서버: `새-공고-알림`을 바꾸지 않고 새 것을 기록 → Task 3 `test_rename_skipped_when_target_exists`
3. 분류 태그가 없는 공고: `기타` 태그와 `etc.png` 예시 이미지 → Task 1·2 테스트
4. 분야가 바뀐 뒤 카드 편집: 맞는 예시 이미지가 `attachments`로 다시 붙음 → Task 1 `test_refresh_card_reattaches_placeholder`
5. 태그가 6개 이상 나오는 공고(상태+분야2+방식+지역): 지역이 빠지고 5개 → Task 2 `test_forum_tags_cap_drops_region`

---

### Task 1: 태그 규칙 통일과 상태 태그 계산

**Files:**
- Modify: `contest_radar/models.py`, `contest_radar/discord_ui/cards.py` (`forum_tag_names`), `contest_radar/discord_ui/projects.py` (`project_channel_name`), `contest_radar/discord_ui/bot.py` (`post_contest`의 `forum_tag_names` 호출)
- Test: `tests/test_models.py`, `tests/discord_ui/test_cards.py`, `tests/discord_ui/test_projects.py`

**Interfaces:**
- Produces (models.py):
  - `TAG_ROLE` 값이 `TAG_LABELS`와 같아진다(해커톤/보안·CTF/게임/웹·앱/AI·데이터).
  - `TAG_SLUG: dict[Tag, str] = {해커톤, 보안, 게임, 웹앱, ai}` — 프로젝트 채널 이름 전용(지금 이름 규칙 유지).
  - `ETC_LABEL = "기타"`, `FORMAT_TAG_LABELS = {"online": "온라인", "offline": "오프라인"}`, `SOON_LABEL = "마감임박"`, `CONFIRMED_LABEL = "참가확정"`, `SOON_DAYS = 3`.
  - `FORUM_TAG_EMOJI: dict[str, str]` — Global Constraints의 12개 이름 → 아이콘.
  - `ALL_FORUM_TAGS: tuple[str, ...]` — 분야 5 + 기타 + 국내·해외 + 온라인·오프라인 + 마감임박·참가확정(12개).
- Produces (cards.py): `forum_tag_names(c: Contest, today: date) -> list[str]` — 순서: 상태(`c.status == "confirmed"`면 참가확정; 그 밖에 `posted`이고 마감까지 0~`SOON_DAYS`일이면 마감임박) → 분야(없으면 기타) → 방식(분류 `format`이 online/offline일 때만) → 지역. 앞에서 5개.

- [ ] **Step 1: 실패하는 테스트**
  - `test_tag_role_matches_labels`: `TAG_ROLE == TAG_LABELS`(값), `len(ALL_FORUM_TAGS) == 12`, 모든 이름에 `FORUM_TAG_EMOJI` 있음.
  - `test_forum_tags_order`: 분야 [해커톤], format online, region domestic, posted, 마감 D-2 → `["마감임박", "해커톤", "온라인", "국내"]`.
  - `test_forum_tags_no_classification_is_etc`: 분류 None → `["기타", "국내"]`.
  - `test_forum_tags_hybrid_has_no_format`.
  - `test_forum_tags_cap_drops_region`: confirmed + 분야 3개 + offline + overseas → 5개, `"해외"` 없음, 첫 값 `"참가확정"`.
  - `test_project_channel_name_uses_slug`: 보안 태그 → 이름에 `보안`(·CTF 없음) — 기존 테스트 기대값 유지.
- [ ] **Step 2:** `pytest tests/test_models.py tests/discord_ui/test_cards.py tests/discord_ui/test_projects.py -q` → 새 테스트 FAIL
- [ ] **Step 3:** 구현. `post_contest`는 `forum_tag_names(c, today_kst())`.
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: unified forum tag names with status, format and etc tags`

### Task 2: 예시 이미지와 전체 카드 목록

**Files:**
- Create: `scripts/make_placeholders.py`, `contest_radar/assets/__init__.py`(빈 파일), `contest_radar/assets/placeholders/{hackathon,security,game,webapp,ai,etc}.png`
- Modify: `contest_radar/discord_ui/cards.py`, `contest_radar/discord_ui/bot.py` (`_post_backlog`, `post_contest`), `contest_radar/discord_ui/views.py` (`refresh_card`), `contest_radar/discord_ui/projects.py` (`edit_card`), `contest_radar/discord_ui/jobs.py` (`_update_card`), `pyproject.toml`(패키지 데이터에 PNG 포함)
- Test: `tests/discord_ui/test_cards.py`, `tests/discord_ui/test_bot_publish.py`, `tests/discord_ui/test_updates.py`(편집 경로), 새 `tests/discord_ui/test_placeholders.py`

**Interfaces:**
- Consumes: Task 1의 `Tag`, `TAG_COLOR`, `TAG_LABELS`, `ETC_LABEL`.
- Produces (cards.py):
  - `PLACEHOLDER_DIR: Path` (패키지 기준 `assets/placeholders`)
  - `placeholder_name(c: Contest) -> str | None` — `c.image_url`이 있으면 None, 아니면 첫 분야 `f"{tag.value}.png"` 또는 `"etc.png"`.
  - `placeholder_file(name: str) -> discord.File` (호출마다 새 객체; File은 한 번만 보낼 수 있음)
  - `build_poster_card`/`build_contest_embed`: 이미지 없으면 `set_thumbnail(url=f"attachment://{name}")`.
  - `BacklogPost(content, embeds, fallback=None, files: tuple[str, ...] = ())` — 그 글 카드들이 쓰는 예시 이미지 이름(중복 없음, 등장 순서).
  - `build_backlog_posts`: **모든** 공고를 카드로(텍스트 꼬리 없음, `CARD_LIMIT` 제거). 나머지 규칙(10장·6000자·대체 텍스트) 유지.
- Produces (projects.py): `edit_card(thread_id, message_id, *, embed, view, attachments: list[discord.File] | None = None)` — None이면 첨부 유지.
- bot/views/jobs: 게시·편집 때 `placeholder_name`이 있으면 `placeholder_file`을 `files=`/`file=`/`attachments=[...]`로 함께 보낸다. 대체 텍스트 재시도는 파일 없이.

예시 이미지: 256×256 PNG, 바탕 `TAG_COLOR`(기타 `0x95A5A6`), 가운데 흰색 분야 이름(한글, 굵게, 1~2줄), 위쪽에 흰색 단순 도형 하나(분야별 자유). 스크립트: `python scripts/make_placeholders.py --font C:/Windows/Fonts/malgunbd.ttf` (Pillow 필요, docstring에 `pip install pillow` 안내). 생성한 PNG를 커밋한다.

- [ ] **Step 1: 실패하는 테스트**
  - `test_placeholder_assets_exist`: 6개 파일 존재, PNG 시그니처, IHDR 폭·높이 256(struct로 읽기, Pillow 없이).
  - `test_poster_card_placeholder_thumbnail`: image_url None, 태그 [게임] → thumbnail url `attachment://game.png`; 태그 없음 → `attachment://etc.png`; image_url 있으면 그 URL.
  - `test_backlog_posts_all_cards`: 25개 → 임베드 총 25장, 텍스트만 있는 글 없음, 각 글 `files`는 그 글 카드의 예시 이미지 이름 집합과 같음.
  - 기존 `test_backlog_posts_counts`/꼬리 텍스트 테스트를 새 규칙으로 갱신.
  - `test_post_backlog_attaches_placeholders` (FakeBot): create_thread/send에 `files` 이름이 글의 `files`와 같음, mentions none.
  - `test_refresh_card_reattaches_placeholder`: 이미지 없는 공고 → `message.edit`에 `attachments` 한 개(이름 `<tag>.png`); 이미지 있는 공고 → `attachments` 인자 없음.
- [ ] **Step 2:** `pytest tests/discord_ui -q` → 새 테스트 FAIL
- [ ] **Step 3:** 이미지 생성(스크립트 실행)과 구현
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: placeholder images and all-card backlog list`

### Task 3: 서버 구조 이전(`/설치`)

**Files:**
- Modify: `contest_radar/discord_ui/setup_cmd.py`, `contest_radar/db.py` (`kv_delete`), `contest_radar/discord_ui/bot.py` (`CH_ALERT = "알림"`, `FORUM_NAME` 사용처), `contest_radar/discord_ui/jobs.py` (`CH_REMIND = CH_DIGEST = "알림"`), `contest_radar/discord_ui/projects.py` (`CAT_ACTIVE = "③ 참가·진행"`), `contest_radar/discord_ui/project_cmds.py` (`CAT_ARCHIVE = "④ 지난 프로젝트"`)
- Test: `tests/discord_ui/test_setup_plan.py`, `tests/test_db.py`

**Interfaces:**
- Consumes: Task 1의 `TAG_ROLE`, `ALL_FORUM_TAGS`, `FORUM_TAG_EMOJI`.
- Produces (setup_cmd.py):
  - `FORUM_NAME = "공모전-게시판"`.
  - `ChannelSpec(name, kind="text", readonly=False)`, `CategorySpec(name, channels=(), private=False)`.
  - `SERVER_LAYOUT`: 카테고리 순서와 채널은 Global Constraints 그대로 — ① 시작하기(안내 readonly, 공지 readonly), ② 공모전 찾기(공모전-게시판 forum, 알림), ③ 참가·진행(일정, 회의록, 회의실 voice), ④ 지난 프로젝트, 💬 라운지(잡담), 🔒 운영 private(봇-로그, 제외된-공고). `forum_tags = ALL_FORUM_TAGS`, `roles = (운영자, *TAG_ROLE.values())`.
  - `Rename(kind: ActionKind, old: str, new: str)`; `RENAMES`: forum 신규-공모전→공모전-게시판, text 새-공고-알림→알림, text 일반→잡담, category 운영→🔒 운영, category 공모전 레이더→② 공모전 찾기, category 진행 중 프로젝트→③ 참가·진행, category 지난 프로젝트→④ 지난 프로젝트, role 보안→보안·CTF, role 웹앱→웹·앱, role AI→AI·데이터.
  - `plan_renames(existing: set[tuple[ActionKind, str]]) -> list[Rename]` — `(kind, old)`가 있고 `(kind, new)`가 없을 때만. 채널 종류는 정확히(텍스트 `일반`만, 음성 `일반`은 제외).
  - `plan_setup(...)`은 지금처럼 없는 것만 만들되 **역할을 카테고리보다 먼저**.
  - `overwrites_for(spec, guild, operator_role, bot_member) -> dict` — readonly: @everyone `send_messages=False, create_public_threads=False`, 봇 `send_messages=True`; private 카테고리: @everyone `view_channel=False`, 운영자·봇 `view_channel=True, send_messages=True`.
  - `GUIDE_TEXT: str` — ①~④ 흐름과 `/알림설정`, 카드의 참가/불참 버튼, `/공모전 게시 <id>` 안내(한국어, 2000자 이하).
  - `run_setup(guild, repo)` 순서: 이름 변경(+ kv 옛 키 → 새 키 이동, 옛 키 `kv_delete`) → 생성(역할 먼저) → 모든 레이아웃 채널을 자기 카테고리로 이동하고 순서·권한 적용 → 포럼 태그 전체를 한 번의 `forum.edit(available_tags=...)`로 다시 쓰기(기존 태그는 이름으로 찾아 ID 유지·emoji 설정, 없는 것 추가) → `record_ids` → `#안내` 글(kv `msg:안내`; 있으면 edit, NotFound면 새로 올려 pin) → 반환: 바꾼/만든 항목 목록(설치 응답에 개수).
- Produces (db.py): `Repo.kv_delete(key: str) -> None`.

- [ ] **Step 1: 실패하는 테스트**
  - `test_plan_renames_basic`: 옛 이름들만 있는 집합 → RENAMES 전부.
  - `test_plan_renames_idempotent`: 새 이름들만 있는 집합 → `[]`; 이어서 `plan_setup`도 새 레이아웃 전부 있으면 `[]`.
  - `test_rename_skipped_when_target_exists`: `("text","새-공고-알림")`와 `("text","알림")` 둘 다 → 그 줄 없음.
  - `test_voice_general_not_renamed`: `("voice","일반")`만 → `잡담` 변경 없음.
  - `test_layout_names`: 카테고리 이름 순서, 각 채널 위치, `FORUM_NAME`, private/readonly 플래그가 Global Constraints와 같음.
  - `test_plan_setup_roles_first`.
  - `test_overwrites_readonly_and_private`: 가짜 guild/role/member 객체로 dict 키·값 확인.
  - `test_guide_text_korean_and_short`: 2000자 이하, `/알림설정`·`/공모전 게시` 포함.
  - `test_kv_delete` (test_db).
  - 기존 setup 테스트 기대값을 새 이름으로 갱신.
- [ ] **Step 2:** `pytest tests/discord_ui/test_setup_plan.py tests/test_db.py -q` → FAIL
- [ ] **Step 3:** 구현. 이름 상수를 쓰는 다른 모듈(bot/jobs/projects/project_cmds) 갱신.
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: reorganize server layout with idempotent renames and guide post`

### Task 4: 상태 태그 반영

**Files:**
- Modify: `contest_radar/discord_ui/bot.py` (`sync_thread_tags`, 리마인드 예약 작업에서 호출), `contest_radar/discord_ui/jobs.py` (`run_status_tags`), `contest_radar/discord_ui/projects.py` (`ProjectHost`에 `sync_thread_tags`, `confirm_project` 성공 뒤 호출)
- Test: `tests/discord_ui/test_jobs.py`, `tests/discord_ui/test_confirm.py`

**Interfaces:**
- Consumes: Task 1의 `forum_tag_names(c, today)`, `SOON_DAYS`.
- Produces:
  - `RadarBot.sync_thread_tags(contest_id: int) -> None` — 스레드가 있으면 `forum_tag_names`로 `applied_tags`를 다시 설정(보관된 스레드는 `_unarchive` 후). 실패는 로그만.
  - `run_status_tags(bot, today: date) -> None` — 상태 `posted`이고 스레드가 있으며 마감까지 0~`SOON_DAYS`일인 공고마다 `bot.sync_thread_tags(id)`. 한 건 실패가 다른 건을 막지 않는다.
  - `confirm_project`: 확정이 끝나면(이미 끝난 경우 포함) `await bot.sync_thread_tags(contest_id)`를 try/except로(꾸미기 단계, 실패해도 확정 결과는 그대로).
- 기존 리마인드 예약 작업(매일)에서 `run_reminders` 다음에 `run_status_tags`를 호출.

- [ ] **Step 1: 실패하는 테스트**
  - `test_run_status_tags_selects_soon_posted`: D-1 posted(스레드 있음), D-10 posted, D-1 stored, D-1 posted 스레드 없음 → 첫 공고만 sync.
  - `test_run_status_tags_continues_after_failure`.
  - `test_confirm_syncs_tags`: 가짜 host에서 confirm 뒤 `sync_thread_tags(contest_id)` 한 번; sync가 예외여도 confirm은 채널 ID 반환.
- [ ] **Step 2:** 해당 테스트 FAIL
- [ ] **Step 3:** 구현(테스트 가짜 host들에 `sync_thread_tags` 추가)
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: apply deadline-soon and confirmed status tags`

### Task 5: `/공모전 목록`과 `/정리`

**Files:**
- Modify: `contest_radar/discord_ui/bot.py` (`post_backlog_list`, `_post_backlog`가 kv `backlog_thread` 기록), `contest_radar/discord_ui/project_cmds.py` (`make_contest_group`에 `목록`), `contest_radar/discord_ui/setup_cmd.py` (`plan_cleanup`, `make_cleanup_command`), bot `setup_hook`에 `/정리` 등록
- Test: `tests/discord_ui/test_project_cmds.py`, `tests/discord_ui/test_setup_plan.py`, `tests/discord_ui/test_bot_publish.py`

**Interfaces:**
- Consumes: Task 2의 `build_backlog_posts`, Task 3의 레이아웃·`FORUM_NAME`.
- Produces:
  - `RadarBot.post_backlog_list(today: date) -> int` — 지금 `_post_backlog` 본문을 이 메서드로 옮기고 스레드 ID를 kv `backlog_thread`에 기록해 반환. 첫 수집 경로도 이것을 쓴다. 분류기 호출 없음.
  - `/공모전 목록`(운영자만, 기존 운영자 확인 방식): 응답 defer → `post_backlog_list` → "새 목록을 올렸어요: <#thread>" (ephemeral).
  - `CleanupItem(kind: Literal["channel","category","thread"], id: int, label: str)`.
  - `plan_cleanup(channels: list[tuple[int, str, str, int | None]], categories: list[tuple[int, str, int]], threads: list[tuple[int, str]], backlog_thread_id: int | None) -> list[CleanupItem]` — 인자: (id, 종류 text/voice/forum, 이름, 부모 카테고리 id), (id, 이름, 자식 수), 포럼 스레드 (id, 이름). 후보: 채널 이름이 `마감-임박`·`주간-다이제스트`(텍스트), 음성 `일반`; 자식 수 0이고 이름이 새 레이아웃에 없는 카테고리; 이름이 `첫 수집 공고 목록`으로 시작하고 id ≠ `backlog_thread_id`인 스레드. 새 레이아웃 이름·`backlog_thread`는 절대 후보가 아니다.
  - `/정리`(운영자만): 후보를 ephemeral 목록(라벨 한 줄씩)으로 보여 주고 "삭제" 버튼(`discord.ui.Button`, style danger). 누르면 후보를 지운 뒤(포럼 스레드는 활성+보관 모두에서 찾은 것) "N개를 지웠어요" — 후보 없으면 "정리할 것이 없어요." 삭제는 누른 사람이 운영자인지 다시 확인.

- [ ] **Step 1: 실패하는 테스트**
  - `test_plan_cleanup_candidates`: 위 규칙의 포함·제외 사례(새 레이아웃 `알림`·`잡담`·`backlog_thread` 제외, 채널이 남은 옛 카테고리 제외).
  - `test_post_backlog_list_records_thread` (FakeBot): kv `backlog_thread`에 스레드 ID, 분류기 미호출.
  - `test_contest_list_command_requires_operator`: 운영자 아님 → 기존 권한 거절 문구, 게시 안 함.
- [ ] **Step 2:** 해당 테스트 FAIL
- [ ] **Step 3:** 구현
- [ ] **Step 4:** `pytest -q` → 전부 PASS
- [ ] **Step 5:** 커밋 `feat: repost backlog list and confirm-before-delete cleanup command`
- [ ] **Step 6: 수동(컨트롤러+사용자):** 봇 재시작 → `/설치` → `/공모전 목록` → `/정리` 후보 확인 후 사용자 승인으로 삭제 → 화면 확인.
