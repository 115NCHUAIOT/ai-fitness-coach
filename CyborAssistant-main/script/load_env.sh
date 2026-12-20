#!/usr/bin/env bash
# Load trusted shell-compatible settings without printing their contents.
CYBOR_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CYBOR_ENV_FILE="${CYBOR_ENV_FILE:-$CYBOR_ROOT/proj/backend/s2s/.env}"
if [[ -f "$CYBOR_ENV_FILE" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$CYBOR_ENV_FILE"
  set +a
fi
# Support the original .env field names as well as the documented names.
export LLM_BASE_URL="${LLM_BASE_URL:-${base_url:-}}"
export LLM_MODEL="${LLM_MODEL:-${model_name:-}}"
export OPENAI_API_KEY="${OPENAI_API_KEY:-${api_key:-}}"
