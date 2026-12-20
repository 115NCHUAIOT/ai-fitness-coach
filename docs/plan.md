# ai-fitness-coach 整合 Plan（v5 — 本機 SQLite 驗收後再遷移 Cloudflare D1）

> 目標：整合三個功能分支（已本機合併至 `icon` 與 `dev`），完成 AI 人像即時回應、各數據視窗與 Agent 資料視窗及 PC／mobile 響應式前端。先完成本機 SQLite 部署、回歸測試與人工驗收；之後才進行 D1 遷移，穩定後再 PR 到 `main`。
> 本機開發與測試先使用 SQLite，測試通過並完成本機驗收後才開始 D1 遷移／部署；不使用 PostgreSQL。food、nutrition、weather 目前仍是獨立應用：food 使用 `config/.env.food.example` 的 `FOOD_DATABASE_PATH` 與 `DATA_DIR`，nutrition 預設 `NUTRITION_DB=sqlite` 並使用 `NUTRITION_SQLITE_PATH`，weather 不需要資料庫。nutrition 獨立版已有 D1 REST 支援；下文整合版 D1 Gateway 是尚未實作的未來設計，本機測試不使用。

> 技術棧：**主後端 Python（FastAPI）／前端 JavaScript（Vanilla JS）／SQLite（目前本機開發與測試；本機驗收後才以 Cloudflare D1 為目標）／本機 GPU 人像服務**。
> 合併流程遵循 `docs/readme.md`；本次整合分支改為 `icon`（readme 已同步更新）。

---

> **目前狀態（2026-12-20）：**M0–M3 的模組合併與路徑整理完成；M4/M5 仍屬部分完成，尚未通過完整人工驗收。本輪修正地圖深連結在非同步載入後未捲到地圖的問題，並將桌面文字／語音控制移至人像下方，右側保留資料視窗空間。隔離主應用在 1280×800、1440×900 桌面與 390×844、375×667 手機尺寸模擬中，地圖容器位於 iframe 可視範圍、無橫向溢位或瀏覽器錯誤；桌面文字／語音控制位於人像下方且資料面板不重疊，手機資料面板不遮住主語音按鈕。WebUI Node 測試 65/65 通過，`outdoors.js` 語法與 `git diff --check` 通過。仍待使用者實際確認。8766 現存程序沒有 `/map.html`、`/map-assets` 或 `/api/v1/areas`（均回 404），因此不是整合地圖的驗收入口；隔離整合測試使用 8767。文字送出在隔離環境中仍停用，未驗證麥克風、即時語音或實機手機。歷史紀錄有一次本機文字→回覆→TTS→Wav2Lip 播放成功，但不等於完整資料整合通過驗收；M6/M7 仍須依下列驗收條件重測。CyborAgent tutor runtime 仍是參考快照，未接入健身教練流程。

## 本地內網測試：即時互動開發紀錄（2026-12-20）

目標是讓內網測試者以文字或語音與既有可用人像互動，並在互動時看到地圖、運動距離、附近設施及食物營養資訊。此階段沿用本機 SQLite 與既有人像管線；D1 和公開部署不在本階段。

1. **互動入口（進行中）**：主頁載入時即向瀏覽器要求定位，顯示結果並在失敗時提供重試；定位授權由瀏覽器決定，內網設備需 HTTPS。首次輸入非空文字、成功送出文字或開始語音回合時自動展開運動資料面板，以對話框進場動畫顯示；使用者收合後，再有新回合才重新開啟。面板可按需嵌入現有地圖，使用地圖原有距離及附近設施功能。保留飲食、營養獨立服務入口。人像回應沿用現有文字／語音管線，並未改變推論速度或保證延遲。
2. **資料整合（待完成）**：讓對話意圖及 Agent 工具結果即時驅動地圖、食物營養、距離和設施卡片，加入載入、空資料、失敗、來源及更新時間；串接獨立食物與營養服務的認證及資料，避免僅依賴連結。定位必須由使用者授權；資料未取得時不得虛構。
3. **內網端到端驗收（待完成）**：以主應用（`backend.main`）提供 HTTPS，讓測試設備信任本機 CA；驗證登入、安全 Cookie、WebSocket、麥克風與定位權限，以及各獨立服務的 HTTPS 與可達性。既有 `runWebLanHttps.sh` 僅啟動獨立 Assistant，不包含主應用地圖 API，不能視為整合驗收。記錄首字／首聲、面板及資料更新時間，測試中斷、插話、錯誤與 PC／手機版面，之後訂定並驗證延遲目標。

