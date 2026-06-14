#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
cd "$ROOT_DIR/frontend"

export TMPDIR="${TMPDIR:-/data/tmp}"
mkdir -p "$TMPDIR"

if [ ! -d dist ]; then
  echo "frontend/dist not found; run npm install && npm run build first" >&2
  exit 1
fi

exec python3 -m http.server "${CLAWTLC_FRONTEND_PORT:-5011}" --bind 0.0.0.0 --directory "$ROOT_DIR/frontend/dist"
