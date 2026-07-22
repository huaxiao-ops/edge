#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
BACKEND_PORT="${CLAWTLC_BACKEND_PORT:-5010}"
FRONTEND_PORT="${CLAWTLC_FRONTEND_PORT:-5011}"
RUNNER_COUNT="${CLAWTLC_RUNNER_COUNT:-4}"
PERSIST_SHARDS="${CLAWTLC_PERSIST_SHARDS:-4}"
LOG_DIR="$ROOT_DIR/backend/instance"
RUNTIME_STATE_FILE="$LOG_DIR/deploy-runtime-state.json"
TMPDIR="${TMPDIR:-/data/tmp}"
RUNTIME_STATE_CAPTURED=0
DISTRIBUTED_RUNTIME=1

export TMPDIR
export PATH="$HOME/.local/bin:$PATH"
export CLAWTLC_BACKEND_PORT="$BACKEND_PORT"
export CLAWTLC_FRONTEND_PORT="$FRONTEND_PORT"
export CLAWTLC_API_TARGET="${CLAWTLC_API_TARGET:-http://127.0.0.1:$BACKEND_PORT}"

for node_bin in "$HOME"/.local/share/nodejs/node-*/bin "$HOME"/.nvm/versions/node/*/bin; do
  if [ -x "$node_bin/node" ] && [ -x "$node_bin/npm" ]; then
    export PATH="$node_bin:$PATH"
  fi
done

mkdir -p "$LOG_DIR" "$TMPDIR"
cd "$ROOT_DIR"

git pull --ff-only

if ! bash "$ROOT_DIR/deploy/redis-183.sh"; then
  echo "warning: Redis is unavailable; falling back to the monolith runtime" >&2
  DISTRIBUTED_RUNTIME=0
fi

cd "$ROOT_DIR/backend"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
. .venv/bin/activate
python -m pip install -r requirements.txt
DATABASE_ENV="${CLAWTLC_DATABASE_ENV:-/data/ClawTLC/postgres/clawtlc-platform.env}"
if [ -f "$DATABASE_ENV" ]; then
  set -a
  . "$DATABASE_ENV"
  set +a
  alembic -c alembic.ini upgrade head
fi
deactivate

cd "$ROOT_DIR/frontend"
npm ci
VITE_MONITOR_API_BASE=same-origin npm run build

rm -f "$RUNTIME_STATE_FILE"
if curl -fsS --max-time 3 "http://127.0.0.1:$BACKEND_PORT/api/health" >/dev/null 2>&1; then
  "$ROOT_DIR/backend/.venv/bin/python" "$ROOT_DIR/backend/scripts/capture_runtime_state.py" \
    --base-url "http://127.0.0.1:$BACKEND_PORT" \
    --output "$RUNTIME_STATE_FILE"
  RUNTIME_STATE_CAPTURED=1
fi

stop_pidfile() {
  local pidfile="$1"
  if [ ! -f "$pidfile" ]; then
    return
  fi
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pidfile"
}

stop_port() {
  local port="$1"
  local pids
  pids="$(lsof -ti tcp:"$port" 2>/dev/null || true)"
  if [ -z "$pids" ] && command -v fuser >/dev/null 2>&1; then
    pids="$(fuser "$port"/tcp 2>/dev/null || true)"
  fi
  if [ -n "$pids" ]; then
    kill $pids 2>/dev/null || true
    sleep 1
    kill -9 $pids 2>/dev/null || true
  fi
}

stop_pidfile "$LOG_DIR/backend-$BACKEND_PORT.pid"
stop_pidfile "$LOG_DIR/frontend-$FRONTEND_PORT.pid"
stop_pidfile "$LOG_DIR/scheduler.pid"
for slot in $(seq 0 $((RUNNER_COUNT - 1))); do
  stop_pidfile "$LOG_DIR/scene-runner-$slot.pid"
done
for shard in $(seq 0 $((PERSIST_SHARDS - 1))); do
  stop_pidfile "$LOG_DIR/persister-$shard.pid"
done
stop_port "$BACKEND_PORT"
stop_port "$FRONTEND_PORT"

if docker ps --format '{{.Names}}' | grep -qx clawtlc-redis; then
  docker exec clawtlc-redis redis-cli EVAL \
    "for _, key in ipairs(redis.call('keys', ARGV[1])) do redis.call('del', key) end return 1" \
    0 'clawtlc:v1:scene:*:owner' >/dev/null 2>&1 || true
fi

cd "$ROOT_DIR"
BACKEND_ROLE="api"
if [ "$DISTRIBUTED_RUNTIME" -ne 1 ]; then
  BACKEND_ROLE="monolith"
fi
nohup env CLAWTLC_PROCESS_ROLE="$BACKEND_ROLE" deploy/run-backend.sh > "$LOG_DIR/backend-$BACKEND_PORT.log" 2>&1 &
echo $! > "$LOG_DIR/backend-$BACKEND_PORT.pid"
nohup deploy/run-frontend.sh > "$LOG_DIR/frontend-$FRONTEND_PORT.log" 2>&1 &
echo $! > "$LOG_DIR/frontend-$FRONTEND_PORT.pid"

wait_for_url() {
  local name="$1"
  local url="$2"
  local logfile="$3"
  for _ in $(seq 1 30); do
    if curl -fsS --max-time 3 "$url" >/dev/null; then
      return
    fi
    sleep 1
  done
  echo "$name did not become ready: $url" >&2
  tail -n 80 "$logfile" >&2 || true
  return 1
}

wait_for_url \
  "backend" \
  "http://127.0.0.1:$BACKEND_PORT/api/health" \
  "$LOG_DIR/backend-$BACKEND_PORT.log"

# The API applies migrations and catalog/roadnet initialization.  Start the
# runtime roles only after that durable control plane is ready.
if [ "$DISTRIBUTED_RUNTIME" -eq 1 ]; then
  nohup deploy/run-runtime.sh scheduler 0 > "$LOG_DIR/scheduler.log" 2>&1 &
  echo $! > "$LOG_DIR/scheduler.pid"
  for slot in $(seq 0 $((RUNNER_COUNT - 1))); do
    nohup deploy/run-runtime.sh scene-runner "$slot" > "$LOG_DIR/scene-runner-$slot.log" 2>&1 &
    echo $! > "$LOG_DIR/scene-runner-$slot.pid"
  done
  for shard in $(seq 0 $((PERSIST_SHARDS - 1))); do
    nohup deploy/run-runtime.sh persister "$shard" > "$LOG_DIR/persister-$shard.log" 2>&1 &
    echo $! > "$LOG_DIR/persister-$shard.pid"
  done
fi
wait_for_url \
  "frontend" \
  "http://127.0.0.1:$FRONTEND_PORT/" \
  "$LOG_DIR/frontend-$FRONTEND_PORT.log"

if [ "$DISTRIBUTED_RUNTIME" -eq 1 ]; then
  for pidfile in "$LOG_DIR/scheduler.pid" "$LOG_DIR"/scene-runner-*.pid "$LOG_DIR"/persister-*.pid; do
    pid="$(cat "$pidfile" 2>/dev/null || true)"
    if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
      echo "runtime process did not remain running: $pidfile" >&2
      exit 1
    fi
  done
fi

if [ "$RUNTIME_STATE_CAPTURED" -eq 1 ]; then
  "$ROOT_DIR/backend/.venv/bin/python" "$ROOT_DIR/backend/scripts/resume_runtime_tasks.py" \
    --state "$RUNTIME_STATE_FILE" \
    --base-url "http://127.0.0.1:$BACKEND_PORT"
fi

echo "deployed backend=$BACKEND_PORT frontend=$FRONTEND_PORT"
