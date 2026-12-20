# ai-fitness-coach 整合 Plan（v4 — icon 分支整合、PC/mobile UX 與 Cloudflare D1）

> 目標：**整合開發直接在 `icon` 分支進行**——把三個功能分支合併進 `icon`，補齊 AI 人像即時回應、各數據視窗與 Agent 資料視窗，PC + mobile 響應式前端；完成後 `icon` → PR 到 `dev` → `main`。
> 技術棧：**主後端 Python（FastAPI）／前端 JavaScript（Vanilla JS）／Cloudflare D1（SQLite 相容）／本機 GPU 人像服務**。
> 合併流程遵循 `readme.md`；本次整合分支改為 `icon`（readme 已同步更新）。

---

## 1. 分支現況盤點

| 分支 | 範圍（負責人） | 相對 main 規模 | 關鍵內容 |
| --- | --- | --- | --- |
| `main` / `dev` | 文件基線 | 僅 docs | `readme.md`、`design.md`、proposal |
| `codex/weather-route` | 天氣、定位、地圖路線（weather，怡禎） | 71 檔、+7363 | 根 `app.py`、`backend/app/main.py`（FastAPI 主入口）、outdoor services、`web/` 頁面與 Leaflet、tests |
| `feat/food-calories` | 拍照、食物熱量（food，允柔） | 28 檔、+4995 | `backend/app/{repositories,services,workers,schemas}/food*`、`food_app.py`、`web/food.html`、migrations、tests |
| `feat/nutrition-mcp` | 營養菜單、資料庫 / MCP（nutrition，順陞） | 25 檔、+1767 | `nutrition/` 子樹（api、db、service、MCP server、migrations、seeds、tests） |
| `icon` | **本次整合開發分支**（Shaun） | = main 起點（a951fe0） | 由上述三個分支合併 + 人像/視窗整合新增 |

倉庫目前仍追蹤來源快照：`CyborAgent-main/`（對話框）、`CyborAssistant-main/`（人像，即 `Asststant`）；僅供比對，不作執行入口。新增 `.gitignore` 規則不會取消已追蹤檔案。

---

## 2. 本次整合的功能範圍

| # | 功能 | 來源分支 / 專案 | 狀態 |
| --- | --- | --- | --- |
| F1 | AI 人像即時回應（說話、動作、對話框） | CyborAssistant（`Asststant`） | 整合新增（§4.1） |
| F2 | 數據視窗：地圖路線、大眾便利設施（便利商店、診所、藥局、警局等） | `codex/weather-route` | 合併後接前端視窗（§4.2） |
| F3 | 數據視窗：運動步數、距離、天氣 | `codex/weather-route` | 合併後接前端視窗（§4.2） |
| F4 | 數據視窗：使用者上傳相片，諮詢食物營養與卡路里 | `feat/food-calories` + `feat/nutrition-mcp` | 合併後接前端視窗（§4.2） |
| F5 | 資料視窗：Agent（工具呼叫、結果紀錄、模型用量） | 整合新增 | §4.3 |
| F6 | 天氣功能 | `codex/weather-route`（weather） | 已含於 F2/F3 |
| F7 | 食物卡路里 | `feat/food-calories`（food） | 已含於 F4 |
| F8 | 食物營養 | `feat/nutrition-mcp`（nutrition） | 已含於 F4 |

---

## 3. 合併執行步驟（→ icon）

### 3.1 順序

1. `icon` ← `codex/weather-route`（最大、含主 FastAPI 入口與 web 骨架，先合入當底座）
2. `icon` ← `feat/food-calories`
3. `icon` ← `feat/nutrition-mcp`

> 直接在 `icon` 上 merge（`git merge <branch>`），每合一個跑驗收（§3.2）並 commit 一次；全完成後 `icon` → PR 到 `dev`。

### 3.2 每步驗收（最小集）

