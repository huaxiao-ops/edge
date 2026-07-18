#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
INSTANCE_DIR="$ROOT_DIR/backend/instance"
SQLITE_PATH="${CLAWTLC_DB_PATH:-$INSTANCE_DIR/clawtlc.sqlite3}"
APP_ENV="${CLAWTLC_DATABASE_ENV:-/data/ClawTLC/postgres/clawtlc-platform.env}"
STATE_FILE="$INSTANCE_DIR/postgres-cutover-runtime.json"
STAMP="$(date +%Y%m%d_%H%M%S)"
DISABLED_ENV="$APP_ENV.rollback-$STAMP"
ROLLBACK_COMPLETE=0

restore_postgres_on_error() {
  local status="$?"
  if [ "$status" -eq 0 ] || [ "$ROLLBACK_COMPLETE" -eq 1 ]; then
    return
  fi
  trap - EXIT
  echo "SQLite rollback failed; restoring PostgreSQL service" >&2
  if [ -f "$DISABLED_ENV" ] && [ ! -f "$APP_ENV" ]; then
    mv "$DISABLED_ENV" "$APP_ENV"
    chmod 600 "$APP_ENV"
  fi
  cd "$ROOT_DIR"
  deploy/deploy-183.sh || true
  exit "$status"
}
trap restore_postgres_on_error EXIT

if [ ! -f "$APP_ENV" ]; then
  echo "PostgreSQL application environment is not active: $APP_ENV" >&2
  exit 1
fi
if [ ! -f "$SQLITE_PATH" ]; then
  echo "SQLite rollback database is missing: $SQLITE_PATH" >&2
  exit 1
fi

mv "$APP_ENV" "$DISABLED_ENV"
for path in "$SQLITE_PATH" "$SQLITE_PATH-wal" "$SQLITE_PATH-shm"; do
  if [ -e "$path" ]; then
    chmod 600 "$path"
  fi
done

cd "$ROOT_DIR"
deploy/deploy-183.sh

if [ -f "$STATE_FILE" ]; then
  cd "$ROOT_DIR/backend"
  . .venv/bin/activate
  python scripts/resume_runtime_tasks.py \
    --state "$STATE_FILE" \
    --base-url http://127.0.0.1:5010
  deactivate
fi

curl -fsS http://127.0.0.1:5010/api/health
echo
ROLLBACK_COMPLETE=1
echo "SQLite rollback complete; PostgreSQL environment saved at $DISABLED_ENV"
