#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND_ROOT="$REPO_ROOT/app/backend/icon"
source "$REPO_ROOT/scripts/icon/loadEnv.sh"
PY="${AVATAR_PYTHON:-$HOME/.venvs/musetalk/bin/python}"
if [[ ! -x "$PY" || ! -f "$PY" ]]; then
  printf 'Missing Python executable: %s. Set AVATAR_PYTHON.\n' "$PY" >&2
  exit 2
fi
AVATAR_LIPSYNC_MODULE="${AVATAR_LIPSYNC_MODULE:-$BACKEND_ROOT/lipsyncCuda.py}"
export AVATAR_LIPSYNC_MODULE
if [[ ! -f "$AVATAR_LIPSYNC_MODULE" ]]; then
  printf 'AVATAR_LIPSYNC_MODULE does not point to a file: %s\n' "$AVATAR_LIPSYNC_MODULE" >&2
  exit 2
fi

exec "$PY" -m uvicorn --app-dir "$BACKEND_ROOT" service:app \
  --host 127.0.0.1 --port "${AVATAR_PORT:-8771}"
