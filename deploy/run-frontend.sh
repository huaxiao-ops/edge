#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
cd "$ROOT_DIR/frontend"

export TMPDIR="${TMPDIR:-/data/tmp}"
export PATH="$HOME/.local/bin:$PATH"
export CLAWTLC_PROXY_TIMEOUT_MS="${CLAWTLC_PROXY_TIMEOUT_MS:-120000}"
mkdir -p "$TMPDIR"

if [ ! -d dist ]; then
  echo "frontend/dist not found; run npm install && npm run build first" >&2
  exit 1
fi

export CLAWTLC_API_TARGET="${CLAWTLC_API_TARGET:-http://127.0.0.1:${CLAWTLC_BACKEND_PORT:-5010}}"
exec npm run serve:prod
