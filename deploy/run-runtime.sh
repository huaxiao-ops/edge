#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
ROLE="${1:?runtime role is required}"
SLOT="${2:-0}"

case "$ROLE" in
  scheduler|scene-runner|persister) ;;
  *) echo "unsupported runtime role: $ROLE" >&2; exit 2 ;;
esac

cd "$ROOT_DIR/backend"
export TMPDIR="${TMPDIR:-/data/tmp}"
export PATH="$HOME/.local/bin:$PATH"
export CLAWTLC_PROCESS_ROLE="$ROLE"
export CLAWTLC_RUNNER_SLOT="$SLOT"
export CLAWTLC_SCENE_CAPACITY_TOKENS="${CLAWTLC_SCENE_CAPACITY_TOKENS:-4}"
export CLAWTLC_RUNNER_COUNT="${CLAWTLC_RUNNER_COUNT:-4}"
export CLAWTLC_PERSIST_SHARDS="${CLAWTLC_PERSIST_SHARDS:-4}"
mkdir -p "$TMPDIR" "$ROOT_DIR/backend/instance"

. .venv/bin/activate
DATABASE_ENV="${CLAWTLC_DATABASE_ENV:-/data/ClawTLC/postgres/clawtlc-platform.env}"
if [ -f "$DATABASE_ENV" ]; then
  set -a
  . "$DATABASE_ENV"
  set +a
fi
REDIS_ENV="${CLAWTLC_REDIS_ENV:-/data/ClawTLC/redis/clawtlc-platform.env}"
if [ -f "$REDIS_ENV" ]; then
  set -a
  . "$REDIS_ENV"
  set +a
fi
export CLAWTLC_DB_PATH="${CLAWTLC_DB_PATH:-$ROOT_DIR/backend/instance/clawtlc.sqlite3}"
export CLAWTLC_STATIC_ROOT="${CLAWTLC_STATIC_ROOT:-$ROOT_DIR/frontend/public}"
export CLAWTLC_UPLOAD_ROOT="${CLAWTLC_UPLOAD_ROOT:-$ROOT_DIR/backend/instance/uploads}"
if [ -d /usr/share/sumo ]; then
  export SUMO_HOME="${SUMO_HOME:-/usr/share/sumo}"
fi

exec python -m app --role "$ROLE" --runner-slot "$SLOT"