**初次瀏覽器驗收紀錄（2026-12-20，歷史快照）**：以主應用、隔離的暫存登入資料庫與 Chrome 無頭瀏覽器測試 1280×800 及 390×844；模擬授權定位成功，輸入文字後共用面板自動展開並載入地圖 iframe，未見頁面 JavaScript 錯誤。定位為模擬座標，尚未測真實設備權限或內網 HTTPS。當次 `/api/config` 未就緒，沒有產生 AI 回覆，不能驗收聲音／口型；手機展開面板會遮住人像。這是早期狀態快照；後續另有一次有限文字→TTS→Wav2Lip 瀏覽器播放紀錄（§8），兩者都不能單獨代表完整 M4–M7 驗收。

目前自動展開和地圖嵌入已實作；尚未做實機內網或 GPU 端到端驗收，食物／營養與 Agent 結果不會隨對話自動顯示。獨立食物／營養服務預設只監聽 loopback，從其他設備使用需另外配置安全的內網入口；HTTPS 主站不能直接依賴僅有 HTTP 的服務。

---

## 1. 分支現況盤點

| 分支 | 範圍（負責人） | 相對 main 規模 | 關鍵內容 |
| --- | --- | --- | --- |
| `main` / `dev` | 文件基線 | 僅 docs | `docs/readme.md`、`design.md`、proposal |
| `codex/weather-route` | 天氣、定位、地圖路線（weather，怡禎） | 71 檔、+7363 | `app/app.py`、`app/backend/main.py`（FastAPI 主入口）、outdoor services、`app/webUI/openStreet/` 頁面與 Leaflet、tests |
| `feat/food-calories` | 拍照、食物熱量（food，允柔） | 28 檔、+4995 | `app/backend/{repositories,services,workers,schemas}/food*`、`app/foodApp.py`、`app/webUI/foodCaleries/food.html`、migrations、tests |
| `feat/nutrition-mcp` | 營養菜單、資料庫 / MCP（nutrition，順陞） | 25 檔、+1767 | `app/nutrtion/` 子樹（api、db、service、MCP server、migrations、seeds、tests） |
| `icon` | **本次整合開發分支**（Shaun） | = main 起點（a951fe0） | 由上述三個分支合併 + 人像/視窗整合新增 |

倉庫目前仍追蹤來源快照：`app/icon/aiTutor/`（對話框）、`app/icon/`（人像，即 `Asststant`）；僅供比對，不作執行入口。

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
- 後端可啟動：根目錄執行 `python install.py`，需要時執行 `cp config/.env.example config/.env`，再於 `app/` 執行 `.venv/bin/python -m uvicorn backend.app:app`；本機 `GET /docs` 應回 200，地圖頁位於 `/map.html`。
- 各模組 tests 可跑：`tests/`（codex）、`tests/testFoodCalories.py`、`app/backend/nutrtion/tests/testNutrition.py`。
- 前端現況：主首頁使用 `app/webUI/icon/public/index.html`；`/map.html` 保留 weather/outdoors；運動資料面板連至獨立的 food/nutrition 服務。面板的自動展開、資料卡片與聊天後續流程仍屬目標。

### 3.3 預期衝突點

| 檔案 | 原因 | 解法 |
| --- | --- | --- |
| `config/requirements.txt` | 各分支都改 | 取並集，按模組分組註解；nutrition 獨立清單不動 |
| `.gitignore` | 各分支各加行 | 取並集；保留來源與資產，忽略執行時資料 |
| `app/webUI/openStreet/index.html` / 導覽 | 各分支加入口頁 | 保留 codex 導覽骨架，food / nutrition 同模式掛入 |
| `app/app.py` / `app/backend/main.py` | food 有獨立 `app/foodApp.py` | 統一掛 router；獨立入口保留供本機除錯 |

### 3.4 衝突處理原則

- 負責人模組內部邏輯不改，主整合只做「掛上去」。
- 共用契約（API 路徑、回傳欄位、資料表）變更需在 commit/PR 說明。

### 3.5 合併後主 app 結構

