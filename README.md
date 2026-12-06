# 공모전 레이더 (contest-radar)

IT 공모전·해커톤 공고를 여러 사이트에서 모아 디스코드 서버에 올려 주는 봇이다. 중복을 합치고, 관련 없는 공고는 거르고, 팀 프로젝트 채널까지 만들어 준다.

## 1. 디스코드 봇 만들기

1. [Discord Developer Portal](https://discord.com/developers/applications)에서 New Application.
2. Bot 탭에서 토큰을 발급해 `.env`의 `DISCORD_TOKEN`에 넣는다.
3. **특권 인텐트(Privileged Gateway Intents)는 필요 없다.** 봇은 `guilds` 인텐트만 쓴다. 모두 꺼 둔다.
4. 서버 ID(개발자 모드를 켜고 서버 우클릭 > ID 복사)를 `GUILD_ID`에, Anthropic API 키를 `ANTHROPIC_API_KEY`에 넣는다.

## 2. 필요한 권한과 초대 URL

봇 권한:

- View Channels, Manage Channels, Manage Roles, Manage Events, Create Events
- Manage Threads, Create Public Threads, Send Messages, Send Messages in Threads
- Embed Links, Read Message History, Pin Messages
- Mention Everyone: 알림 역할(해커톤·보안 등)은 멘션 가능하게 만들어 이 권한 없이도 멘션되지만, `운영자` 역할은 멘션 불가로 만든다. 수집처 3회 연속 실패 알림이 `운영자`를 멘션하므로 이 권한이 필요하다.

프로젝트 채널을 만들 때 봇은 채널 권한 덮어쓰기(overwrite)로 View Channels, Send Messages, Read Message History, Send Messages in Threads, Create Public Threads만 허용한다. 봇은 자기에게 없는 권한을 덮어쓰기로 줄 수 없으므로 이 권한들은 위 목록에 반드시 있어야 한다(Manage Messages는 쓰지 않는다. 고정은 Pin Messages로 한다).

초대 URL은 Developer Portal의 OAuth2 > URL Generator에서 만든다. Scopes는 `bot`과 `applications.commands`를 고르고 위 권한을 체크한다.

## 3. 처음 실행 순서

1. 봇을 서버에 초대한다.
2. 서버 설정 > 역할에서 **봇의 역할을 알림 역할들보다 위로** 올린다. 아래에 있으면 `/알림설정`이 실패한다.
3. `.env`를 채우고 봇을 실행한다(아래 4절).
4. 디스코드에서 `/설치`를 실행한다. 채널, 역할, 포럼 태그가 만들어진다.
5. 운영자 본인에게 `운영자` 역할을 직접 부여한다. 운영자 전용 명령에 필요하다.
6. 다음 예약 수집 시각에 첫 실행 백로그 목록이 올라온다. 바로 확인하려면 `/수집 지금`.

## 4. 실행

```bash
cp .env.example .env     # 값 채우기
docker compose up -d --build
docker compose logs -f radar
```

로그에 `Logged in as` 줄이 나오면 온라인이다. Oracle Cloud 무료 서버에 올리는 방법은 [deploy/oracle.md](deploy/oracle.md)를 본다.

Docker 없이 실행: `pip install .` 후 `python -m contest_radar`. Python 3.12가 필요하다.

환경 변수: `RADAR_ENV_FILE`(기본 `.env`), `RADAR_CONFIG`(기본 `config.yaml`), `DB_PATH`(기본 `data/radar.db`). `DISCORD_TOKEN`, `ANTHROPIC_API_KEY`, `GUILD_ID`, `DB_PATH`는 env 파일에서 먼저 읽고, 파일이 없거나 값이 비어 있으면 프로세스 환경 변수에서 읽는다(컨테이너는 compose의 `env_file`로 주입된다).

## 5. 슬래시 명령

| 명령 | 설명 |
| --- | --- |
| `/설치` | 채널·역할·포럼 태그 생성 |
| `/알림설정` | 받고 싶은 알림 역할 선택 |
| `/수집 지금` | 즉시 수집하고 게시 (운영자) |
| `/공모전 게시` | 저장된 공고를 직접 게시 (운영자) |
| `/팀 추가`, `/팀 제외` | 프로젝트 채널의 팀원 관리 (운영자) |
| `/프로젝트 종료` | 프로젝트를 종료하고 보관 (운영자) |

## 6. config.yaml

- `sources`: 수집처별 켜기/끄기 (`dev_event`, `devpost`, `ctftime`, `linkareer`, `wevity`, `thinkgood`, `contestkorea`, `itchio`, `mlh`)
- `blacklist`: 제목에 있으면 제외하는 단어
- `whitelist`: 관련 공고로 보는 단어
- `excluded_categories`: 제외할 분류 (세미나, 교육 등)
- `dedupe_threshold`: 제목 유사도(0~100)가 이 값 이상이면 같은 공고로 합친다
- `mention_min_fit`: 이 적합도 점수 이상일 때만 역할을 멘션한다
- `backlog_min_days`: 첫 실행 백로그에 올릴 공고의 최소 남은 일수
- `ctftime_window_days`: CTFtime에서 앞으로 며칠 안의 대회를 가져올지

설정을 바꾸면 컨테이너를 다시 시작한다: `docker compose restart radar`.

## 7. 개발

```bash
pip install -e ".[dev]"
python -m pytest -q
```
