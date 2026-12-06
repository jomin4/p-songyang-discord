#!/usr/bin/env bash
# 컨테이너 안에서 SQLite 백업 API로 data/backups/radar-YYYY-MM-DD.db를 만들고 7일 지난 사본을 지운다.
# 무결성 검사가 ok가 아니면 0이 아닌 코드로 끝나고, 오래된 사본도 지우지 않는다.
set -euo pipefail
cd "$(dirname "$0")/.."
STAMP="$(date +%F)"
docker compose exec -T radar python -c "
import sqlite3, sys
s = sqlite3.connect('data/radar.db')
import os
os.makedirs('data/backups', exist_ok=True)
d = sqlite3.connect('data/backups/radar-${STAMP}.db')
s.backup(d)
result = d.execute('PRAGMA integrity_check').fetchone()[0]
print('integrity:', result)
d.close(); s.close()
sys.exit(0 if result == 'ok' else 1)
" || { echo "backup FAILED: integrity check not ok (radar-${STAMP}.db)" >&2; exit 1; }
docker compose exec -T radar find data/backups -name 'radar-*.db' -mtime +7 -delete
echo "backup ok: radar-${STAMP}.db"
