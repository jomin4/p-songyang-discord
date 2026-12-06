#!/usr/bin/env bash
# 컨테이너 안에서 SQLite 백업 API로 data/backups/radar-YYYY-MM-DD.db를 만들고 7일 지난 사본을 지운다.
set -euo pipefail
cd "$(dirname "$0")/.."
STAMP="$(date +%F)"
docker compose exec -T radar python -c "
import sqlite3
s = sqlite3.connect('data/radar.db')
import os
os.makedirs('data/backups', exist_ok=True)
d = sqlite3.connect('data/backups/radar-${STAMP}.db')
s.backup(d)
print('integrity:', d.execute('PRAGMA integrity_check').fetchone()[0])
d.close(); s.close()
"
docker compose exec -T radar find data/backups -name 'radar-*.db' -mtime +7 -delete
echo "backup ok: radar-${STAMP}.db"
