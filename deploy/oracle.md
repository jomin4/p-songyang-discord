# Oracle Cloud 배포 가이드 (Always Free)

무료 한도 안에서만 쓰는 것이 원칙이다. 로드 밸런서, 유료 DB, 추가 블록 볼륨 등 다른 리소스는 만들지 않는다.

## 1. 인스턴스 만들기

1. 홈 리전은 오사카(`ap-osaka-1`)로 한다. 계정을 만들 때 정한 홈 리전은 바꿀 수 없다.
2. Compute > Instances > Create instance.
   - Image: Ubuntu 24.04 (aarch64)
   - Shape: `VM.Standard.A1.Flex`, 1 OCPU / 6GB (이걸로 충분하다)
   - Boot volume: 50GB 하나만 (기본값 그대로)
3. 만들기 화면에서 Shape와 Boot volume 옆에 **Always Free-eligible** 표시가 보이는지 확인한다.
4. 용량 부족(Out of capacity) 오류가 나면 시간을 두고 다시 시도한다.

## 2. SSH 키와 네트워크

- 인스턴스를 만들 때 SSH 공개키를 등록한다. 비밀번호 로그인은 쓰지 않는다.
- 보안 목록(Security List) 인바운드는 **22번 포트(TCP)만** 연다. 봇은 밖으로만 연결하므로 다른 포트는 필요 없다.
- 접속: `ssh -i <개인키> ubuntu@<공인 IP>`

## 3. Docker 설치

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # 다시 로그인해야 적용된다
docker compose version          # compose 플러그인 확인
```

## 4. 저장소와 설정

```bash
git clone <저장소 URL> contest-radar
cd contest-radar
cp .env.example .env
nano .env            # DISCORD_TOKEN, ANTHROPIC_API_KEY, GUILD_ID 입력
chmod 600 .env
mkdir -p data
```

`.env`는 저장소에 올리지 않고 이미지에도 들어가지 않는다(`.dockerignore`). 값은 compose의 `env_file`이 컨테이너 환경 변수로 넣고, 앱은 파일이 없으면 환경 변수에서 읽는다. `config.yaml`을 고치면 컨테이너를 다시 시작해야 반영된다.

## 5. 실행

```bash
docker compose up -d --build
docker compose logs -f radar    # "Logged in as" 줄이 보이면 성공
```

## 6. 업데이트

```bash
cd contest-radar
git pull && docker compose up -d --build
```

## 7. 백업 (같은 VM의 로컬 디렉터리, 7일 보관)

컨테이너가 root로 돌아 `data/radar.db`와 `-wal`/`-shm` 파일이 root 소유다. 호스트의 일반 사용자 `sqlite3`로는 WAL DB를 읽다가 `-shm` 쓰기에 실패할 수 있으므로, **컨테이너 안에서** 파이썬 표준 라이브러리의 SQLite 백업 API로 만든다. 사본은 마운트된 `data/backups/`에 생겨 호스트에서도 보인다(root 소유).

`deploy/backup.sh`가 백업, 무결성 검사, 7일 지난 파일 삭제를 한다. 실행 중에도 일관된 사본이 만들어진다.

```bash
chmod +x ~/contest-radar/deploy/backup.sh
~/contest-radar/deploy/backup.sh      # 처음 한 번 직접 실행해 "integrity: ok"가 나오는지 확인
ls -l ~/contest-radar/data/backups/
crontab -e
```

```cron
# 매일 04:00 백업, 결과는 로그 파일에 남긴다
0 4 * * * /home/ubuntu/contest-radar/deploy/backup.sh >> /home/ubuntu/backup.log 2>&1
```

복원:

```bash
cd ~/contest-radar
docker compose down
sudo rm -f data/radar.db-wal data/radar.db-shm      # 남은 WAL/SHM이 있으면 복원본과 섞인다
sudo cp data/backups/radar-<날짜>.db data/radar.db
docker compose up -d
```

백업은 같은 VM의 같은 부트 볼륨에 있으므로 VM이 사라지면 함께 사라진다. 추가 볼륨이나 오브젝트 스토리지는 쓰지 않기로 했으니, 중요하면 가끔 `sudo scp` 등으로 내 PC에 받아 둔다.

## 8. 무료 계정 회수 방지 메모

Always Free 인스턴스는 사용량이 계속 매우 낮으면 오라클이 회수할 수 있다. 이를 피하려면 종량제(Pay As You Go)로 전환하는 것을 권장한다. 전환해도 Always Free 한도 안의 리소스는 계속 무료다.

종량제로 전환했다면 반드시 예산 알림을 만든다.

1. Billing & Cost Management > Budgets > Create budget
2. 월 예산 1 USD, 실제 지출 기준 알림 임계값 1%(또는 0.01 USD 초과) 설정, 알림 이메일 입력

실수로 유료 리소스가 생기면 바로 메일로 알 수 있다.

## 9. 무료 한도 점검표

- [ ] Shape `VM.Standard.A1.Flex`, 1 OCPU / 6GB (A1 전체 한도는 4 OCPU / 24GB)
- [ ] 부트 볼륨 50GB 하나뿐 (블록 스토리지 전체 한도 200GB)
- [ ] 추가 블록 볼륨, 로드 밸런서, 유료 DB 등 다른 리소스 없음
- [ ] 인바운드는 22번 포트만
- [ ] 인스턴스 상세 화면과 생성 화면에 **Always Free-eligible** 표시가 있다
- [ ] Billing > Cost Analysis에서 비용이 0인지, 예산 알림이 있는지 확인
