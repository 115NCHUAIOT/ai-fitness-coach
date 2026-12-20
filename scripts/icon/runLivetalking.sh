#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
SOURCE="$ROOT/.runtime/LiveTalking"
ASSETS="$ROOT/.runtime/assets/livetalking"
RUNTIME="$ROOT/.runtime/livetalking-run"
VENV="${LIVETALKING_VENV:-$HOME/.venvs/livetalking}"
PY="$VENV/bin/python"
REV="60647d8fc2aec699d25c4a08ff21631c45fd68c4"
AVATAR_ID="${LIVETALKING_AVATAR_ID:-wav2lip256_avatar1}"
PORT="${LIVETALKING_PORT:-8010}"
BATCH_SIZE="${LIVETALKING_BATCH_SIZE:-4}"
WEIGHTS="$ASSETS/wav2lip256.pth"
AVATAR="$ASSETS/avatars/$AVATAR_ID"

if [[ ! "$AVATAR_ID" =~ ^[A-Za-z0-9_-]+$ ]]; then
  printf 'Invalid LiveTalking avatar ID: %s\n' "$AVATAR_ID" >&2
  exit 2
fi
if [[ ! "$PORT" =~ ^[0-9]+$ ]]; then
  printf 'Invalid LiveTalking port: %s\n' "$PORT" >&2
  exit 2
fi

if [[ ! -f "$SOURCE/app.py" || ! -d "$SOURCE/.git" ]]; then
  printf 'Missing LiveTalking checkout: %s\n' "$SOURCE" >&2
  exit 2
fi
if [[ "$(git -C "$SOURCE" rev-parse HEAD)" != "$REV" ]]; then
  printf 'LiveTalking checkout is not the reviewed revision %s; refusing to run.\n' "$REV" >&2
  exit 2
fi
if [[ ! -x "$PY" ]]; then
  printf 'Missing LiveTalking environment: %s; run scripts/icon/setupLivetalking.sh first.\n' "$PY" >&2
  exit 2
fi
if [[ ! -s "$WEIGHTS" || ! -d "$AVATAR" ]]; then
  printf 'Missing Wav2Lip256 weights or avatar under %s.\n' "$ASSETS" >&2
  exit 2
fi

mkdir -p "$RUNTIME/models" "$RUNTIME/data/avatars"
for path in "$RUNTIME/models/wav2lip.pth" "$RUNTIME/data/avatars/$AVATAR_ID"; do
  if [[ -e "$path" && ! -L "$path" ]]; then
    printf 'Refusing to replace non-symlink runtime path: %s\n' "$path" >&2
    exit 2
  fi
done
ln -sfnT "$WEIGHTS" "$RUNTIME/models/wav2lip.pth"
ln -sfnT "$AVATAR" "$RUNTIME/data/avatars/$AVATAR_ID"
cd "$RUNTIME"

# Disable .env loading and provider keys; this path only receives local WAV chunks.
export PYTHON_DOTENV_DISABLED=1
unset DASHSCOPE_API_KEY ORCAROUTER_API_KEY OPENAI_API_KEY AZURE_OPENAI_API_KEY || true
exec "$PY" "$SOURCE/app.py" \
  --config '' \
  --tts '' \
  --model wav2lip \
  --batch_size "$BATCH_SIZE" \
  --avatar_id "$AVATAR_ID" \
  --transport webrtc \
  --stun '' \
  --listenport "$PORT"