- `git diff --check` 通過、無衝突標記殘留。
- 後端可啟動：venv + `pip install -r requirements.txt` + `cp .env.example .env`，`uvicorn backend.app.main:app`（或根 `app.py`）回 `/health` 200。
- 各模組 tests 可跑：`tests/`（codex）、`tests/test_food_calories.py`、`nutrition/tests/test_nutrition.py`。
- 前端：`web/index.html` 導覽能進到各頁（weather/outdoors/food/nutrition）。

### 3.3 預期衝突點

| 檔案 | 原因 | 解法 |
| --- | --- | --- |
| `requirements.txt` | 各分支都改 | 取並集，按模組分組註解；nutrition 獨立清單不動 |
| `.gitignore` | 各分支各加行 | 取並集；補 `CyborAgent-main/`、`CyborAssistant-main/` 忽略 |
| `web/index.html` / 導覽 | 各分支加入口頁 | 保留 codex 導覽骨架，food / nutrition 同模式掛入 |
| 根 `app.py` / `backend/app/main.py` | food 有獨立 `food_app.py` | 統一掛 router；獨立入口保留供本機除錯 |

### 3.4 衝突處理原則

- 負責人模組內部邏輯不改，主整合只做「掛上去」。
- 共用契約（API 路徑、回傳欄位、資料表）變更需在 commit/PR 說明。

### 3.5 合併後主 app 結構

```
app.py / backend/app/main.py
├── router: coach          （backend/app/coach/api.py）
├── router: outdoors       （backend/app/api/outdoors.py）
├── router: location       （backend/app/services/windows_location.py）
├── router: food           （feat/food-calories 路由）
├── router: nutrition      （nutrition/backend/nutrition/api.py）
├── router: auth           （新增，§5.3）
├── router: chat           （新增，§5.4：本地 LLM / DeepSeek 分流）
├── router: avatar-proxy   （新增，§5.5：轉發 /api/avatar/* 到本機 GPU 服務）
└── repository adapter     （FastAPI → Cloudflare D1 Gateway；§5.2）
```

D1 Gateway 是部署於 Cloudflare Workers 的窄範圍資料 API，持有 D1 binding；Python FastAPI 只呼叫授權的業務端點，不直接連接本機 SQLite，也不傳任意 SQL。採用理由與官方 D1 proxy Worker 模式見 `design.md` §4.4。

---

## 4. 整合新增（合併完成後，在 icon 上開發）

### 4.1 AI 人像即時回應（F1）

- 來源：`CyborAssistant-main/`（`proj/avatar/service.py`、`proj/speech-to-speech/demo/ui/avatar.js`、`main.js`）；對話框參照 `CyborAgent-main/`（輸入、Markdown 消毒、VAD、STT→LLM→TTS、插話）。
- 依 design.md §4.2/§4.3 搬移：
  - 前端 → `web/src/components/avatar/`（待機、口型播放佇列、取消、同段音訊備援；根容器 + 生命週期，移除固定全域 ID）。
  - 口型服務 → `avatar_service/`（獨立 Python 程序 + 獨立依賴清單，GPU 權重不入 Git）。
  - 語音 → 一條教練回答管線：本地 LLM → TTS → 口型，停用重複 s2s 推理；`/v1/realtime`（24 kHz PCM16）與舊 `/ws`（16 kHz）經 adapter 統一為 design.md §8.3 事件。
- 即時回應要求：可隨時停止/插話；口型與音訊同段；降級模式（GPU 不可用）人像靜止、對話走 DeepSeek（§5.4）。

### 4.2 數據視窗（F2–F4）

| 視窗 | 內容 | 資料來源 |
| --- | --- | --- |
| 地圖與設施 | 路線地圖（Leaflet）、當前定位、附近大眾便利設施分類列表＋地圖標記：**便利商店、診所、藥局、警局**等 | codex 分支 outdoors/facilities API（政府資料 + Geoapify 等既有來源，不新增來源） |
| 運動數據 | 步數、距離、天氣（含資料時間與來源標籤） | codex 分支 routes/weather/location API |
| 食物營養 | 相片上傳 → 辨識結果卡片（食物、份量、卡路里、營養素、估計範圍與限制）→ 修正後保存；營養菜單建議 | food 分支 food API + nutrition 分支 nutrition API |

