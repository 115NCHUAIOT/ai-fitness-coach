#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/load_env.sh"

if [[ -z "${DEEPSEEK_API_KEY:-}" ]]; then
  printf '%s\n' 'Missing DEEPSEEK_API_KEY. Set it in your local shell; do not put it in chat or a command argument.' >&2
  exit 2
fi

export S2S_LLM_PROVIDER=deepseek
exec bash "${SCRIPT_DIR}/run_s2s_websocket.sh" "$@"
