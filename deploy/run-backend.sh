#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="${CLAWTLC_PLATFORM_DIR:-/data/ClawTLC/clawtlc-platform}"
cd "$ROOT_DIR/backend"

export TMPDIR="${TMPDIR:-/data/tmp}"
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$TMPDIR" "$ROOT_DIR/backend/instance"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi

. .venv/bin/activate
python -m pip install -r requirements.txt

export CLAWTLC_DB_PATH="${CLAWTLC_DB_PATH:-$ROOT_DIR/backend/instance/clawtlc.sqlite3}"
export CLAWTLC_STATIC_ROOT="${CLAWTLC_STATIC_ROOT:-$ROOT_DIR/frontend/public}"
export CLAWTLC_UPLOAD_ROOT="${CLAWTLC_UPLOAD_ROOT:-$ROOT_DIR/backend/instance/uploads}"
if [ -d /usr/share/sumo ]; then
  export SUMO_HOME="${SUMO_HOME:-/usr/share/sumo}"
elif [ -d "$HOME/.local/sumo-native-test/share/sumo" ]; then
  export SUMO_HOME="${SUMO_HOME:-$HOME/.local/sumo-native-test/share/sumo}"
elif [ -d "$HOME/.local/sumo-native/share/sumo" ]; then
  export SUMO_HOME="${SUMO_HOME:-$HOME/.local/sumo-native/share/sumo}"
fi

exec waitress-serve \
  --host=0.0.0.0 \
  --port="${CLAWTLC_BACKEND_PORT:-5010}" \
  --threads="${CLAWTLC_WAITRESS_THREADS:-16}" \
  --channel-timeout="${CLAWTLC_CHANNEL_TIMEOUT_S:-180}" \
  wsgi:app