- 每個視窗有 loading / empty / error 三態；資料視窗顯示資料時間戳與來源（design.md §5.2 規範）。
- 照片直傳上限與授權流程依 design.md §7.3。

### 4.3 Agent 資料視窗（F5）

- 顯示教練 Agent 每回合：工具呼叫名稱、參數摘要、結果、狀態（執行中/成功/失敗）、模型用量與剩餘預算（design.md §6.5）。
- 資料來源：design.md §8.3 WebSocket 事件（tool_call/tool_result/usage），前端只讀展示；不做後端新增寫入。

### 4.4 前端：PC + mobile（Impeccable 標準）

同一套 Vanilla JS 響應式 UI；兩種尺寸均有文字與語音輸入、語音輸出。人像是預設焦點，數據面板依對話與認證狀態顯示。

| 狀態 | PC | Mobile |
| --- | --- | --- |
| 初次開啟 | 首屏顯示 AI 人像與對話輸入；尚未對話時地圖／數據面板不搶首屏 | 預設顯示 AI 人像；對話框與數據視窗置於其下，向下捲動可到達 |
| 第一輪對話後 | 顯示地圖路線、設施、運動／天氣、飲食及 Agent 資訊視窗；Agent 面板顯示本回合工具與結果 | 保留人像在上方，數據／對話區可向下瀏覽；提供可觸控的區塊導覽 |
| Gmail 認證失敗 | 人像顯示「認證失敗」提示並保持靜止；可繼續 DeepSeek 對話 | 人像上顯示「認證失敗」並保持靜止；自動將焦點／畫面移至下方數據與對話區，並語音說明認證未通過 |
| Gmail 認證成功 | 啟用本機 GPU 人像待機、口型及即時動作 | 同 PC；保持可見的認證狀態與停止／插話控制 |

- 語音輸入：麥克風權限允許後可語音提問；支援瀏覽器語音辨識或現有 STT adapter，辨識中／失敗有明確狀態。文字輸入始終可用。
- 語音輸出：認證成功使用整合語音／口型管線；未認證時 DeepSeek 產生文字，由非 GPU 語音輸出朗讀，數位人像不動。
- Mobile（基準 375px 起）：單欄、safe-area-aware、固定操作不遮擋內容、觸控目標至少 44px；不依賴 hover。
- PC（基準 ≥1280px）：初始以人像／對話為主；對話開始後以人像與數據區並列，數據區可切換地圖、運動、飲食與 Agent。
- Impeccable 驗收：清晰視覺層級、正文可讀且對比足夠、統一設計 token、完整 loading／empty／error 狀態、鍵盤與觸控可達；實際在手機與桌面寬度檢查，不只做桌面縮放。

---

## 5. 人像認證架構（icon 整合後上線）

### 5.1 目標行為

| 狀態 | 人像 | 對話 |
| --- | --- | --- |
| **已認證**（8 位數碼驗證通過） | 本地 GPU 驅動、會動（口型／待機動畫） | 本地 GPU 管線（本地 LLM → TTS → 口型） |
| **未認證 / 認證失敗** | **不動作**（靜態人像並顯示認證狀態） | **DeepSeek API** 產生文字；語音輸入走非 GPU STT，語音輸出由非 GPU 語音朗讀；不觸碰本機 GPU |

### 5.2 部署（有限開放）

```
[Browser PC/mobile]
      │ HTTPS（公開網域）
      ▼
[Cloudflare Tunnel]  ← 只暴露主後端一個 hostname
      ▼
[FastAPI 主後端 :8000]
  ├─ /api/v1/auth/*     Gmail 白名單 + 8 位數碼
  ├─ /api/v1/chat       分流：已認證→本地 LLM；未認證→DeepSeek
  ├─ /api/avatar/*      反代轉發本機 GPU 服務
  ├─ repository adapter ── HTTPS + service auth ──┐
  └─ 靜態 web/                                     │
       ▼（loopback，不經 Tunnel）                  ▼
[本機 GPU 服務 :8100]                  [Cloudflare Worker D1 Gateway]
 本地 LLM + TTS + 口型（GPU）                       │ D1 binding
                                                   ▼
                                      [Cloudflare D1（SQLite 相容）]
```