```
app/backend/app.py / app/backend/main.py
├── router: coach          （app/backend/coach/api.py）
├── router: outdoors       （app/backend/openStreet/api/outdoors.py）
├── router: location       （app/backend/openStreet/services/windowsLocation.py）
├── router: food           （feat/food-calories 路由）
├── router: nutrition      （app/backend/nutrtion/nutritionCore/api.py）
├── router: auth           （新增，§5.3）
├── router: chat           （新增，§5.4：本地 LLM / DeepSeek 分流）
├── router: avatar-proxy   （新增，§5.5：轉發 /api/avatar/* 到本機 GPU 服務）
└── repository adapter     （FastAPI → Cloudflare D1 Gateway；§5.2）
```

未來 D1 Gateway 規劃為部署於 Cloudflare Workers 的窄範圍資料 API，持有 D1 binding；遷移後 Python FastAPI 只呼叫授權的業務端點，不傳任意 SQL。採用理由與官方 D1 proxy Worker 模式見 `design.md` §4.4。

---

## 4. 整合新增（合併完成後，在 icon 上開發）

### 4.1 AI 人像即時回應（F1）

- 來源：`app/backend/icon/`（Avatar／S2S 後端）、`app/backend/icon/webServer/`（WebUI API 代理）、`app/webUI/icon/`（前端）；對話框參照 `app/icon/aiTutor/` 上游快照（輸入、Markdown 消毒、VAD、STT→LLM→TTS、插話）。
- 依 design.md §4.2/§4.3 搬移：
  - 前端 → `app/webUI/openStreet/src/components/avatar/`（待機、口型播放佇列、取消、同段音訊備援；根容器 + 生命週期，移除固定全域 ID）。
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

### 4.3.1 用途導向視窗（M4／M5 共用互動規則）

沿用舊 CyborAgent「數學回覆→自動展開輸出面板→填入並渲染 LaTeX」的互動模式，擴展成有明確用途的面板路由；不可只因任意訊息包含關鍵字就展開同一個泛用面板。

| 意圖類別 | 觸發例 | 目標視窗與結果 |
| --- | --- | --- |
| 地圖／戶外 | 附近、路線、天氣、設施、慢跑路線 | 戶外視窗；顯示實際地圖／路線／天氣／設施工具結果、來源與時間 |
| 活動／步數 | 步數、心率、運動紀錄、訓練 | 活動視窗；只有取得裝置或 API 資料才顯示，不得推算或虛構步數 |
| 食物／熱量 | 食物照片、餐點、熱量、卡路里 | 食物視窗；顯示實際分析、份量、修正及保存狀態 |
| 營養／菜單 | 營養、蛋白質、菜單、營養素 | 營養視窗；顯示 nutrition API/MCP 真實回應及確認／歷史狀態 |
| 數學／公式 | 數學、方程式、公式、求解、LaTeX | 數學視窗；取 assistant 回覆中的公式內容，以本機 LaTeX renderer 呈現並保留可複製原始碼 |
| Agent 追蹤 | 工具呼叫、工具結果、模型用量 | Agent 視窗；由實際 tool_call/tool_result/usage 事件填入（與一般聊天歷史分開） |

路由至少需測試：文字與完成的語音轉錄、否定句／引用關鍵字不誤觸、多意圖可切換相應分頁、未知或不明確輸入不開窗；每個視窗均有載入、空資料、錯誤、來源與更新時間狀態。地圖視窗須在非同步載入區域並顯示地圖容器後，將 `#map` 捲入 iframe 可視範圍，不可只載入控制項而把地圖留在視窗下方。桌面資料視窗錨定右側，文字／語音控制留在左側人像下方；手機視窗必須可觸控、可收合／切換，不遮住必要的語音停止及文字輸入控制。

### 4.4 前端：PC + mobile（Impeccable 標準）

同一套 Vanilla JS 響應式 UI；兩種尺寸均有文字與語音輸入、語音輸出。人像是預設焦點，數據面板依對話與認證狀態顯示。

| 狀態 | PC | Mobile |
| --- | --- | --- |
| 初次開啟 | 首屏以 AI 人像為主；文字輸入與語音啟動／停止控制置於人像及角色列下方，右側預留資料視窗空間 | 預設顯示 AI 人像；對話操作與數據視窗置於其下，向下捲動可到達 |
| 第一輪對話後 | 顯示地圖路線、設施、運動／天氣、飲食及 Agent 資訊視窗；Agent 面板顯示本回合工具與結果 | 保留人像在上方，數據／對話區可向下瀏覽；提供可觸控的區塊導覽 |
| Gmail 認證失敗 | 人像顯示「認證失敗」提示並保持靜止；可繼續 DeepSeek 對話 | 人像上顯示「認證失敗」並保持靜止；自動將焦點／畫面移至下方數據與對話區，並語音說明認證未通過 |
| Gmail 認證成功 | 啟用本機 GPU 人像待機、口型及即時動作 | 同 PC；保持可見的認證狀態與停止／插話控制 |

