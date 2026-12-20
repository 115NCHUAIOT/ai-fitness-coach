#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/script/load_env.sh"
PY="${S2S_PYTHON:-$HOME/.venvs/s2s/bin/python}"
if [[ ! -x "$PY" || ! -f "$PY" ]]; then
  printf 'Missing Python executable: %s. Set S2S_PYTHON.\n' "$PY" >&2
  exit 2
fi

exec "$PY" -m uvicorn --app-dir "$ROOT/proj/webUI" server.app:app --host "${WEB_HOST:-0.0.0.0}" --port "${WEB_PORT:-8766}"
