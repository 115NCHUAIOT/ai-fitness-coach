# AI 智慧助教（本地語音版）

把零度解說「賽博女友」的本地語音數位人管線，轉型成自用的「智慧助教」。
零度原案：https://www.freedidi.com/24984.html

## 架構（P0：即時語音對話，無數位人）

```
瀏覽器 (Vue3/HTML, 麥克風+喇叭)
   ⇅ WebSocket (PCM 16kHz mono)
Python 後端 (WSL, ~/.venvs/chatterbox)
   ├─ faster-whisper large-v3-turbo  （耳朵, GPU ~2.5GB）
   ├─ OpenAI-compatible LLM          （大腦: llama-server 或 LM Studio, Windows 端）
   └─ Qwen3-TTS 1.7B CustomVoice     （嘴巴, GPU ~4GB）
```

## 元件位置

| 元件 | 位置 |
|---|---|
| Qwen3-14B Q4_K_M GGUF | `/mnt/d/llama-b9828-bin-win-cuda-13.3-x64/models/Qwen3-14B-Q4_K_M.gguf` |
| llama-server.exe (Windows) | `/mnt/d/llama-b9828-bin-win-cuda-13.3-x64/llama-server.exe` |
| HF 模型快取 (whisper/Qwen3-TTS) | `/mnt/d/hf-cache`（`HF_HOME=/mnt/d/hf-cache`）|
| Python venv | `~/.venvs/chatterbox`（torch 2.6+cu124, qwen-tts, faster-whisper, fastapi）|
| whisper STT venv（備援, CPU） | `~/.venvs/whisper` |

## 啟動順序（P0 測試）

1. **大腦**（Windows 端，llama-server）：
   ```
   cd /mnt/d/llama-b9828-bin-win-cuda-13.3-x64
   ./llama-server.exe -m models/Qwen3-14B-Q4_K_M.gguf -np 1 -c 8192 -fa on --temp 0.8 --top-p 0.9 --host 0.0.0.0 --port 8090
   ```
   （或改用 LM Studio：載入 Qwen3-14B，Server 開 0.0.0.0:1234）
   注意：跑之前先把 LM Studio 現載模型卸載，VRAM 才夠：
   `/mnt/c/Users/shaun/.lmstudio/bin/lms.exe unload --all`
2. **後端**（WSL）：
   ```bash
   export HF_HOME=/mnt/d/hf-cache
   export LLM_BASE_URL=http://172.17.64.1:8090/v1   # 或 LM Studio 1234
   ~/.venvs/chatterbox/bin/python -m uvicorn backend.server:app --port 8765
   ```
3. **前端**：開 `frontend/index.html`（麥克風權限）

## 智慧助教 persona 要點（vs 女友）

- 語氣：耐心、啟發式、會反問；不要撒嬌/親密用語
- 知識：只講有把握的，不知道就說不知道（P1 再接 RAG/教材）
- 教學法：先講結論 → 舉例 → 讓使用者複述/練習
- 模式：可切換（Vue3 助教 / 英文口說陪練…）