- 語音輸入：麥克風權限允許後可語音提問；支援瀏覽器語音辨識或現有 STT adapter，辨識中／失敗有明確狀態。文字輸入始終可用。
- 語音輸出：認證成功使用整合語音／口型管線；未認證時 DeepSeek 產生文字，由非 GPU 語音輸出朗讀，數位人像不動。
- Mobile（基準 375px 起）：單欄、safe-area-aware、固定操作不遮擋內容、觸控目標至少 44px；不依賴 hover。
- PC（基準 ≥1280px）：人像、角色選擇列及文字／語音操作置於左側同一欄；資料面板固定使用右側空間，不與對話操作重疊。
- Impeccable 驗收：清晰視覺層級、正文可讀且對比足夠、統一設計 token、完整 loading／empty／error 狀態、鍵盤與觸控可達；實際在手機與桌面寬度檢查，不只做桌面縮放。

---

## 5. 人像認證架構（icon 整合後上線）

### 5.1 目標行為

| 狀態 | 人像 | 對話 |
| --- | --- | --- |
| **已認證**（8 位數碼驗證通過） | 本地 GPU 驅動、會動（口型／待機動畫） | 本地 GPU 管線（本地 LLM → TTS → 口型） |
| **未認證 / 認證失敗** | **不動作**（靜態人像並顯示認證狀態） | **DeepSeek API** 產生文字；語音輸入走非 GPU STT，語音輸出由非 GPU 語音朗讀；不觸碰本機 GPU |

### 5.2 未來部署目標（本機驗收後，有限開放）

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
- 本機開發、部署與測試使用 SQLite；本機驗收後的部署目標以 Cloudflare D1 為權威資料庫，經 Worker binding 存取，不使用 PostgreSQL。
- Python FastAPI 透過 D1 Gateway 的 allowlisted 業務操作存取資料；服務憑證只放本機後端與 Worker secret，瀏覽器永不取得。拒絕任意 SQL，使用參數化查詢。
- D1 保存帳號、session、驗證碼、業務資料與 job 狀態；照片檔案仍放本機私有媒體目錄，D1 只存 `image_ref`。
- 需驗證 D1 migration、外鍵、交易/batch、限流與備份匯出；目前本機開發與測試使用 SQLite；D1 相容性及正式資料庫驗證留待本機驗收之後。

### 5.3 認證流程（Gmail 白名單 + 8 位數碼）

本機階段已實作 `/login`、`POST /auth/request-code`、`POST /auth/verify`、`GET /auth/status` 與 `POST /auth/logout`；驗證碼、session 雜湊及限流事件存在 `app/data/auth.db`。下列 local SQLite 行為是目前實作；Cloudflare D1 仍是本機驗收後的目標，未連線或遷移。

```
POST /auth/request-code  { email }
  1. 正規化並檢查 Gmail 格式；按 email 與來源 IP 做本機 SQLite 限流
  2. 僅白名單內地址會收到寄送；對外回應不揭露地址是否在白名單
  3. 8 位隨機數字碼以 AUTH_SECRET HMAC 後存 auth_codes，預設 10 分鐘到期
  4. Gmail SMTP over TLS 寄信；不記錄或儲存明文驗證碼

POST /auth/verify  { email, code }
  - 使用 SQLite 交易比對 HMAC；錯誤最多 5 次，逾時或用過的碼拒絕
  - 通過 → 產生隨機 session token，只存其 HMAC；預設 TTL 24h
  - Cookie 為 HttpOnly、SameSite=Strict、Secure 預設啟用；登出會刪除本機 session
```

必要白名單、`AUTH_SECRET` 或 Gmail SMTP 設定缺漏時 fail closed。主站與 assistant WebSocket 都需要同一 session；本機 HTTP 開發僅能在 loopback 明確設定 `AUTH_COOKIE_SECURE=false`。匿名 DeepSeek／非 GPU 語音降級仍屬後續設計，尚未實作。

