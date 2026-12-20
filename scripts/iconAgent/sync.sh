#!/bin/bash
# 把 WSL 執行中的 ~/dev/ai-tutor 同步到 CyborAgent 紀錄副本（repo）。
#
# ⚠️ 慣例：**改程式要改 live 那份 /home/user/dev/ai-tutor**（systemd 服務的
#    WorkingDirectory 是指向那裡），改完跑這支同步到 repo 再 commit。
#    只改 repo 這份不會生效 —— 這裡會擋掉「repo 比 live 新」的情況，避免覆蓋掉工作成果。
set -e
LIVE=/home/user/dev/ai-tutor/
REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon/aiTutor/"

# 防呆：找出「兩邊不同、而且 repo 那份比較新」的檔案（= 有人改錯邊了）
risky=$(cd "$REPO" && find . -type f \( -name '*.py' -o -name '*.js' -o -name '*.html' -o -name '*.css' -o -name '*.sh' \) \
        -not -path './node_modules/*' -not -path './__pycache__/*' -print0 2>/dev/null |
        while IFS= read -r -d '' f; do
            [ -f "$LIVE$f" ] || continue
            if ! cmp -s "$REPO$f" "$LIVE$f" && [ "$REPO$f" -nt "$LIVE$f" ]; then echo "$f"; fi
        done)
if [ -n "$risky" ]; then
    echo "⚠️  這些檔案 repo 比 live 新（可能改錯邊了，同步會覆蓋它們）："
    echo "$risky" | sed 's/^/    /'
    echo "    確定要繼續請加 --force；否則請先手動比對兩邊。"
    [ "${1:-}" = "--force" ] || exit 2
fi

rsync -a --delete \
  --exclude __pycache__ --exclude '*.pyc' --exclude node_modules \
  "$LIVE" "$REPO"
echo "✅ 已同步到 app/icon/aiTutor（repo 現在和執行中的版本一致）($(date '+%H:%M:%S'))"
