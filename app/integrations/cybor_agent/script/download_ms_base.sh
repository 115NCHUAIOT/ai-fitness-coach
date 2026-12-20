#!/bin/bash
# 下載 Qwen3-TTS-12Hz-1.7B-Base (ModelScope) → /mnt/d/models/qwen3-tts-base
set -x
DEST=/mnt/d/models/qwen3-tts-base
mkdir -p "$DEST"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
BASE="https://modelscope.cn/models/Qwen/Qwen3-TTS-12Hz-1.7B-Base/resolve/master"

curl -s -m 30 -A "$UA" "https://modelscope.cn/api/v1/models/Qwen/Qwen3-TTS-12Hz-1.7B-Base/repo/files?Recursive=true&PageSize=100&Revision=master" -o /tmp/msfiles.json
python3 - <<'PYEOF'
import json
d = json.load(open('/tmp/msfiles.json'))
out = []
for f in d.get('Data', {}).get('Files', []):
    p = f.get('Path', '')
    if f.get('Type') == 'tree':
        continue
    if f.get('Size', 0) == 0 and '.' not in p:
        continue  # 目錄
    out.append(p)
open('/tmp/msfilelist.txt', 'w').write('\n'.join(out))
print(f"{len(out)} files: {out}")
PYEOF

while read -r rel; do
  [ -z "$rel" ] && continue
  out="$DEST/$rel"
  mkdir -p "$(dirname "$out")"
  if [ -f "$out" ] && [ -s "$out" ]; then
    echo "skip existing $rel"
    continue
  fi
  echo "downloading $rel"
  curl -sL -C - --retry 5 --retry-delay 3 -A "$UA" -o "$out.tmp" "$BASE/$rel"
  mv -f "$out.tmp" "$out"
done < /tmp/msfilelist.txt
echo "=== 完成 ==="
du -sh "$DEST"
