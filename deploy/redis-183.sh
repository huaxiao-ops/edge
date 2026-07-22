#!/usr/bin/env bash
set -euo pipefail

REDIS_ROOT="${CLAWTLC_REDIS_ROOT:-/data/ClawTLC/redis}"
REDIS_ENV="$REDIS_ROOT/clawtlc-platform.env"
CONTAINER="${CLAWTLC_REDIS_CONTAINER:-clawtlc-redis}"

mkdir -p "$REDIS_ROOT"
chmod 700 "$REDIS_ROOT"

if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
  docker start "$CONTAINER" >/dev/null
else
  docker run -d \
    --name "$CONTAINER" \
    --restart unless-stopped \
    -p 127.0.0.1:6379:6379 \
    --health-cmd="redis-cli ping" \
    --health-interval=5s \
    --health-timeout=2s \
    --health-retries=20 \
    redis:7-alpine \
    redis-server \
      --save '' \
      --appendonly no \
      --maxmemory 1gb \
      --maxmemory-policy noeviction \
      --tcp-keepalive 60 >/dev/null
fi

for _ in $(seq 1 40); do
  if docker exec "$CONTAINER" redis-cli ping 2>/dev/null | grep -qx PONG; then
    break
  fi
  sleep 1
done
docker exec "$CONTAINER" redis-cli ping | grep -qx PONG

cat > "$REDIS_ENV.pending" <<EOF
CLAWTLC_REALTIME_BUS=hybrid
CLAWTLC_REDIS_URL=redis://127.0.0.1:6379/0
CLAWTLC_REDIS_MAX_FRAME_AGE_MS=5000
CLAWTLC_REDIS_COMMAND_TTL_S=60
EOF
chmod 600 "$REDIS_ENV.pending"

if [ ! -f "$REDIS_ENV" ]; then
  mv "$REDIS_ENV.pending" "$REDIS_ENV"
fi

echo "redis ready: container=$CONTAINER env=$REDIS_ENV"
