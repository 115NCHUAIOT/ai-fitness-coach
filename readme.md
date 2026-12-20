# AI Fitness Coach — 開發協作規範

多人開發的 AIoT 專題。本文件說明倉庫協作及整合版操作方式；完整架構與開發規格見 [`design.md`](design.md) 與 [`plan.md`](plan.md)。

- 主倉：<https://github.com/115NCHUAIOT/ai-fitness-coach.git>
- 筆記：<https://hackmd.io/Eep5KbKmRgyBH-RWIys7Pg>

## 天氣、定位與地圖路線

組員可直接使用 [Render 雲端慢跑地圖](https://pace-weather-map.onrender.com/) 輸入團隊測試 Token 登入，體驗定位、地圖及路線規劃。亦可開啟 [雲端 Swagger API](https://pace-weather-route.onrender.com/docs)，在 Authorize 輸入同一 Token 呼叫戶外工具。完整契約請見 [Agent 串接指南](docs/AGENT_INTEGRATION.md)。

Windows 在專案根目錄執行 `.\start-local.cmd`，開啟 [慢跑地圖](http://127.0.0.1:8001/) 或 [API 文件](http://127.0.0.1:8001/docs)。可自動定位、追蹤裝置位置、測試 GPS 實際移動公尺數、查詢出發時段天氣、規劃慢跑路線、比較地形和沿途設施，以及顯示附近的公廁與便利商店。

Agent 組員可在虛擬環境啟動獨立戶外工具服務（免模型金鑰）。

```bash
python -m uvicorn backend.app.outdoor_app:app --host 127.0.0.1 --port 8002 --no-access-log
```

- [Agent HTTP API 與使用範例](docs/AGENT_INTEGRATION.md)
- [前端地圖、定位、詳細路線及 GPS 模組](docs/FRONTEND_MODULES.md)
- [本機展示、資料來源與詳細環境設定](docs/OUTDOORS.md)

## 倉庫

| 倉庫 | 用途 | 連結 |
| --- | --- | --- |
| ai-fitness-coach | 運動教練主專案 | <https://github.com/115NCHUAIOT/ai-fitness-coach.git> |
| CyborAssistant | 數位人像 | <https://github.com/115NCHUAIOT/CyborAssistant> |
| CyborAgent | 對話框 | <https://github.com/115NCHUAIOT/CyborAgent> |

CyborAgent 與 CyborAssistant 是來源參考倉庫；本次需要的對話與人像模組會移植並整合在本倉 `icon` 分支，完成後依本文件的整合流程送 PR。

## 分支

- `main`：可展示版本。不直接 push。
- `dev`：日常整合。功能完成後先合進這裡。
- 功能分支從 `dev` 拉出，完成後 PR 回 `dev`。
- `dev` 穩定後再 PR 到 `main`。

既有功能分支（遠端實際分支名）：

| 分支 | 範圍 | 負責人 |
| --- | --- | --- |
| `codex/weather-route` | 天氣、定位、地圖路線（weather） | 怡禎 |
| `feat/food-calories` | 拍照、Agent、食物熱量（food） | 允柔 |
| `feat/nutrition-mcp` | 營養菜單、資料庫 / MCP（nutrition） | 順陞 |
| `icon` | AI 人像、即時說話與動作、對話框；本次整合開發分支 | Shaun |

## 本次整合開發（進行中）

整合開發直接在 `icon` 分支進行，完成後 `icon` → PR 到 `dev` → 穩定後 `dev` → PR 到 `main`（取代本次「各功能分支各自 PR 到 dev」的常規順序）。

本次整合的功能範圍：

| 功能 | 來源 |
| --- | --- |
| AI 人像即時回應（說話、動作、對話框） | CyborAssistant（`Asststant`） |
| 數據視窗：地圖路線、大眾便利設施（便利商店、診所、藥局、警局等） | `codex/weather-route` |
| 數據視窗：運動步數、距離、天氣 | `codex/weather-route` |
| 數據視窗：使用者上傳相片，諮詢食物營養與卡路里 | `feat/food-calories`、`feat/nutrition-mcp` |
| 資料視窗：Agent（工具呼叫與結果紀錄） | 整合新增 |

- 整合目標裝置：**PC 與 mobile**（同一套前端響應式，mobile 優先可觸及）。
- 輔助開發：OpenAI Codex CLI（`codex`），UI 品質標準依 Impeccable 規範；開發細則與里程碑見 `plan.md`。
- `CyborAgent-main/`、`CyborAssistant-main/` 目前仍是 Git 追蹤的來源快照，僅供對照，不是執行入口；`.gitignore` 不會自動取消已追蹤檔案。

### 介面操作預設（PC／Mobile）

| 狀態 | PC | Mobile |
| --- | --- | --- |
| 開啟頁面 | 預設顯示 AI 人像；完成第一輪對話後顯示地圖、運動、飲食與 Agent 數據視窗 | 預設先顯示 AI 人像；數據視窗與對話區在下方，可向下瀏覽 |
| Gmail 認證失敗 | 人像顯示「認證失敗」狀態且保持靜止；對話可繼續使用 | 人像上顯示「認證失敗」且保持靜止；自動移至下方數據／對話區，並以語音說明未通過認證 |
| 對話方式 | 支援文字輸入、語音輸入及語音輸出 | 支援文字輸入、語音輸入及語音輸出；操作需可觸控，不依賴 hover |

- 通過 Gmail 認證後才啟用本機 GPU 人像動作／口型；未通過時對話走 DeepSeek，語音說明使用非 GPU 語音輸出，人像不動。
- 對話框同時保留文字輸入與麥克風操作；語音播放可停止，未授權麥克風時可直接改用文字。
- 登入認證及對話錯誤需顯示清楚狀態，不可只以動畫或顏色表示。

### Cloudflare D1 與本機媒體

- Cloudflare D1 是唯一權威資料庫，採 SQLite 相容引擎；資料存於 Cloudflare D1，不是本機 SQLite 檔案，也不使用 PostgreSQL。
- 本機 FastAPI 透過受認證的 Cloudflare Worker D1 Gateway 存取資料；D1 binding 與機密不交給瀏覽器，Worker 不接受任意 SQL。
- 上傳照片及暫存媒體仍由本機服務保存於私有資料目錄；D1 保存照片參照與業務資料。備份時分別處理 D1 匯出與本機媒體。
- Cloudflare Tunnel 僅轉送至本機 FastAPI；D1 Gateway 以服務認證保護，SQLite/D1 與 GPU 服務都不直接暴露給一般使用者。

### Codex 協作開發

- 在 `icon` 工作樹執行 Codex，使用明確範圍與驗收條件；每輪只處理一個畫面或模組。
- 工作流程：先讀 `plan.md`／`design.md` → Codex 提交可審查 diff → 執行測試 → 驗證 PC 與手機版 → 人工 review → 再 commit。
- UI 遵循 Impeccable：清楚的視覺層級、可讀字級與對比、載入／空／錯誤回饋、鍵盤與觸控可及；不因桌面版驗收而省略手機實測。
- Codex 不得自行改共用 API／資料表契約、寫入或提交機密、提交資料庫匯出或人像模型權重。

命名：

```text
<type>/<short-name>

feat/weather-route
fix/step-counter-null
chore/env-example
```

`type` 用 `feat`、`fix`、`chore`、`docs`、`refactor`。名稱用英文小寫與連字號。

## 模組負責人

負責人對該模組的分支、介面與 PR 有決定權。改到別人的模組要先在 PR 或群組說明。

| 模組 | 負責人 |
| --- | --- |
| 計步、動作感測 | unknown |
| 天氣、定位、地圖路線 | 怡禎 |
| 拍照、食物熱量 | 允柔 |
| 營養菜單、資料庫 / MCP | 順陞 |
| AI 人像、對話框 | Shaun |

## 日常流程

```bash
git checkout dev
git pull origin dev
git checkout -b feat/your-topic

# 開發、提交
git push -u origin feat/your-topic
# 開 PR：feat/your-topic -> dev
```

合併後刪除遠端功能分支。下次開發再從最新 `dev` 開新分支。

## Commit

格式：

```text
<type>: <做了什麼>

feat: add CWA rainfall lookup
fix: handle empty step count
chore: ignore local sqlite
```

一筆 commit 只做一件事。不要把格式化、功能與無關檔案混在同一筆。

## Pull Request

- 目標分支預設 `dev`。
- 標題與 commit 相同格式。
- 內文寫：改了什麼、怎麼驗、是否要新的環境變數。
- 至少 1 人 review。碰到對方模組時，要該模組負責人 review。
- 有衝突由 PR 作者 rebase 或 merge `dev` 後自行解。
- 未通過不自行合入 `main`。

## 環境與機密

- 密鑰只放本機 `.env`，由 `.env.example` 列出鍵名，不填真值。
- `.env`、資料庫檔、憑證不得 commit。
- 新增環境變數時，同步改 `.env.example`，並在 PR 說明用途。
- 技術棧：Python、FastAPI、Vanilla JavaScript / TypeScript、Cloudflare D1（SQLite 相容，唯一權威資料庫）、MCP。

本地起步：

```bash
git clone https://github.com/115NCHUAIOT/ai-fitness-coach.git
cd ai-fitness-coach
git checkout dev

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

## 不要提交

- `.env`、API 金鑰、憑證
- `node_modules/`、`.venv/`、`__pycache__/`
- 本機資料庫測試檔／D1 匯出、上傳的照片、大型原始影片
- 編輯器個人設定（`.vscode/` 除非團隊約定要共享）

## 溝通

- 介面、分支策略、合併問題寫在 PR 或 issue。
- 只改自己的分支；不要 force-push 別人的分支或 `dev` / `main`。
- 共用契約（API 路徑、回傳欄位、資料表）變更前先跟呼叫方講一聲。
