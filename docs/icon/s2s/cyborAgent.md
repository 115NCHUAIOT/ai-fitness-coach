# CyborAgent 複刻（24928 角色系統）— s2s-24928

基底：huggingface/speech-to-speech commit `788135e`（root 佈局：s2s_pipeline.py + TTS/ + LLM/），
與零度 24928 教學使用的佈局一致（此版已內建 `--tts qwen3` CUDA 支援，無需重寫 handler）。

## 本複刻新增/修改（對照零度改造檔）
| 檔案 | 內容 |
|---|---|
| `characters.json` | 角色定義（label / ref_audio / system_prompt / llm_model），隨開隨改、可即時 reload |
| `voice_registry.py` | 角色登錄 + **127.0.0.1:8900 角色切換面板**（純標準庫、深色列表、點擊切換；/roles、/switch API）|
| `s2s_pipeline.py` | ① import voice_registry ② main() 啟動 serve_panel ③ qwen3 TTS branch 用 REGISTRY 目前角色的 ref_audio 覆寫 |

## 使用
```bash
# Windows 端（裝好依賴後）
python s2s_pipeline.py --mode local --tts qwen3 --qwen3_tts_model_name Qwen/Qwen3-TTS-12Hz-1.7B-Base \
  --qwen3_tts_device cuda --llm open_api --open_api_base_url http://127.0.0.1:8000/v1 ... 
# 另開瀏覽器 http://127.0.0.1:8900/ → 點角色即切換
```
改 `characters.json` 不必重啟：REGISTRY 內建 reload（尚未接到面板 UI，重開面板/程式即讀）。

## 目前範圍與限制（誠實版）
- ✅ 角色面板、切換、json 動態重載、qwen3 參考音色依角色套用（啟動時生效）
- ⏳ 真「即時」熱切換（對話中不中斷切 persona/音色）與 llama-swap LLM 換模型＝原改造最深處，
  需要再深入 handler/session voice override 層級——列出整合點：`TTS/qwen3_tts_handler.py`
  `_apply_session_voice_override()`（line ~365）、`LLM/language_model.py` init_chat（line ~137）。
- ⏳ 需要真實 ref wav（5-15 秒、與 ref_text 對應）放 `voices/tutor_ref.wav` 才有「小助」音色。

## 實測狀態（WSL，2026-09-10）
| 元件 | 狀態 | 證據 |
|---|---|---|
| venv `~/.venvs/s2s`（py3.12）| ✅ | torch 2.14+cu130（cuda 可用）、faster-whisper 1.2.1、faster-qwen3-tts 0.4.0；`import s2s_pipeline` OK |
| 角色面板 8900 | ✅ 實測 | `/roles`、`/switch?name=`（**GET**，非 POST）小助↔小滿切換、ref wav 解析皆通 |
| 耳朵 faster-whisper | ✅ 實測 | large-v3-turbo int8 CPU：`voices/tutor_ref.wav` 13s → 8.6s，中文輸出正確 |
| 大腦 OpenApiModelHandler | ✅ 實測 | 暖機成功（走 LM Studio gemma）|
| 嘴巴 Qwen3-TTS | ⏳ 未實跑 | faster-qwen3-tts **硬性要求 CUDA**（CPU raise `CUDA graphs require CUDA device`；GGUF backend 未接到 CLI）|

### 啟動方式（一鍵）
```bash
scripts/icon/runS2sWebsocket.sh              # GPU(cuda)，參數可用環境變數覆寫（WS_PORT/LLM_MODEL/…）
```

### 踩到的坑（已修／需注意）
1. **`rename_args()` 已去前綴**：`prepare_all_args()` 會把 `qwen3_tts_ref_audio` 之類欄位改名成 `ref_audio`。
   本複刻的覆寫碼原先寫 `qwen3_tts_handler_kwargs.qwen3_tts_ref_audio` → TypeError；已改為 `ref_audio` / `ref_text`。
2. **`OPENAI_API_KEY` 必須有值**（LM Studio 不需真 key，但 openai client 建構會擋）→ 啟動腳本已設 `dummy`。
3. **VRAM**：faster-qwen3-tts 需 CUDA，1.7B ≈ 4GB；LM Studio 載著 gemma 時佔 20.6/23GB → 會 OOM。
   跑本 pipeline 前先 `lms.exe unload --all`（8765 會暫停），或改用小一點的 LLM。

## 下一步
1. 卸載 gemma 後跑 GPU 端到端：完整語音對話（STT→LLM→TTS 串通）
2. nginx TLS 反代 + 前端（8765 的 UI 協定對上 `connections/websocket_streamer.py`）
3. 真「即時」熱切換（對話中不中斷切 persona/音色）
