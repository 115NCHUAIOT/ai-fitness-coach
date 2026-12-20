#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
SOURCE="$ROOT/.runtime/LiveTalking"
VENV="${LIVETALKING_VENV:-$HOME/.venvs/livetalking}"
PY="$VENV/bin/python"
REV="60647d8fc2aec699d25c4a08ff21631c45fd68c4"

if [[ ! -f "$SOURCE/app.py" || ! -d "$SOURCE/.git" ]]; then
  printf 'Missing LiveTalking checkout: %s\n' "$SOURCE" >&2
  exit 2
fi
if [[ "$(git -C "$SOURCE" rev-parse HEAD)" != "$REV" ]]; then
  printf 'LiveTalking checkout is not the reviewed revision %s; refusing install.\n' "$REV" >&2
  exit 2
fi
command -v uv >/dev/null 2>&1 || { printf 'uv is required.\n' >&2; exit 2; }

if [[ ! -x "$PY" ]]; then
  uv venv --python 3.12 "$VENV"
fi

export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-120}"
export UV_CONCURRENT_DOWNLOADS="${UV_CONCURRENT_DOWNLOADS:-1}"
uv pip install --python "$PY" \
  --index-url https://download.pytorch.org/whl/cu128 \
  torch==2.9.1 torchvision==0.24.1 torchaudio==2.9.1
uv pip install --python "$PY" -r "$SOURCE/requirements.txt"

"$PY" -c 'import torch; print("torch", torch.__version__, "CUDA", torch.cuda.is_available()); raise SystemExit(0 if torch.cuda.is_available() else 1)'
