# ai-fitness-coach 整合 Plan（v6 — 本地 FastAPI + Cloudflare Tunnel；Pages/D1 延後）

> 目標：以本機 FastAPI 直接提供既有網頁與必要的即時人像代理，透過 Cloudflare Tunnel 對外；功能窗沿用既有線上 API/MCP，不建第二套資料服務。Cloudflare Pages、D1 遷移及 email/OTP auth 不屬於這一階段；公開存取保護方式仍待確認。
> 本機開發、資料庫及既有 food／nutrition／weather API 保持原狀；本次只改 Tunnel 直連與必要的 avatar/realtime 整合，不重置或遷移資料庫。D1 仍是未來選項，不是目前上線前置條件。

> 技術棧：**主後端 Python（FastAPI）／前端 JavaScript（Vanilla JS）／既有 SQLite 與 API/MCP／Cloudflare Tunnel／本機 S2S 與 avatar service**。
> 合併流程遵循 `docs/readme.md`；本次整合分支改為 `icon`（readme 已同步更新）。

---

> **目前狀態（2026-12-20）：**M0–M3 的模組合併與路徑整理完成；M4/M5 仍屬部分完成，尚未通過完整人工驗收。本輪修正地圖深連結在非同步載入後未捲到地圖的問題，並將桌面文字／語音控制移至人像下方，右側保留資料視窗空間。隔離主應用在 1280×800、1440×900 桌面與 390×844、375×667 手機尺寸模擬中，地圖容器位於 iframe 可視範圍、無橫向溢位或瀏覽器錯誤；桌面文字／語音控制位於人像下方且資料面板不重疊，手機資料面板不遮住主語音按鈕。WebUI Node 測試 65/65 通過，`outdoors.js` 語法與 `git diff --check` 通過。仍待使用者實際確認。8766 現存程序沒有 `/map.html`、`/map-assets` 或 `/api/v1/areas`（均回 404），因此不是整合地圖的驗收入口；隔離整合測試使用 8767。文字送出在隔離環境中仍停用，未驗證麥克風、即時語音或實機手機。歷史紀錄有一次本機文字→回覆→TTS→Wav2Lip 播放成功，但不等於完整資料整合通過驗收；M6/M7 仍須依下列驗收條件重測。CyborAgent tutor runtime 仍是參考快照，未接入健身教練流程。

## 2026-12-23 DEMO 白名單飲食／營養修正（已部署）

- 使用者已確認此階段為 DEMO：既有伺服器白名單比對成功時，另發 30 分鐘、不透明、HttpOnly、SameSite=Lax capability；HTTPS 使用 Secure。email 不存入 capability、資料庫或日誌，也不是信箱所有權驗證。既有 `DEMO_MODE=false` 禁止發放／使用此 capability。
- 只在 `/api/v1/me`、`/api/v1/food/*`、`/api/v1/meals` 及其子路徑、`/api/nutrition/*`、`/api/meal-plans` 及其子路徑附加固定 `demo-owner`。不設定 `auth_email`、不將 `avatar_grant` 當一般登入，也不開放 `/api/meals/*` 等其他 API。匿名與只有 avatar capability 的請求仍為 401。
- 所有獲准訪客共用 DEMO 飲食／營養資料；主頁與食物頁明示此限制、email 非信箱驗證及「勿上傳敏感照片」。拒絕／略過／Food 登出刪除 cookie 並撤銷伺服器 token；token 過期或程序重啟失效。token registry 為單一程序記憶體，若未來採多 worker，須先改為共用短期儲存。
- 白名單結果以同源訊息通知現有 Food iframe 重查 `/me`，不重載 iframe、不清除選取的圖片；Nutrition 分頁啟用時重試摘要。401 明示需確認白名單，Food 可從原頁開啟主頁確認視窗。
- 回歸測試使用暫存白名單／DB／圖片與 mocked Nutrition MCP；測試執行時停用私有配置載入。Auth／DEMO Python 測試 19 項、完整 WebUI `npm test`、Food DEMO Node 測試、`ty check` 與 `git diff --check` 均通過。部署根目錄 `/home/sev/web/aiFitnessCoach` 的 8 個 runtime 檔案與已審閱來源逐檔 hash 一致；API service active，公開首頁及 Food／DEMO 靜態資產 HTTP 200、TLS verify 0，公開 bytes 與部署檔案 hash 相同。未帶 DEMO capability 的 `/api/v1/me` 與 Nutrition API 仍回 401（預期）。正向白名單流程以暫存白名單／DB 測試；未使用真實白名單 email，也未在正式站上傳圖片，請使用者在頁面輸入自己的白名單 email 做最後操作確認。API 啟動後 `nutrition.db` hash 改變但 SQLite integrity check 為 `ok`，符合使用者已接受的資料庫 hash 差異；Food DB hash 未變。

