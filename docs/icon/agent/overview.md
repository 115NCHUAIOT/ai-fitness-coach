# CyborAgent — 智慧助教（8765 瀏覽器語音版）

賽博女友 → 智慧助教：本地語音對話瀏覽器 App（WSL 執行，內網 HTTPS 存取）。Shaun 指定前端維持 **vanilla JavaScript + FastAPI**。

## 存取
- **https://192.168.1.111:8765**（內網；防火牆規則 `AI Tutor 8765 (WSL)`），對外 **https://cybor.hackmad.net**（Cloudflare Tunnel）
- 登入：HTTP Basic，帳號 `Shaun`，密碼由環境變數 **`TUTOR_PASS`** 提供（程式碼內不含密碼；systemd unit 已設定）
- 手機需先裝 CA：`certs/ca/rootCA.pem`（Android：設定→安全性→安裝憑證；iOS：裝描述檔→憑證信任設定）
- ⚠️ Windows IP 變更要重發憑證：`scripts/iconAgent/mkcertSetup.bat` 改 IP 後執行

## 目錄
- `aiTutor/` — 程式（執行本體在 WSL `~/dev/ai-tutor`；改完跑 `scripts/iconAgent/sync.sh` 同步）
- `scripts/iconAgent/` — downloadModels.sh / downloadMsBase.sh / mkcertSetup.bat / sync.sh
- `doc/` — 本文件
- `certs/` — HTTPS 憑證（葉憑證 `192.168.1.111+2.pem`，效期至 2028-12）；**不入庫**（含 CA 私鑰），用 `scripts/iconAgent/mkcertSetup.bat` 重產

## 架構與功能
```
瀏覽器(麥克風/喇叭, wss) ⇄ FastAPI ⇄ Silero VAD(自動斷句) → faster-whisper(STT)
   → LM Studio/llama-server(LLM, OpenAI 相容) → edge-tts/Qwen3-TTS(逐句)
```
- **免按鍵對話**：VAD 900ms 靜音斷句；**雙保險插話打斷**（前端本地音量偵測即停 + 伺服器回合取消），等你講完再回應
- **口語/顯示分流**：LLM 串流分兩類事件——口語句子（聊天氣泡+朗讀）與 code/math 區塊（輸出面板，不朗讀）；程式碼/公式內容已修正「逐 token 換行」問題
- **📟 輸出面板**：程式碼（多行等寬、卡內捲動）+ 數學（KaTeX）；每卡 **⧉ 複製**（Markdown/LaTeX 語法）
- **對話介面**：說話者氣泡（你/助教）、Markdown（marked+DOMPurify）＋ LaTeX（KaTeX）、串流先純文字、結束才完整渲染
- **⚙️ SOUL**：名稱/語音(6 種 edge-tts)/系統提示詞即改即生效；存 `backend/soul.json`；API `GET/PUT /api/soul`
- **即時搜尋**：問題含「最新/新聞/價格/202X…」自動 DuckDuckGo(ddgs) 搜尋 → jina reader(r.jina.ai) 讀全文 → 完整回答（max_tokens 1000）；每天注入日期
- **口語化約定**（每回合注入 system）：程式碼/公式放區塊（不朗讀），說出口的用白話概念（例：不要唸陣列字面值，說「建立一個含五個數字的陣列」）

## 音色參考（聲音克隆）
- ✅ 小助參考音：`aiTutor/voices/tutor_ref.wav`（13s, 16kHz，2026-09-10 錄製）＋完整版 `s2s-24928/voices/tutor_ref_full.wav`(25s)
- 對應 ref_text 已寫入 `s2s-24928/characters.json`（小助）
- 想換聲線：錄 5-15 秒「你好，我是小助…」→ 取代 tutor_ref.wav + 更新 ref_text 即可

## 模型進度（放 D 槽）
- faster-whisper large-v3-turbo ✅ `/mnt/d/hf-cache`
- Qwen3-TTS-12Hz-1.7B-Base ✅ 4.3GB `/mnt/d/models/qwen3-tts-base`（24928 用）
- Qwen3-TTS CustomVoice 🟡 ~3.8GB `/mnt/d/hf-cache`（本瀏覽器版切 qwen 用）
- Qwen3-14B Q4_K_M 🟡 ~9GB 下載中 `/mnt/d/llama-b9828-bin-win-cuda-13.3-x64/models/`（llama-server 大腦，LM Studio 掛掉也不怕）

