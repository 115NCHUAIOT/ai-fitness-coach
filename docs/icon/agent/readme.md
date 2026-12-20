# CyborAgent — 本地智慧助教（瀏覽器語音版）

自研的即時語音助教：WSL 跑 FastAPI，前端為 vanilla JS，內網 HTTPS 存取（8765）。
來源是「賽博女友」教學改造為**智慧助教**（問題解答、程式/數學教學）。
與 [CyborAssistant](https://github.com/AWEOFIJ/CyborAssistant)（零度 24928 複刻 ＋ 數位人）是**兩個獨立專案**。

| 項目 | 內容 |
|---|---|
| 存取（內網） | https://192.168.1.111:8765 |
| 存取（對外） | https://cybor.hackmad.net （Cloudflare Tunnel） |
| 登入 | HTTP Basic，帳號 `Shaun`，密碼由環境變數 **`TUTOR_PASS`** 提供（不寫在程式碼裡） |
| 執行本體 | WSL `~/dev/ai-tutor`；本 repo 的 `aiTutor/` 是同步副本 |
| 服務 | `systemctl --user restart cybor-agent`（詳見下方管理指令） |
| 完整文件 | [`doc/README.md`](overview.md) |

## 目錄
```
doc/README.md              架構、功能、模型、待辦
aiTutor/             程式碼同步副本（backend/ FastAPI、frontend/ 單頁前端、voices/ 參考音）
scripts/iconAgent/sync.sh             把 ~/dev/ai-tutor 同步到 aiTutor
scripts/iconAgent/downloadModels.sh  下載 faster-whisper large-v3-turbo
scripts/iconAgent/downloadMsBase.sh 下載 Qwen3-TTS-12B-Base（ModelScope）
scripts/iconAgent/mkcertSetup.bat    產生內網 HTTPS 憑證（Windows）
scripts/iconAgent/requirements-chatterbox.txt  WSL venv 依賴清單（實際匯出）
```

## 架構
```
瀏覽器(麥克風/喇叭, wss) ⇄ FastAPI ⇄ Silero VAD(自動斷句) → faster-whisper(STT)
   → LM Studio / llama-server(LLM, OpenAI 相容) → edge-tts / Qwen3-TTS(逐句朗讀)
```

## 安裝（WSL）
```bash
# 1. venv
python3.12 -m venv ~/.venvs/chatterbox
~/.venvs/chatterbox/bin/pip install -r scripts/iconAgent/requirements-chatterbox.txt

# 2. 模型（需先有 HF/ModelScope 連線；建議背景跑）
bash scripts/iconAgent/downloadModels.sh          # whisper large-v3-turbo → /mnt/d/hf-cache
bash scripts/iconAgent/downloadMsBase.sh         # Qwen3-TTS → /mnt/d/models/qwen3-tts-base

# 3. 內網憑證（Windows 上執行；mkcert.exe 需自行下載，見 .gitignore 說明）
scripts\iconAgent\mkcertSetup.bat
```

## 啟動（前景測試）
```bash
cd ~/dev/ai-tutor
TUTOR_PASS='<你的密碼>' HF_HOME=/mnt/d/hf-cache TTS_BACKEND=edge \
LLM_BASE_URL=http://172.17.64.1:1234/v1 LLM_MODEL=gemma-3-12b@q4_k TUTOR_MODE=vue3 \
~/.venvs/chatterbox/bin/python -m uvicorn backend.server:app --host 0.0.0.0 --port 8765 \
  --ssl-certfile /mnt/d/dev/CyborAssistant/certs/192.168.1.111+2.pem \
  --ssl-keyfile /mnt/d/dev/CyborAssistant/certs/192.168.1.111+2-key.pem
```
未設 `TUTOR_PASS` 會直接拒絕啟動；設成空字串 `TUTOR_PASS=""` 為關閉驗證（僅限本機除錯）。

## 管理指令
```bash
systemctl --user restart cybor-agent      # 常駐服務（環境變數在 ~/.config/systemd/user/cybor-agent.service）
systemctl --user status  cybor-agent
journalctl --user -u cybor-agent -f
```

## 開發流程
程式在 WSL `~/dev/ai-tutor` 改 → 跑 `bash scripts/iconAgent/sync.sh` 把變更同步進本 repo 的 `aiTutor/` → commit。

## 需要自行準備、不入庫的東西
- `certs/`：mkcert 產的葉憑證與 **CA 私鑰**（`certs/ca/rootCA-key.pem`）→ 用 `scripts/iconAgent/mkcertSetup.bat` 重產
- 模型權重（`/mnt/d/hf-cache`、`/mnt/d/models/`）與 venv（`~/.venvs/`）