## 2026-12-21 部署方向（本地 Tunnel；目標路徑已確認）

- 目標改為所有專案 API backend routes 均由本機 FastAPI 執行，網頁、HTTP API 與 WebSocket 由同一 Cloudflare Tunnel hostname 提供；既有 API/MCP connector 可由本機後端呼叫線上服務，不搬到 Pages，也不重複建立功能 API。Avatar realtime API 是本地 GPU 服務的一部分。
- 單一公開 hostname 為 `cyb.hackmad.net`，同時提供網頁、HTTP API 與 WSS；不再使用 `demo.hackmad.net`。
- 部署操作根目錄為 `/home/sev/web/aiFitnessCoach`，應用 source/venv 仍在 `/home/sev/dev/aiFitnessCoach`。owner-only runtime settings、API launcher、user units 與單一 `cyb.hackmad.net → 127.0.0.1:8061` ingress 已就位；API 與 Tunnel units 現在均 enabled/active，API 只綁 loopback。Tunnel ingress 驗證通過，Cloudflare Tunnel healthy，DNS CNAME 已讀回確認為 proxied。公開 `/`、`/healthz` 為 HTTP 200/TLS verify 0；公開 WSS handshake 收到 `session.created`。
- Cloudflare zone 的 `http_ratelimit` phase 上限為 1 條規則，唯一 slot 由 `dns.hackmad.net` 的 `/dns-query` 規則使用；新增第 2 條 `cyb.hackmad.net` 規則回 HTTP 400/code 50001，讀回確認沒有變更。該 DoH 規則保留不動；使用者已接受本機 per-IP rate-limit fallback，非 edge 限流。另因 S2S backend 僅支援單一 session，主應用限制最多一條同時 Realtime WebSocket。
- API 啟動套用既有 nutrition 遷移 `0003_price_basis`（新增 catalog `price_basis` 欄位）並重跑 `nutrition_product` seed upsert；使用者已同意保留這項 additive migration/catalog 更新。`nutrition.db` 的雜湊有變化但檔案大小不變、SQLite integrity check 為 `ok`；遷移 SQL 無 DROP/DELETE，其他兩個 DB 雜湊未變。未做還原。
- 舊 `127.0.0.1:8067` 程序已依使用者授權停止；新 `8061` 正式 API 已接手。不得再啟動舊版本或把 8067 掛 Tunnel。
- 即時服務現況：`127.0.0.1:8770` 有 realtime S2S listener，程序參數為 `faster-whisper` STT 與 `qwen3` TTS；`127.0.0.1:8771/health` 回 200。這只證明程序／健康路由存活，不代表瀏覽器麥克風到回覆的端到端驗收完成。舊 WebUI `/api/config` 回報 `textFallbackReady=false`、`rtc=false`，Edge TTS 文字回退目前不是已就緒狀態。
- DeepSeek 視窗導覽不是 TTS/STT：`fitnessPanel.js` 以本地規則選面板；資料助理在瀏覽器用使用者提供的 key 直連 DeepSeek function calling，其餘 API/MCP 由本地後端呼叫既有線上服務。
- 不做密碼、Gmail SMTP 或 email OTP 登入。使用者開頁後輸入 email，即時比對私有白名單以啟用人像與 DEMO Food/Nutrition capability；資料 API 僅使用固定 `demo-owner`，所有獲准訪客共用示範資料。email 不保存或寫入日誌；這是純字串功能門檻，不證明信箱所有權，白名單地址可被冒填，不可存放真實個資或敏感餐照。非白名單仍可語音回覆，但不能使用個人資料 API。
- 語音與一般非個人化 API 對訪客開放；Food/Nutrition 原先因沒有 owner 而回 401，2026-12-23 已部署上節限定的共用 DEMO capability。舊 8067 listener 已停止；新 8061 由單一 systemd process 提供。主應用加入 per-IP rate limits（`/v1/realtime` 12/min、provider endpoints 30/min、avatar/GPU endpoints 60/min、其他 `/api/*` 300/min）及最多 1 條同時 Realtime WebSocket（符合 S2S backend 單一 session 限制）；速率桶重啟後重設，不能視為 edge 限流等價。Cloudflare zone 的唯一 rate-limit slot 由 DoH 規則使用，使用者已接受保留 DoH 並採 local-only fallback。瀏覽器自帶 DeepSeek key 不經本機，不存在 server-side data-agent key route。
- 現行主應用不使用 Access/JWT 或密碼登入；白名單檢查可啟用 avatar，並在 DEMO 模式簽發受限的 Food/Nutrition 短期 capability。舊 Pages proxy 來源／測試仍留在工作目錄但不屬於直接 Tunnel 部署；工作目錄尚未 commit/push。
- Cloudflare Pages project 仍連 `dev` 且自動部署開啟，但目前部署數 0、沒有自訂網域。它不屬於本次架構；不要推送 `dev`，以免意外觸發 Pages build。是否停用該專案自動部署另行確認。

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
├── existing webServer     （既有靜態 UI 與 realtime/avatar proxy）
├── data-intent            （瀏覽器直連 DeepSeek 選工具；API key 不過本機後端）
└── avatar/realtime proxy  （只轉送必要請求至 loopback S2S/avatar services）
```

原本的 D1 Gateway／email-auth 規劃保留作未來議題，與本次直接 Tunnel 部署無關；不得因本次部署重置、覆寫或遷移 SQLite 資料。

---

## 4. 整合新增（合併完成後，在 icon 上開發）

### 4.1 AI 人像即時回應（F1）

- 來源：`app/backend/icon/`（Avatar／S2S 後端）、`app/backend/icon/webServer/`（WebUI API 代理）、`app/webUI/icon/`（前端）；對話框參照 `app/icon/aiTutor/` 上游快照（輸入、Markdown 消毒、VAD、STT→LLM→TTS、插話）。
- 依 design.md §4.2/§4.3 搬移：
  - 前端 → `app/webUI/openStreet/src/components/avatar/`（待機、口型播放佇列、取消、同段音訊備援；根容器 + 生命週期，移除固定全域 ID）。
  - 口型服務 → `avatar_service/`（獨立 Python 程序 + 獨立依賴清單，GPU 權重不入 Git）。
  - 語音 → 沿用現有 realtime S2S 管線：`/v1/realtime` 由 FastAPI 代理至本機 S2S；已觀察到服務參數為 faster-whisper STT + Qwen3 TTS。不要另建一套 STT/TTS API。
  - 即時回應要求：可隨時停止／插話；人像口型與音訊同段。DeepSeek 的 data-intent/tool selection 是另一條文字功能，不等於 STT/TTS，也不取代 realtime S2S。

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
| Email 身分驗證（暫緩） | 本階段不新增 email／OTP 登入；公開存取保護方式待確認，不能據此直接公開目前的 8067 listener | 同 PC；維持文字／語音 UI，不加入 email 登入表單 |

- 語音輸入：麥克風權限允許後可語音提問；支援瀏覽器語音辨識或現有 STT adapter，辨識中／失敗有明確狀態。文字輸入始終可用。
- 語音與人像為獨立能力：既有 S2S 管線提供 STT/TTS；即時人像由本機 avatar API 提供。暫不加入 email 身分／白名單 gate，公開前另行確認一般存取保護方式與人像濫用防護。
- Mobile（基準 375px 起）：單欄、safe-area-aware、固定操作不遮擋內容、觸控目標至少 44px；不依賴 hover。
- PC（基準 ≥1280px）：人像、角色選擇列及文字／語音操作置於左側同一欄；資料面板固定使用右側空間，不與對話操作重疊。
- Impeccable 驗收：清晰視覺層級、正文可讀且對比足夠、統一設計 token、完整 loading／empty／error 狀態、鍵盤與觸控可達；實際在手機與桌面寬度檢查，不只做桌面縮放。

---

## 5. 語音、人像與本地 Tunnel（現行方向）

### 5.1 目前程式與服務狀態

| 功能 | 已知狀態 | 邊界／未驗收 |
| --- | --- | --- |
| DeepSeek 對話視窗導覽 | `fitnessPanel.js` 以文字規則打開面板；資料助理由瀏覽器直連 DeepSeek function calling | DeepSeek 選工具，不提供 STT/TTS；實際資料沿用本機 API/MCP |
| 語音 STT/TTS | `127.0.0.1:8770` realtime S2S 程序目前以 `faster-whisper` STT、`qwen3` TTS 參數執行 | listener 存在不等於模型已暖機或完整瀏覽器麥克風→回覆→音訊驗收完成 |
| 文字回退 TTS | 後端有 DeepSeek→Edge TTS fallback 程式 | 目前 `/api/config` 回報 `textFallbackReady=false`；Edge TTS 不可視為已就緒，且會把文字送到 Microsoft |
| 即時人像 | `127.0.0.1:8771/health` 回 HTTP 200；`8067` 的舊 API config 曾回報 avatar configured | 只證明 health/config；未證明新的 8061 app 已載入或公開流程安全 |

### 5.2 部署目標：FastAPI 直接由 Tunnel 提供網頁與即時入口

```
[Browser PC/mobile]
       │ HTTPS / WSS
       ▼