## 啟動指令（WSL）
```bash
cd ~/dev/ai-tutor
TUTOR_PASS='<密碼>' HF_HOME=/mnt/d/hf-cache TTS_BACKEND=edge \
LLM_BASE_URL=http://172.17.64.1:1234/v1 LLM_MODEL=gemma-3-12b@q4_k TUTOR_MODE=vue3 \
~/.venvs/chatterbox/bin/python -m uvicorn backend.server:app --host 0.0.0.0 --port 8765 \
  --ssl-certfile /mnt/d/dev/CyborAssistant/certs/192.168.1.111+2.pem \
  --ssl-keyfile /mnt/d/dev/CyborAssistant/certs/192.168.1.111+2-key.pem
```
（正式切本地 TTS：`TTS_BACKEND=qwen`；大腦換 llama-server：`LLM_BASE_URL=http://172.17.64.1:8090/v1`）

## 疑難排解
- **⚠️ 改程式要改哪一份**：執行中的本體是 WSL `~/dev/ai-tutor`（systemd `WorkingDirectory`），
  repo 的 `aiTutor/` 只是**同步副本**（git 用）。只改 repo 那份**不會生效**。
  改完 live 後跑 `scripts/iconAgent/sync.sh` 同步過來再 commit；`sync.sh` 會擋掉「repo 比 live 新」的情況
  （那是改錯邊的訊號），確定要覆蓋得加 `--force`。
- **顯存與 CyborAssistant 的數位人口型互搶**（同一張 24GB 卡，實測）：
  `gemma-3-12b@q4_k` 常駐約 **8.3GB**、本服務的 whisper 約 **2.5GB**（`device=cuda/float16`）、
  口型服務約 2.4GB、CyborAssistant 後端約 5.6GB。全部同時在線時剩不到 1GB →
  數位人口型渲染從 1.2 秒掉到 1.9 秒（更早還發生過 47 秒／卡住）。
  可調的旋鈕（環境變數，改完 `systemctl --user restart cybor-agent`）：
  | 設定 | whisper 顯存 | 語音辨識（3.8 秒語音） |
  |---|---|---|
  | `WHISPER_DEVICE=cuda` + `WHISPER_COMPUTE=float16`（原本） | ~2.5GB | ~3.3 秒 |
  | `cuda` + `int8_float16`（**目前預設**） | 略省 | 快 |
  | `cpu` + `int8` | **0**（省 2.2GB，口型回到 1.24 秒） | ~4.8 秒（慢） |
  另外 `lmstudio-idle-unload.timer` 會在兩個助理都沒用 LLM 時自動把 gemma 放掉（每 5 分鐘檢查）。
- **講完話卻一直不回、狀態卡在「聽到你說話…」**：句尾是 silero VAD 判定，需要約 0.9 秒靜音；
  吵雜環境或手機喇叭回音可能永遠等不到。已加保險：連續說話超過 `VAD_MAX_UTTERANCE_S`（預設 20 秒）
  沒偵測到句尾就強制收句並回應，日誌會印 `[ws] 連續說話超過 20s 未偵測到句尾 → 強制收句`。
  若常常發生，優先戴耳機（避免喇叭回音被麥克風收進去）。
- **重啟後「第一次」語音對話好像沒反應**：whisper 是第一次用到才載入（冷載入實測 9～90 秒，狀態會停在
  `hearing`）。已加啟動預載（`server.py` 的 `_warmup_models`），服務起來後日誌會先出現
  `[warmup] whisper 預載完成` / `[warmup] TTS 預載完成`，之後第一次對話就和之後一樣快。
- 想看 VAD 與音訊事件：service 加 `Environment=DEBUG_WS=1` 再重啟，日誌會印
  `[ws] 收到音訊 2.0s rms=…`、`[ws] VAD start/end @ …`（排查「講完沒反應」很有用）。
  **目前 `cybor-agent.service` 已常駐開啟**，排查完可移除那一行。
- 對外網址用 HTTP Basic 登入：手機若用 LINE／Discord 內建瀏覽器可能不跳帳密視窗（看起來像沒回應），
  改用 Safari／Chrome 開啟即可；要像 CyborAssistant 一樣改成網頁登入表單也可以做。

## 待辦
- [ ] Qwen3-14B 下載完成 → 測試 llama-server 當獨立大腦
- [ ] TTS 切 Qwen3-TTS 本地（REF_AUDIO = `voices/tutor_ref.wav` 已就緒，錄 5-15 秒可重錄換聲線）
- [ ] s2s WebSocket 路線（freedidi 24928 複刻）→ 見 `D:\dev\CyborAssistant\doc\README.md`
