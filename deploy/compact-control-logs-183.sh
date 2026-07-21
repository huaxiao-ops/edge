#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
DATABASE_ENV="${CLAWTLC_DATABASE_ENV:-/data/ClawTLC/postgres/clawtlc-platform.env}"
BACKUP_DIR="${CLAWTLC_POSTGRES_BACKUP_DIR:-/data/ClawTLC/postgres/backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_FILE="$BACKUP_DIR/control-runtime-logs-$STAMP.dump"

set -a
. "$DATABASE_ENV"
set +a
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

docker exec clawtlc-postgres sh -lc \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t control_runtime_logs -Fc' \
  > "$BACKUP_FILE"
chmod 600 "$BACKUP_FILE"
sha256sum "$BACKUP_FILE" > "$BACKUP_FILE.sha256"

cd "$ROOT_DIR/backend"
. .venv/bin/activate
python scripts/compact_control_logs.py \
  --batch-size "${CONTROL_LOG_COMPACTION_BATCH_SIZE:-5000}" \
  --sleep-ms "${CONTROL_LOG_COMPACTION_SLEEP_MS:-2000}" \
  --vacuum \
  --reindex

find "$BACKUP_DIR" -maxdepth 1 -type f \
  \( -name 'control-runtime-logs-*.dump' -o -name 'control-runtime-logs-*.dump.sha256' \) \
  -mtime +7 -delete

echo "control log compaction completed backup=$BACKUP_FILE"