[Cloudflare Tunnel: cyb.hackmad.net]
       │ single hostname → loopback FastAPI (target :8061)
       ▼
[FastAPI serves the existing webUI + existing HTTP/MCP integration]
       ├─ DeepSeek tool selection → existing tools/APIs/MCP
       ├─ /v1/realtime proxy → local S2S :8770 (STT/TTS)
       └─ avatar realtime API → local avatar service :8771
```

- Tunnel 直接服務本機 FastAPI，不使用 Pages 作執行入口；不新增重複的地圖、飲食或營養 API，先盤點並沿用現有 API/MCP。
- Tunnel local config 只包含 `cyb.hackmad.net → 127.0.0.1:8061`；API 與 Tunnel units 已 enabled/active、Tunnel healthy、CNAME 已 proxied。公開 HTTPS root/health 為 200、TLS 驗證為 0；公開 WSS upgrade 收到 `session.created`。
- 8067 舊程序已停止；8061 新版只綁 loopback，`/api/config` 不公開 upstream URL，個人資料路由仍匿名 401、avatar 未授權 403。瀏覽器 public page 與手機尺寸已驗證；未完成真實麥克風→音訊推論與實際白名單 email 驗收。
- Pages 專案仍連 Git `dev` 且自動部署開啟。此方向不使用 Pages；推送前需停用自動部署或另外隔離分支，否則會意外觸發 Pages。
- 本階段不做 D1 遷移；維持現有資料/API/MCP 使用方式，任何資料庫或既有服務切換需另行確認。

### 5.3 人像白名單與 API 存取

頁面提示輸入 email；本機後端一次性比對 `config/whiteList.txt`，不設密碼／OTP、不記錄或保存 email。通過比對只簽發 30 分鐘、HttpOnly 的 avatar-only capability cookie；cookie 不含 email，也不授權一般 API／個人資料。白名單外不啟用人像，語音回覆仍可用。email 是未驗證字串，能猜到白名單地址的人可冒填；這是使用者指定的功能門檻，不是可靠身份驗證。白名單查詢本機另有每 IP 10 次／分鐘限制。

HTTP API/WSS 已逐路由設定；現行單一 hostname 公開一般非個人化 API/語音，Food/Nutrition 仍匿名 401，avatar 未持有效 capability 時 403。舊 8067 已停止，不能重啟或接 Tunnel。WAF per-route rate limits 因 DoH rule slot 上限不能新增，已由使用者接受 local per-IP fallback。

### 5.4 對話分流

- DeepSeek 視窗導覽：`fitnessPanel.js` 以文字規則選擇面板；資料助理改為瀏覽器直接呼叫 DeepSeek function calling，再呼叫本機現有資料 API。已移除 server-side `data-intent` proxy，避免伺服器持有／代用使用者的 DeepSeek key。DeepSeek 只負責工具選擇，不做 STT 或 TTS。
- 工具結果沿用現有 weather／food／nutrition API 與 MCP；不要新增重複的本地資料服務。瀏覽器輸入的 DeepSeek key 只在頁面記憶體，直送 DeepSeek，不經本地 FastAPI。
- DeepSeek API key 由使用者自行輸入才能啟用資料視窗，不由營運端收集／保存；key 只在當前頁面記憶體，資料助理所需文字／上下文與 key 由瀏覽器直送 DeepSeek，不進本地 FastAPI、server env、localStorage、sessionStorage 或日誌。CORS preflight 對 `https://cyb.hackmad.net` 的 POST 與 Authorization／Content-Type 回 HTTP 200；尚未用真實使用者 key 做瀏覽器請求驗收。未輸入 key 時停用資料助理。

