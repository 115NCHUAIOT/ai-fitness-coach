#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
source "$ROOT/../../scripts/icon/loadEnv.sh"
PY="${WEB_PYTHON:-${S2S_PYTHON:-$ROOT/../.venv/bin/python}}"
if [[ ! -x "$PY" || ! -f "$PY" ]]; then
  printf 'Missing Python executable: %s. Set WEB_PYTHON.\n' "$PY" >&2
  exit 2
fi

exec "$PY" -m uvicorn --app-dir "$ROOT/.." backend.main:app --host "${WEB_HOST:-0.0.0.0}" --port "${WEB_PORT:-8766}"
