#!/usr/bin/env bash
# CyborAssistant — s2s 複刻一鍵啟動（WebSocket 模式，供瀏覽器收發音訊）
#
# 用法：
#   scripts/icon/runS2sWebsocket.sh                    # 預設 GPU(cuda) + 設定的角色音色
#   scripts/icon/runS2sWebsocket.sh --device cpu       # 覆寫全部裝置（注意：qwen3 TTS 必須 CUDA）
#   LLM_MODEL=qwen3-14b scripts/icon/runS2sWebsocket.sh
#
# 通過 "$@" 傳入的參數會排在最後 → 可覆寫腳本內的預設值。
# 角色面板：http://127.0.0.1:8900/ （角色切換為啟動時套用參考音色）
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$REPO_ROOT/scripts/icon/loadEnv.sh"
PROJ="$REPO_ROOT/app/backend/icon/s2s"
PY="${S2S_PYTHON:-$HOME/.venvs/s2s/bin/python}"
TTS_MODEL="${S2S_TTS_MODEL_DIR:-/mnt/d/models/qwen3-tts-base}"
[[ "$PY" = /* ]] || PY="$PWD/$PY"
[[ "$TTS_MODEL" = /* ]] || TTS_MODEL="$PWD/$TTS_MODEL"

[[ -x "$PY" && -f "$PY" ]] || {
  printf 'Missing Python executable: %s. Set S2S_PYTHON.\n' "$PY" >&2
  exit 2
}
case "${S2S_TTS_MODE:-qwen3}" in
  qwen3)
    [[ -d "$TTS_MODEL" ]] || {
      printf 'Missing Qwen3-TTS model directory: %s. Set S2S_TTS_MODEL_DIR.\n' "$TTS_MODEL" >&2
      exit 2
    }
    TTS_ARGS=(--tts qwen3 --qwen3_tts_model_name "$TTS_MODEL" --qwen3_tts_device cuda --qwen3_tts_language Chinese)
    ;;
  edge)
    TTS_ARGS=(--tts edge)
    ;;
  *) printf 'Unsupported S2S_TTS_MODE: %s\n' "$S2S_TTS_MODE" >&2; exit 2 ;;
esac

cd "$PROJ"

# LM Studio(OpenAI 相容 API) 不需要真 key，但 openai client 建構時會擋 → 必須給值
export OPENAI_API_KEY="${OPENAI_API_KEY:-dummy}"
# whisper large-v3-turbo 已快取在此
export HF_HOME="${HF_HOME:-/mnt/d/hf-cache}"

echo "[s2s] 角色面板 http://127.0.0.1:8900/ ｜ WebSocket ws://0.0.0.0:${WS_PORT:-8770}"

exec "$PY" s2s_pipeline.py \
  --mode websocket \
  --ws_host 0.0.0.0 --ws_port "${WS_PORT:-8770}" \
  --stt "${S2S_STT_PROVIDER:-faster-whisper}" \
  --faster_whisper_stt_model_name "${S2S_STT_MODEL:-mobiuslabsgmbh/faster-whisper-large-v3-turbo}" \
  --faster_whisper_stt_compute_type "${WHISPER_COMPUTE:-${S2S_STT_COMPUTE_TYPE:-float16}}" \
  --faster_whisper_stt_device "${S2S_STT_DEVICE:-cuda}" \
  --faster_whisper_stt_gen_language "${S2S_STT_LANGUAGE:-zh}" \
  --llm open_api \
  --open_api_base_url "${LLM_BASE_URL:-http://172.17.64.1:1234/v1}" \
  --open_api_model_name "${LLM_MODEL:-gemma-4-26b-a4b-it}" \
  "${TTS_ARGS[@]}" \
  "$@"
