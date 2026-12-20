# CyborAssistant — 本地即時語音數位人（24928 複刻）

把零度解說「本地 AI 賽博女友」教學（freedidi 24928）複刻成**可公開存取的即時語音數位人**：
語音進、語音出，加上會對嘴的數位人畫面，可在手機瀏覽器對話。

| 項目 | 內容 |
|---|---|
| 對外網址 | **https://amy.hackmad.net**（Cloudflare Tunnel → WSL:8766） |
| 登入 | 網頁登入表單，帳號 `Shaun`，密碼由環境變數 **`AMY_PASS`** 提供（不寫在程式碼裡） |
| Manual（操作說明） | [`doc/manual.md`](doc/manual.md)（使用者版） |
| 技術文件 | [`doc/README.md`](doc/README.md)（架構、踩坑、進度） |
| Plan（開發進度） | [`doc/plan.md`](doc/plan.md)（優先順序、驗收與進度紀錄） |
| 相關專案 | [CyborAgent](https://github.com/AWEOFIJ/CyborAgent)（自研 8765 瀏覽器助教） |
| related  | [org](https://github.com/115NCHUAIOT/CyborAssistant.git) |

## 目前開發目標（尚未完整驗收）

沿用三個角色模板，目標是使用 RTX 4090 執行真正的 MuseTalk 人臉嘴部重繪，讓人像與播放語音同步動作；CPU／Web Audio RMS 嘴部開合僅為回退，不能代替此驗收。LLM 可用遠端、CPU 或較小模型，以顯存優先供口型使用。目標是逐句回覆／逐句合成，送出訊息到首段語音 ≤1.5 秒，並支援表情、麥克風 VAD／STT 及角色點擊／拖曳；待機動作可預先製作。現況與未完成項目見 [`doc/plan.md`](doc/plan.md) 和 [`doc/avatar.md`](doc/avatar.md)。

## 對外鏈路
```
瀏覽器 ──https──> Cloudflare 邊緣 ──tunnel──> WSL:8766（demo 前端＋登入＋WS 代理）
                                              └─ /v1/realtime  → WSL:8770（s2s realtime 後端）
                                                                 → LLM(LM Studio) + whisper(STT) + Qwen3-TTS
                                              數位人： /api/avatar/* → WSL:8771（MuseTalk CUDA 口型）
```

| systemd --user 服務 | 內容 | 埠 |
|---|---|---|
| `cybor-assistant-web` | 官方 demo UI ＋ 登入 ＋ WS/avatar 代理 | 8766（公開入口） |
| `cybor-assistant-backend` | `s2s_pipeline.py --mode realtime` | 8770（僅本機） |
| `cybor-assistant-avatar` | 數位人口型（MuseTalk CUDA） | 8771（僅本機） |
| `cloudflared-cybor` | Cloudflare Tunnel | — |

## 目錄
```
doc/README.md                 技術文件（架構、取捨、踩坑總表）
doc/manual.md                使用者操作說明
proj/backend/s2s/             語音管線、LLM 與 Realtime API
proj/backend/service.py       FastAPI 數位人服務（待機影片 ＋ MuseTalk 口型）
proj/webUI/public/            靜態頁面、樣式、角色設定與共用圖片
proj/webUI/src/               Node 前端進入點與功能模組
proj/webUI/server/            FastAPI 網頁服務、登入、代理與 Python 測試
proj/webUI/tests/             Node 前端測試及手動瀏覽器檢查
proj/integrations/            選用整合（目前為空）
script/                       安裝/啟動腳本、憑證產生、venv 依賴清單
```

## 客製摘要（相對上游）
- **`proj/backend/s2s/`**（上游 `huggingface/speech-to-speech` @ `788135e`）：
  `s2s_pipeline.py`、`TTS/qwen3_tts_handler.py` 兩檔改動（逐字稿配對、角色音色註冊），
  新增 `characters.json`、`voice_registry.py`、`voices/`（參考音＋逐字稿）。
- **`proj/webUI/`**（上游 v1.0.0）：網頁登入（表單＋簽章 cookie）、
  `/v1/realtime` WS 代理（含 subprotocol 轉發與 WS 端認證）、`/api/avatar/*` 代理、
  人像選擇列、口型影片與聲音同步（iOS 相容）。
- **`proj/backend/service.py`**：數位人服務，使用 `proj/webUI/public/assets/avatars/` 的圖片與 CUDA MuseTalk。

啟動腳本會載入 `proj/backend/s2s/.env`。此檔為受信任的 shell 格式設定（會由 Bash 執行），請只使用自己信任的內容；可用 `CYBOR_ENV_FILE` 指定其他檔案。檔案中可設定 `LLM_BASE_URL`、`LLM_MODEL`、`OPENAI_API_KEY`，亦支援既有的 `base_url`、`model_name`、`api_key` 欄位；明確設定的大寫欄位優先。`.env` 及其變體已加入 Git ignore，不應提交金鑰。

## 安裝（WSL）

以下為既有安裝範例，不代表目前環境已備妥。MuseTalk 官方建議 Python 3.10／PyTorch 2.0.1／CUDA 11.8，本專案指定 Python 3.12／PyTorch 2.14／CUDA 13；相容性尚待實測，勿視為已驗證的安裝組合。現況與驗收條件見 [GPU 口型狀態](doc/avatar.md#目前-gpu-口型狀態與驗收2026-12-08)。
```bash
# 1. venv（後端/前端、數位人）
uv venv ~/.venvs/s2s --python 3.12
uv pip install --python ~/.venvs/s2s/bin/python -r script/requirements-s2s.txt
uv venv ~/.venvs/musetalk --python 3.12
uv pip install --python ~/.venvs/musetalk/bin/python -r script/requirements-musetalk.txt

# 2. 模型（需自行下載，不入庫）
#    whisper large-v3-turbo → /mnt/d/hf-cache         （bash script/download_models.sh）
#    Qwen3-TTS-12Hz-1.7B-Base → /mnt/d/models/qwen3-tts-base （bash script/download_ms_base.sh）
#    MuseTalk 權重 → /mnt/d/models/musetalk             （見 doc/README.md 的 sha256 驗證說明）
#    LLM：LM Studio 載入 gemma-3-12b@q4_k（WSL 連 172.17.64.1:1234）

# 3. 前端依賴（demo 靜態頁需要的 UMD bundle）
cd proj/webUI && npm ci

# 4. 內網憑證（Windows 上執行；mkcert.exe 需自行下載）
script\mkcert_setup.bat
```

## 手動啟動（前景測試）
```bash
bash script/run_s2s_websocket.sh                 # 語音管線（websocket 模式，8900 角色面板）
# 啟動網頁端之前，先在本機 shell 設定 AMY_PASS
AMY_USER=Shaun bash script/run_web.sh
AVATAR_LIPSYNC_MODULE="$HOME/dev/ai-girlfriend/avatar/lipsync_cuda.py" bash script/run_avatar.sh
```

啟動腳本會依腳本位置尋找專案。使用 `S2S_PYTHON` 和 `S2S_TTS_MODEL_DIR` 指定現有的 Python 與 Qwen3-TTS 模型目錄。數位人服務使用 `AVATAR_PYTHON` 和 `AVATAR_LIPSYNC_MODULE` 指定現有的 Python 與外部口型引擎。需要啟用數位人時，在 Web 啟動環境設定 `AVATAR_URL=http://127.0.0.1:8771`。缺少數位人服務時，前端保留角色照片及語音播放。

### 選用 Edge TTS（CPU）

Edge TTS 會將待合成文字傳送到 Microsoft 的線上語音服務。這是獨立的語音選項，不使用角色的 Qwen3 參考音；預設聲音為台灣中文 `zh-TW-HsiaoChenNeural`，可用 `EDGE_TTS_VOICE` 覆寫。尚未確認它是否為所稱的「小倩」，也不會隨角色自動切換聲音。請在專案 Python 環境安裝 `script/requirements-edge-tts.txt`，再以以下方式選擇：

```bash
S2S_TTS_MODE=edge bash script/run_s2s_websocket.sh --mode realtime
```

語音以每個文字片段為單位合成，收到完整 MP3 後轉為 16 kHz PCM，並非 MP3 邊接收邊播放。此選項不需要 Qwen3 模型或 GPU，但完整語音管線仍需其他已設定的依賴和模型。可先獨立測試服務：

```bash
"$S2S_PYTHON" -m edge_tts --voice zh-TW-HsiaoChenNeural --text '你好，這是一段語音測試。' --write-media /tmp/cybor-edge-test.mp3
```

目前實作已通過模擬與本機音訊解碼測試；本執行環境對 `speech.platform.bing.com` 的連線遭限制，尚未取得實際服務音訊。

在 Web 啟動環境設定 `BLOCKCHAIN_PUBLIC_SUMMARY_URL` 後，語音 demo 會顯示唯讀的區塊鏈公開摘要，包含事件總數、摘要產生時間和最近的錨定資訊。若跨來源部署，摘要服務須允許 demo 來源的 CORS 請求。

語音對話的公開摘要工具目前停用：後端可能在工具結果抵達前就將模型文字送往語音合成，無法保證先查詢再發言。OpenAI 相容語音後端對辨識到的區塊鏈摘要、上鏈或錨定狀態問題，在呼叫模型之前直接回答無法查證；一般感測器對話不觸發此處理。此文字規則無法涵蓋所有語言、改寫、代詞追問或語音辨識錯誤，也不涵蓋其他模型後端或直接連接第三方即時服務；因此不能保證所有狀態問題都被攔截，請勿依賴語音回答確認狀態或個人紀錄。真實語音與模型行為尚未驗證。

`OpenApiModelHandler` 可由可信任的程式碼在 `setup` 注入同步 `summary_provider`，並在發言前驗證版本、數量、錨定欄位與五分鐘內的時間戳，再以固定繁體中文回覆；缺少資料或驗證失敗時仍回答無法查證。此介面不接受使用者提供的網址，也不會將交易雜湊或其他原始欄位送入模型。現有啟動流程尚未提供此 provider，瀏覽器的 `BLOCKCHAIN_PUBLIC_SUMMARY_URL` 不會設定語音後端。要啟用實際查詢，仍需可信任的後端資料來源及可防止 DNS 重綁、私人位址存取和重新導向的網路限制；目前沒有新增伺服器端遠端請求。

畫面使用 `proj/webUI/blockchain-public-summary.mjs` 的 `fetchBlockchainPublicSummary()` 取得公開事件摘要。摘要產生時間超過五分鐘、未來時間、格式錯誤或無法取得時顯示無法取得；彙總資料不能證明任何個人的資料是否已上傳或上鏈。網址可使用 HTTPS 網站根網址或完整的 `/api/v1/integration/public-summary` 路徑，且不得包含帳密、查詢參數或片段。HTTP 僅供本機開發使用，主機限 `localhost`、`127.0.0.1` 或 `[::1]`。瀏覽器請求不帶憑證或來源頁面資訊並停用快取；摘要服務及其網路供應商仍可看到使用者的 IP 位址。工具不向模型提供網址、交易雜湊、個資或私人原始資料。

## 內網 HTTPS 試跑（不變更公開 Tunnel）

目前此主機的 Wi-Fi 私有 IPv4 是 `192.168.1.109`（DHCP 可能變動）。數位人要在手機瀏覽器取得麥克風權限，內網頁面必須走 HTTPS；以下前端只綁指定的私有 IP，不綁 `0.0.0.0`。

1. 產生本機 LAN CA 與 IP 憑證（私鑰保存在 `~/.local/share/cyborassistant-lan/`，不入庫）：
   ```bash
   LAN_IP=192.168.1.109 bash script/create_lan_tls.sh
   ```
2. 將 `~/.local/share/cyborassistant-lan/ca.crt` 安裝為信任 CA 到每部要測試的手機／電腦。只分享 `ca.crt`；不要複製 `ca.key` 或 `server.key`。
3. 另一個終端啟動網頁端；登入密碼由終端隱藏輸入，不要放在命令列或聊天：
   ```bash
   read -rsp 'AMY_PASS: ' AMY_PASS; echo; export AMY_PASS LAN_IP=192.168.1.109
   bash script/run_web_lan_https.sh
   ```
4. DeepSeek 後端在另一個終端啟動（Key 隱藏輸入、不寫入 repo）：
   ```bash
   read -rsp 'DeepSeek API key: ' DEEPSEEK_API_KEY; echo; export DEEPSEEK_API_KEY
   bash script/run_s2s_deepseek.sh
   ```
5. 在同一 Wi-Fi 網路打開 `https://192.168.1.109:18766`。DeepSeek 只負責文字 LLM；STT、Qwen3-TTS 與 MuseTalk 仍是本機元件。若 UFW 啟用且阻擋連線，需由管理員加一條僅允許 `192.168.1.0/24` 到此主機 `18766/tcp` 的規則；本次不改防火牆或公開 Tunnel。

DeepSeek 設定由 `S2S_LLM_PROVIDER=deepseek`、`DEEPSEEK_API_KEY`、可選的 `DEEPSEEK_MODEL` 控制；預設使用 `deepseek-flash`，API base URL 為 `https://api.deepseek.com`。沒有 key 時後端會在啟動時停止並提示變數名稱，不會輸出 key。

## 管理指令
```bash
systemctl --user restart cybor-assistant-backend cybor-assistant-web cybor-assistant-avatar
journalctl --user -u cybor-assistant-backend -f
curl -s http://127.0.0.1:8771/health            # 數位人服務健康檢查
```
（環境變數都在 `~/.config/systemd/user/cybor-assistant-*.service`；後端載入模型需 80–100 秒。）

## 手動瀏覽器檢查
Playwright 手動檢查腳本集中在 `proj/webUI/tests/manual/`，與 `tests/` 內自動化單元測試分開。CyborAssistant 登入檢查需要 `AMY_PASS`；執行前請設定環境變數，不要把密碼直接寫進命令列：
```bash
read -rsp 'AMY_PASS: ' AMY_PASS; echo; export AMY_PASS
PATH=~/.nvm/versions/node/v24.14.1/bin:$PATH node proj/webUI/tests/manual/avatar-e2e-check.mjs
```

## 需要自行準備、不入庫的東西
- `certs/`：憑證與 **CA 私鑰**（用 `script/mkcert_setup.bat` 重產）
- `script/mkcert.exe`：第三方二進位，自行下載（見 `.gitignore` 註解）
- `proj/webUI/node_modules/`（`npm ci` 還原）、`proj/.runtime/`（待機影片等執行期產物）
- `.env` 等本機機密設定
- `proj/backend/s2s` 原為上游 clone 的 linked worktree，為建立獨立 repo 已移除該連結
  （上游來源與還原方式見 `doc/README.md`）
