#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
SOURCE="$ROOT/.runtime/MuseTalk"
REV=c7513c27150a86d8c11222a5058940269fd06196
if [[ ! -e "$SOURCE" ]]; then
  mkdir -p "$(dirname "$SOURCE")"
  git clone https://github.com/TMElyralab/MuseTalk.git "$SOURCE"
fi
if [[ -n "$(git -C "$SOURCE" status --porcelain)" ]]; then
  printf 'MuseTalk checkout has local changes; refusing to change it: %s\n' "$SOURCE" >&2
  exit 1
fi
git -C "$SOURCE" fetch origin "$REV"
git -C "$SOURCE" checkout --detach "$REV"
test "$(git -C "$SOURCE" rev-parse HEAD)" = "$REV"
