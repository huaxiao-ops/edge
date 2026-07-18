#!/usr/bin/env bash
set -euo pipefail

POSTGRES_ROOT="${CLAWTLC_POSTGRES_ROOT:-/data/ClawTLC/postgres}"
POSTGRES_DATA="$POSTGRES_ROOT/data"
POSTGRES_BACKUPS="$POSTGRES_ROOT/backups"
POSTGRES_ENV="$POSTGRES_ROOT/postgres.env"
APP_ENV="$POSTGRES_ROOT/clawtlc-platform.env"
CONTAINER="${CLAWTLC_POSTGRES_CONTAINER:-clawtlc-postgres}"

mkdir -p "$POSTGRES_DATA" "$POSTGRES_BACKUPS"
chmod 700 "$POSTGRES_ROOT" "$POSTGRES_BACKUPS"
if ! docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
  chmod 700 "$POSTGRES_DATA"
fi

if [ ! -f "$POSTGRES_ENV" ]; then
  password="$(openssl rand -hex 24)"
  cat > "$POSTGRES_ENV" <<EOF
POSTGRES_DB=clawtlc
POSTGRES_USER=clawtlc
POSTGRES_PASSWORD=$password
EOF
  chmod 600 "$POSTGRES_ENV"
fi

set -a
. "$POSTGRES_ENV"
set +a

if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
  docker start "$CONTAINER" >/dev/null
else
  docker run -d \
    --name "$CONTAINER" \
    --restart unless-stopped \
    --env-file "$POSTGRES_ENV" \
    -p 127.0.0.1:5432:5432 \
    -v "$POSTGRES_DATA:/var/lib/postgresql/data" \
    --health-cmd="pg_isready -U $POSTGRES_USER -d $POSTGRES_DB" \
    --health-interval=5s \
    --health-timeout=3s \
    --health-retries=20 \
    postgres:16 >/dev/null
fi

for _ in $(seq 1 60); do
  if docker exec "$CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec "$CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"

cat > "$APP_ENV.pending" <<EOF
CLAWTLC_DATABASE_URL=postgresql+psycopg://$POSTGRES_USER:$POSTGRES_PASSWORD@127.0.0.1:5432/$POSTGRES_DB
CLAWTLC_DB_POOL_SIZE=10
CLAWTLC_DB_MAX_OVERFLOW=20
CLAWTLC_PERCEPTION_RETENTION_HOURS=24
CLAWTLC_ORDINARY_VEHICLE_SAMPLE_S=5
EOF
chmod 600 "$APP_ENV.pending"

echo "postgres ready: container=$CONTAINER data=$POSTGRES_DATA pending_env=$APP_ENV.pending"