### 5.5 avatar service

- Avatar realtime service 目前在 `127.0.0.1:8771`，`/health` 回 200；S2S realtime 在 `127.0.0.1:8770`。這些 listener 只供本機 FastAPI 代理，Tunnel 不可直接公開 GPU／上游埠。
- 新 Tunnel 主站只代理 loopback avatar/realtime；目前 API config 啟用 avatar，公開 avatar health 需 capability。實際口型生成／麥克風到語音尚未端到端驗收。
- VRAM 共用：口型批次優先，切換時 `empty_cache()`；併發上限實測後寫死。
- 權重/素材不入 Git，另附版本與校驗值（design.md §4.2）。

### 5.6 環境變數（`.env.example` 只列鍵名）

| 鍵 | 用途 |
| --- | --- |
| `AUTH_PUBLIC_ORIGIN` | Tunnel 前端對外 Origin（`https://cyb.hackmad.net`），供既有 Origin 檢查使用；不是使用者身份驗證 |
| `PUBLIC_REALTIME_URL` | 瀏覽器同 hostname 的 WSS URL（`wss://cyb.hackmad.net/v1/realtime`） |
| `REALTIME_UPSTREAM` | FastAPI 代理的本機 S2S WebSocket upstream；不提供給瀏覽器 |
| `S2S_STT_PROVIDER`／`S2S_STT_MODEL`／`S2S_STT_LANGUAGE` | 本地 S2S STT（目前程序參數為 faster-whisper／zh） |
| `S2S_TTS_MODE`／`S2S_TTS_MODEL_DIR` | 本地 S2S TTS（目前程序參數為 Qwen3）；Edge TTS 是另一個選用的線上服務 |
| DeepSeek API key | 使用者輸入後只暫存於頁面記憶體，瀏覽器直連 DeepSeek；不送到本地 FastAPI 或保存於任何設定檔 |
| `AVATAR_URL`／`LIVETALKING_URL` | 本機 avatar／LiveTalking 上游；僅由 FastAPI 代理 |
| `LOCAL_LLM_BASE_URL` | 本地 LLM 端點 |
| `D1_GATEWAY_URL`／`D1_GATEWAY_SECRET` | 僅屬於未來 D1 階段；本次 direct Tunnel 不設定、不啟用 |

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
| M7 | 現有 S2S/STT/TTS 與 avatar service 整合（§5.1–§5.5） | 確認文字／麥克風、STT、DeepSeek、TTS、即時人像及停止流程；未驗收前不宣稱完整可用 |
| M7.5 | 完成本機 SQLite 開發、部署及回歸測試與整合驗收 | 現有模組測試已在本機通過；整合版部署／驗收仍待 M4–M7 完成；完成前不進行 D1 遷移或部署 |
| M7.6 | M7.5 驗收後建立 D1 Gateway PoC 並遷移至 D1 | 驗證授權端點、binding、migration、備份及遠端 smoke test；憑證不進前端 |
| M8 | 本地 FastAPI 經 Tunnel 提供網頁／HTTP；WSS 使用同一後端的已確認 hostname | 已部署單一 `cyb.hackmad.net`；外部 HTTPS/health 與 WSS handshake 通過；未用 Pages，不代表完整麥克風／口型驗收 |
| M9 | 本機 `icon` 已合併至 `dev`；穩定後再 PR 到 `main` | 本機合併完成、尚未 push／PR；main 展示版仍待後續驗收 |

