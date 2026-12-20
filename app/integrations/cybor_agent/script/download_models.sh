#!/bin/bash
# 智慧助教 - 背景模型下載
set -x
DEST=/mnt/d/llama-b9828-bin-win-cuda-13.3-x64/models/Qwen3-14B-Q4_K_M.gguf
echo "=== [1/2] Qwen3-14B Q4_K_M ==="
curl -sL -C - --retry 5 --retry-delay 5 -o "$DEST" \
  "https://huggingface.co/lm-kit/qwen-3-14b-instruct-gguf/resolve/main/Qwen3-14B-Q4_K_M.gguf"
echo "Qwen3-14B exit=$?"
ls -la "$DEST"

echo "=== [2/2] faster-whisper large-v3-turbo ==="
export HF_HOME=/mnt/d/hf-cache
PY=~/.venvs/whisper/bin/python
"$PY" -c "import huggingface_hub" 2>/dev/null || "$PY" -m pip install -q huggingface_hub
"$PY" - <<'EOF'
from huggingface_hub import snapshot_download
p = snapshot_download('mobiuslabsgmbh/faster-whisper-large-v3-turbo')
print('whisper model at:', p)
EOF
echo "ALL_DONE"