- Tunnel 只開 `/`、`/api/v1/*`、`/api/avatar/*`、`/health`；GPU 8100 不上網。
- Cloudflare D1 是唯一權威資料庫（SQLite 相容），不使用 PostgreSQL 或本機正式 SQLite 檔；D1 經 Worker binding 存取。
- Python FastAPI 透過 D1 Gateway 的 allowlisted 業務操作存取資料；服務憑證只放本機後端與 Worker secret，瀏覽器永不取得。拒絕任意 SQL，使用參數化查詢。
- D1 保存帳號、session、驗證碼、業務資料與 job 狀態；照片檔案仍放本機私有媒體目錄，D1 只存 `image_ref`。
- 需驗證 D1 migration、外鍵、交易/batch、限流與備份匯出；本機單元測試可用本機 D1 模擬環境，不得把本機 SQLite 檔當正式 DB。

### 5.3 認證流程（Gmail 白名單 + 8 位數碼）

```
POST /api/v1/auth/request-code  { email }
  1. email 正規化 → 查白名單（env AUTH_EMAIL_WHITELIST）
     └─ 不在 → 403 EMAIL_NOT_ALLOWED
  2. 8 位隨機數字碼（secrets），以 D1 repository 存入 auth_codes：
     { code_hash, email, expires_at=+10min, attempts=0, consumed=false }
  3. 同 email 5 分鐘內重請 → 429
  4. Gmail SMTP 寄信（只含數字碼與期限）

POST /api/v1/auth/verify  { email, code }
  - 比對 hash（constant-time）；≥5 次失敗作廢該碼
  - 通過 → session（httpOnly，TTL 24h）＋一碼一用
  - 失敗 401 / 逾時 410
```

### 5.4 對話分流

- `POST /api/v1/chat`：已認證 → 本地管線（文字＋TTS＋口型 WS 串流）；未認證 → DeepSeek 產生文字，再由瀏覽器／非 GPU TTS 朗讀，GPU 零負載。認證失敗說明也必須可聽見，且不得啟動人像動作。
- `DEEPSEEK_API_KEY` 只存主後端 env，不上前端。

### 5.5 avatar service

- 獨立 FastAPI（:8100，綁 127.0.0.1/LAN）：`POST /v1/speak`、`GET /v1/idle`、`GET /health`。
- 主後端轉發前查 session，未認證 403。
- VRAM 共用：口型批次優先，切換時 `empty_cache()`；併發上限實測後寫死。
- 權重/素材不入 Git，另附版本與校驗值（design.md §4.2）。

### 5.6 環境變數（`.env.example` 只列鍵名）

| 鍵 | 用途 |
| --- | --- |
| `AUTH_EMAIL_WHITELIST` | Gmail 白名單（逗號分隔） |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | 寄碼 SMTP |
| `AUTH_CODE_TTL_SECONDS` | 數碼有效秒數（預設 600） |
| `AUTH_SESSION_TTL_HOURS` | session 時效 |
| `DEEPSEEK_API_KEY` | 未認證對話 |
| `AVATAR_SERVICE_URL` | 本機 GPU 服務（預設 http://127.0.0.1:8100） |
| `LOCAL_LLM_BASE_URL` | 本地 LLM 端點 |
| `D1_GATEWAY_URL` | Cloudflare Worker D1 Gateway 的服務端 URL |
| `D1_GATEWAY_SECRET` | FastAPI 呼叫 D1 Gateway 的服務認證；不可送到瀏覽器 |

---

## 6. Codex 輔助開發（Impeccable）