---

## 8. 風險與備註

- **VRAM 共用**：口型＋本地 LLM 同卡，一次一模型（Auto-Evict/TTL）；併發上限 M7 實測寫死。
- **Tunnel 單 port**：大檔串流走主後端轉發/分片，不直接公開 8100。
- **公開服務安全**：email 是人像功能的弱白名單門檻，不是身分驗證；舊 8067 已停，新 8061 只綁 loopback。Cloudflare DoH rate-limit rule 保留，app APIs 使用單一 process local rate limits；其重啟會重設，不能視為 edge 層等價。
- **人像 API**：Avatar/S2S/GPU upstream 綁 loopback；只允許主 FastAPI 代理所需路徑，不能把 8770／8771 或上游 URL 直接公開。
- **DeepSeek key**：由使用者輸入，僅頁面記憶體暫存，瀏覽器直送 DeepSeek；本機 backend 不接收這個 key。
- **參考目錄**：`app/icon/aiTutor/`、`app/icon/` 目前仍是 Git 追蹤的來源快照。
- 合併期間只動「掛接、requirements、導覽、.env.example」；改別人模組先說明。


### 私有設定

安裝程式僅在 `config/config.yaml` 不存在時複製 `config/config.yaml.example`；不覆寫既有檔案。實際 `config/config.yaml` 已列入 `.gitignore`，不得提交含憑證的設定。Tunnel 部署的 owner-only overlay 位於 `/home/sev/web/aiFitnessCoach/private/`，credential 留在 `~/.cloudflared/`；兩者均不提交。DeepSeek key 改由使用者輸入，不應存進 server config。語音辨識範例為中文 faster-whisper；本地 S2S 預設 Qwen3 TTS。Edge TTS 是選用線上服務，啟用後會把文字傳到 Microsoft；目前文字回退未就緒。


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

---

## 演算法加入紀錄（2026-12-24，分支 `feat/algorithms`）

- [x] 食物影像分類：MobileNetV3 特徵＋SVM／KNN，含「不認得」判斷；`FOOD_VISION_PROVIDER=local`。
- [x] 食物營養分群：K-means（熱量占比，K=3），用於菜單的同群替換建議。
- [x] 路線加權評分：三種偏好、最多 5 條候選、海拔缺值修正、敏感度分析。
- [x] 自動驗收 `scripts/ml/verifyAll.py`；文件與[提案](proposal.md)更新。
- [ ] AHP 比較矩陣由組員討論確認。
- [ ] 語音與人像未在本次環境測試。
- [ ] 部署主機更新並安裝 `config/requirements-ml.txt`、重建模型檔後，才能在網站使用本機分類。

數字與限制見[演算法報告](algorithm/report.md)。
