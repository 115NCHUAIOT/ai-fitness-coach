#!/usr/bin/env bash
# Load trusted shell-compatible settings without printing their contents.
PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
CYBOR_ROOT="$PROJECT_ROOT/app/icon"
CYBOR_BACKEND_ROOT="$PROJECT_ROOT/app/backend/icon"
CYBOR_ENV_FILE="${CYBOR_ENV_FILE:-$CYBOR_BACKEND_ROOT/s2s/.env}"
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

# Only fixed names emitted by the shared YAML loader are evaluated.
CONFIG_ROOT="$PROJECT_ROOT"
if [[ -f "$CONFIG_ROOT/config/config.yaml" ]]; then
  _config_python="$CONFIG_ROOT/app/.venv/bin/python"
  [[ -x "$_config_python" ]] || _config_python=python3
  _yaml_exports="$("$_config_python" "$CONFIG_ROOT/app/backend/privateConfig.py" "$CONFIG_ROOT/config/config.yaml")" || return 1
  eval "$_yaml_exports"
  unset _yaml_exports _config_python
fi