### 5.4 對話分流

- `POST /api/v1/chat`：目標為已認證 → 本地管線（文字＋TTS＋口型 WS 串流）；未認證 DeepSeek／非 GPU 語音 fallback 尚未實作。當前本機主站尚未登入時導向登入頁，不能呼叫主站 API 或本機 GPU。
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
| `AUTH_SECRET` | 至少 32 字元隨機 HMAC 機密 |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | 寄碼 SMTP |
| `AUTH_CODE_TTL_SECONDS` | 驗證碼有效秒數（預設 600） |
| `AUTH_SESSION_TTL_HOURS` | session 時效（預設 24） |
| `AUTH_COOKIE_SECURE` | Secure cookie；loopback HTTP 開發需明確關閉 |
| `AUTH_PUBLIC_ORIGIN` | TLS 反向代理對外 origin |
| `AUTH_DB_PATH` | 本機 SQLite auth DB 路徑（預設 `app/data/auth.db`） |
| `DEEPSEEK_API_KEY` | 後續未認證對話 fallback；目前主站需先登入 |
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
| M0 ✅ | `icon` 分支準備；readme、plan、design 更新整合範圍、PC/mobile UX 與資料庫分階段方案 | 本機 SQLite 先行；D1 僅列為本機驗收後的目標 |
| M1 ✅ | 合併 `codex/weather-route` → `icon` → `dev` | 分支已合併；天氣／地圖仍是獨立應用，主 UI 整合留待 M4 |
| M2 ✅ | 合併 `feat/food-calories` → `icon` → `dev` | 分支已合併；food 使用本機 SQLite 並維持獨立入口，主 app 整合留待 M4 |
| M3 ✅ | 合併 `feat/nutrition-mcp` → `icon` → `dev` | 分支已合併；nutrition 本機 SQLite 測試通過並維持獨立入口，主 app 整合留待 M4 |
| M4 | 用途導向資料視窗（地圖／戶外、活動、食物、營養、數學 LaTeX）＋ PC/mobile 響應式（§4.2、§4.3.1、§4.4） | 意圖路由到正確視窗並填入真實資料；否定／引用不誤觸；載入／空／錯誤／來源狀態可見；PC 人像左、面板右；手機觸控可用且不遮住必要控制 |
| M5 | Agent 資料視窗（§4.3、§4.3.1） | 真實工具呼叫、輸入摘要、結果、狀態及可用用量即時顯示；不是只顯示聊天歷史 |
| M6 | 人像模組搬入（§4.1）＋即時回應對話框（停止/插話） | 口型與音訊同步；降級模式驗收 |
| M7 | auth（§5.3）＋ chat 分流（§5.4）＋ avatar service 打包（§5.5） | 未認證：人像靜止＋DeepSeek 文字與非 GPU 語音；已認證：本地管線；外掃 8100 不可達 |
| M7.5 | 完成本機 SQLite 開發、部署及回歸測試與整合驗收 | 現有模組測試已在本機通過；整合版部署／驗收仍待 M4–M7 完成；完成前不進行 D1 遷移或部署 |
| M7.6 | M7.5 驗收後建立 D1 Gateway PoC 並遷移至 D1 | 驗證授權端點、binding、migration、備份及遠端 smoke test；憑證不進前端 |
| M8 | Cloudflare Tunnel 上線（只公開主 hostname 與允許 path） | 外網走通完整流程 |
| M9 | 本機 `icon` 已合併至 `dev`；穩定後再 PR 到 `main` | 本機合併完成、尚未 push／PR；main 展示版仍待後續驗收 |

---

## 8. 風險與備註

- **VRAM 共用**：口型＋本地 LLM 同卡，一次一模型（Auto-Evict/TTL）；併發上限 M7 實測寫死。
- **Tunnel 單 port**：大檔串流走主後端轉發/分片，不直接公開 8100。
- **數碼安全**：8 位數字 10^8 空間，叠加白名單前置、5 分鐘限頻、5 次作廢、一碼一用；白名單極小可再降 6 位＋更嚴限頻（M7 前決定，預設 8 位）。
- **Gmail**：需兩步驟驗證帳號之 app password；日限額 ~500 封夠用。
- **DeepSeek key**：只存主後端 env。
- **參考目錄**：`app/icon/aiTutor/`、`app/icon/` 目前仍是 Git 追蹤的來源快照。
- 合併期間只動「掛接、requirements、導覽、.env.example」；改別人模組先說明。


