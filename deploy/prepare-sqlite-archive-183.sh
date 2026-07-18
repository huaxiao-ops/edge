#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
SQLITE_PATH="${CLAWTLC_DB_PATH:-$ROOT_DIR/backend/instance/clawtlc.sqlite3}"
ARCHIVE_ROOT="${CLAWTLC_SQLITE_ARCHIVE_ROOT:-/data/ClawTLC/sqlite-archive}"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUTPUT="$ARCHIVE_ROOT/clawtlc-$STAMP.sqlite3"

mkdir -p "$ARCHIVE_ROOT"
cd "$ROOT_DIR/backend"
. .venv/bin/activate
python scripts/snapshot_sqlite.py \
  --source "$SQLITE_PATH" \
  --output "$OUTPUT" \
  --manifest "$OUTPUT.manifest.json"
chmod 400 "$OUTPUT" "$OUTPUT.manifest.json"
ln -sfn "$OUTPUT" "$ARCHIVE_ROOT/latest.sqlite3"
echo "sqlite archive prepared: $OUTPUT"