- 工具：`codex` CLI 0.179.0（`/usr/local/bin/codex`，model `gpt-6.1-terra`、reasoning high），repo 根目錄執行。
- 用法（每輪一小件，一事一輪）：

  ```bash
  # 例：在 icon 分支做地圖設施視窗
  codex exec -s workspace-write -C /home/sev/dev/aiFitnessCoach "依 plan.md §4.2/§4.4 實作設施數據視窗：Leaflet 標記＋分類列表（便利商店/診所/藥局/警局）。PC 初始以人像為主，開始對話後顯示數據面板；Mobile 初始顯示人像，認證失敗時顯示狀態並移至下方對話／數據區。支援文字與語音操作，遵循 Impeccable 驗收項。只改 web/src 相關檔案，不要動後端契約。"
  ```

- 每輪流程：codex 出 diff → 跑該模組 tests → 瀏覽器驗 PC + mobile 兩斷點 → 人工 review 才 commit（commit 格式遵循 readme）。
- 邊界：
  - 不改共用契約、不替他人模組做架構改動；改到就停下來回報。
  - 不 commit `.env`/權重/素材；不新增未列於 §5.6 的 env。
  - 一輪只改一個視窗/一個模組，diff 可完整 review。

---

## 7. Milestones

| # | 工作 | 驗收 |
| --- | --- | --- |
| M0 ✅ | `icon` 分支準備；readme、plan、design 更新整合範圍與架構 | UI 狀態、D1 決策與 Codex 流程已記錄 |
| M0.5 | 建立 D1 Gateway 最小 PoC：Worker binding、限縮業務端點、service auth、D1 migration；FastAPI repository 呼叫 | FastAPI 可經授權 Worker 建立／讀取測試資料；無任意 SQL；遠端憑證不進前端；wrangler local 與遠端 smoke test 可分別驗證 |
| M1 | 合併 `codex/weather-route` → icon（requirements 並集、導覽底座） | §3.2 全過；天氣/地圖頁可玩 |
| M2 | 合併 `feat/food-calories` → icon，掛入主 app 與導覽 | food 拍照→辨識→保存可跑 |
| M3 | 合併 `feat/nutrition-mcp` → icon，掛入主 app 與導覽 | 菜單查詢/保存可跑；MCP stdio 可初始化 |
| M4 | 數據視窗 ×3（地圖設施／運動數據／食物營養）＋ PC/mobile 響應式（§4.2、§4.4） | PC 初始人像、對話後出現數據；手機初始人像、認證失敗顯示提示並自動移至下方區域；PC/mobile 均通過 Impeccable 驗收 |
| M5 | Agent 資料視窗（§4.3） | 工具呼叫/結果/用量即時顯示 |
| M6 | 人像模組搬入（§4.1）＋即時回應對話框（停止/插話） | 口型與音訊同步；降級模式驗收 |
| M7 | auth（§5.3）＋ chat 分流（§5.4）＋ avatar service 打包（§5.5） | 未認證：人像靜止＋DeepSeek 文字與非 GPU 語音；已認證：本地管線；外掃 8100 不可達 |
| M8 | Cloudflare Tunnel 上線（只公開主 hostname 與允許 path） | 外網走通完整流程 |
| M9 | `icon` → PR 到 `dev`（附整合說明）→ 穩定後 `dev` → `main` | main 可展示；readme 更新整合結果 |

---

## 8. 風險與備註

- **VRAM 共用**：口型＋本地 LLM 同卡，一次一模型（Auto-Evict/TTL）；併發上限 M7 實測寫死。
- **Tunnel 單 port**：大檔串流走主後端轉發/分片，不直接公開 8100。
- **數碼安全**：8 位數字 10^8 空間，叠加白名單前置、5 分鐘限頻、5 次作廢、一碼一用；白名單極小可再降 6 位＋更嚴限頻（M7 前決定，預設 8 位）。
- **Gmail**：需兩步驟驗證帳號之 app password；日限額 ~500 封夠用。
- **DeepSeek key**：只存主後端 env。
- **參考目錄**：`CyborAgent-main/`、`CyborAssistant-main/` 未版控，M1 合入 .gitignore 後補忽略規則。
- 合併期間只動「掛接、requirements、導覽、.env.example」；改別人模組先說明。