### 私有設定

安裝程式僅在 `config/config.yaml` 不存在時複製 `config/config.yaml.example`；請在私有檔填入 Gmail 白名單、登入密鑰及 DeepSeek 金鑰。YAML 設定優先於環境變數；`install.py --check` 不會建立或修改檔案。語音辨識預設為中文（zh）。Edge TTS 預設關閉，啟用後會將文字傳送至 Microsoft 線上服務。ICON LIVE GPU 的端點與認證契約尚未提供，因此設定目前不會接線或呼叫。S2S 啟動腳本可用最後的命令列參數覆寫預設值，`WHISPER_COMPUTE` 可覆寫運算精度。


## 2026-12-20 專案結構整理

- 主後端由 `app/backend/app/` 移至 `app/backend/`，營養服務由 `backend/nutrition/` 移至 `app/nutrtion/nutritionCore/`。
- CyborAssistant 執行中後端集中於 `app/backend/icon/`，前端留在 `app/webUI/icon/`；WebUI FastAPI 伺服器移至 `app/backend/icon/webServer/`。本機執行資產仍在 `app/icon/.runtime/`，CyborAgent 上游參考快照仍在 `app/icon/aiTutor/`。
- 文件集中到 `docs/`，自有程式與啟動腳本檔名採 camelCase；上游快照、標準工具檔名及已套用的遷移名稱保留相容性。詳細入口見 [專案結構](structure.md)。

## 模組分類調整

- `app/backend/openStreet/`：地圖、路線、天氣、設施及相關種子圖資；瀏覽器介面位於 `app/webUI/openStreet/`。
- `app/backend/foodCaleries/`：食物服務、API、worker、種子資料與遷移；飲食介面位於 `app/webUI/foodCaleries/`。
- `app/backend/nutrtion/`：營養 API、MCP、遷移、種子與菜單資料。
- `app/backend/icon/`：數位人、語音、口型與 WebUI API／登入代理後端。
- `app/webUI/icon/`：數位人對話前端；`app/icon/` 僅保留本機執行資產與 CyborAgent 參考快照。
- `app/webUI/dataWindow/`：資料面板的程式、樣式及測試；由 icon 伺服器提供原有資源網址。
- 啟動腳本移至 `scripts/`，文件移至 `docs/`；主站登入和跨模組教練留在 `app/backend/`。搬移未重新命名已套用的 SQL 遷移檔。

驗證：核心 58 項、營養 6 項、WebUI 59 項、WebUI 伺服器 26 項及口型 17 項測試通過；使用隔離資料庫的 Chrome 測試確認角色選擇、地圖、食物手動記錄與營養 MCP。以獨立連接埠驗證 `scripts/icon/runWeb.sh` 可提供資料視窗資源。`ty check` 的主要服務入口通過；檢查全部相關 Python 程式仍有 53 項既有型別或缺少依賴診斷。

## WebUI 集中與 API／MCP 核對

- GitHub `dev` 的 `fa45d02` 已包含食物 API 和營養 API／MCP 原始碼。本機先前的模組搬移調整過部分匯入與路徑；本輪以 SHA-256 記錄並核對 30 個既有 API、MCP 及相關服務檔案，內容均未改變，亦未提交或推送。
- 網頁集中至 `app/webUI/icon/`、`openStreet/`、`foodCaleries/` 和 `dataWindow/`；主站仍由 `app/app.py` 提供，食物和營養服務保留既有入口。地圖與食物介面提供返回主站的導覽。
- 驗證：核心 59 項、營養 6 項、WebUI 伺服器 26 項和口型 17 項通過；WebUI 測試中 57 項原先通過，另外兩項修正測試資源路徑後，WebRTC／WebSocket 測試重跑通過。實際 Chrome 驗證登入、人像切換、興大附近設施、手動飲食記錄、本機模擬照片辨識與確認保存，以及營養 MCP 查詢。
- 使用隔離 WebUI 和口型服務，連接既有本機 S2S 與模型：男女角色各完成一次文字輸入，收到音訊及 HTTP 200 的 Wav2Lip 影片，瀏覽器觸發影片播放。這不代表以人耳確認聲線，亦不涵蓋實體麥克風、真實 GPS 或手機驗收。服務測試使用暫存資料庫；原有 S2S 程序未停止。
