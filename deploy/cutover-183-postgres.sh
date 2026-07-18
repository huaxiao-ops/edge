#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
INSTANCE_DIR="$ROOT_DIR/backend/instance"
SQLITE_PATH="${CLAWTLC_DB_PATH:-$INSTANCE_DIR/clawtlc.sqlite3}"
POSTGRES_ROOT="${CLAWTLC_POSTGRES_ROOT:-/data/ClawTLC/postgres}"
POSTGRES_ENV="$POSTGRES_ROOT/postgres.env"
APP_ENV="$POSTGRES_ROOT/clawtlc-platform.env"
PENDING_ENV="$APP_ENV.pending"
BACKUP_DIR="$POSTGRES_ROOT/backups"
STATE_FILE="$INSTANCE_DIR/postgres-cutover-runtime.json"
REPORT_FILE="$INSTANCE_DIR/postgres-migration-report.json"
STAMP="$(date +%Y%m%d_%H%M%S)"
CUTOVER_COMPLETE=0

rollback_on_error() {
  local status="$?"
  if [ "$status" -eq 0 ] || [ "$CUTOVER_COMPLETE" -eq 1 ]; then
    return
  fi
  trap - EXIT
  echo "postgres cutover failed; restoring SQLite service" >&2
  if [ -f "$APP_ENV" ]; then
    mv "$APP_ENV" "$APP_ENV.failed-$STAMP"
  fi
  cd "$ROOT_DIR"
  deploy/deploy-183.sh || true
  exit "$status"
}
trap rollback_on_error EXIT

if [ ! -f "$PENDING_ENV" ] || [ ! -f "$POSTGRES_ENV" ]; then
  echo "run deploy/postgres-183.sh first" >&2
  exit 1
fi

cd "$ROOT_DIR/backend"
. .venv/bin/activate
python scripts/capture_runtime_state.py --sqlite "$SQLITE_PATH" --output "$STATE_FILE"

stop_pidfile() {
  local pidfile="$1"
  [ -f "$pidfile" ] || return
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 30); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
  fi
}
stop_pidfile "$INSTANCE_DIR/backend-5010.pid"
stop_pidfile "$INSTANCE_DIR/frontend-5011.pid"

set -a
. "$POSTGRES_ENV"
. "$PENDING_ENV"
set +a

mkdir -p "$BACKUP_DIR"
docker exec clawtlc-postgres pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc \
  > "$BACKUP_DIR/pre-cutover-$STAMP.dump"

alembic -c alembic.ini upgrade head
python scripts/migrate_sqlite_to_postgres.py \
  --sqlite "$SQLITE_PATH" \
  --database-url "$CLAWTLC_DATABASE_URL" \
  --hours 24 \
  --report "$REPORT_FILE"
mv "$PENDING_ENV" "$APP_ENV"
chmod 600 "$APP_ENV"
deactivate

cd "$ROOT_DIR"
deploy/deploy-183.sh

cd "$ROOT_DIR/backend"
. .venv/bin/activate
python scripts/resume_runtime_tasks.py --state "$STATE_FILE" --base-url http://127.0.0.1:5010
deactivate

curl -fsS http://127.0.0.1:5010/api/health
curl -fsS http://127.0.0.1:5011/api/status
echo
CUTOVER_COMPLETE=1
echo "postgres cutover complete: report=$REPORT_FILE rollback_dump=$BACKUP_DIR/pre-cutover-$STAMP.dump"
