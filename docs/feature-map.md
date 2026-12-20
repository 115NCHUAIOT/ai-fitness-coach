# 功能地圖：AI Fitness Coach

這份地圖用來辨識目前各功能的執行入口、資料流與 UI 狀態，特別區分「程式已存在」和「已接入主對話並驗收」。互動面板的目標模式是：**辨識問題用途後，自動展開對應視窗，並把該用途的結果以適合的格式呈現**。

## Graphify 輸出與範圍

Graphify 0.9.131 對目前工作樹執行 code-only 抽取，輸出：

- [`graphify-out/graph.html`](../graphify-out/graph.html)：可互動程式符號圖。
- [`graphify-out/graph.json`](../graphify-out/graph.json)：Graphify graph 資料。
- [`graphify-out/GRAPH_REPORT.md`](../graphify-out/GRAPH_REPORT.md)：社群、樞紐及圖譜診斷報告。

抽取到 304 個程式檔、3,678 個節點、8,848 條原始邊；Graphify 聚類後為 177 個社群。Graphify 報告中的社群名稱維持預設名稱，以下的功能分組是依圖譜和程式入口人工整理，不把通用社群編號當產品功能名稱。

**範圍限制：**此圖是 `--code-only` 結果；最後一次抽取略過 73 個非程式檔（57 份文件、1 份 PDF、15 張圖片），另有 9 個音訊檔未轉錄。8 個 SQL 檔因 Graphify 執行環境沒有 `tree_sitter_sql` 而未解析，因此圖譜不代表完整資料表關係。1 個可能含敏感設定的檔案被 Graphify 跳過，內容未讀取。圖譜是在目前未提交工作樹上產生；報告所列 `fa45d02` 是 Git HEAD，不代表圖譜僅含該 commit 的內容。

## 系統功能區

| 功能區 | 主要入口／實作 | 功能與目前邊界 |
| --- | --- | --- |
| 主站與登入 | `app/backend/main.py:16-83`、`app/backend/app.py` | 組裝登入閘道、戶外 API、Coach API、定位 API，並掛載 CyborAssistant。主入口以 `AuthGate` 保護主應用及 WebSocket。 |
| 數位人／文字與語音對話 | `app/webUI/icon/src/main.js`、`app/webUI/icon/src/features/realtime/`、`app/backend/icon/webServer/`、`app/backend/icon/s2s/` | 前端對話、角色選擇、麥克風及 Realtime client；後端包含 WebUI API、Realtime、STT/TTS 等元件。具備口型服務程式 `app/backend/icon/service.py`。程式存在不等於本次圖譜已驗證模型、語音及口型端到端可用。 |
| 戶外、天氣與路線 | `app/backend/openStreet/api/outdoors.py:166-203`、`app/backend/openStreet/services/`、`app/webUI/openStreet/` | 天氣／預報、路線、附近設施及地圖功能。主站可掛入戶外 router；另有獨立 `outdoorApp` 入口。 |
| 食物熱量與飲食紀錄 | `app/backend/foodCaleries/api/food.py:268-379,454-686`、`app/backend/foodCaleries/services/foodCalories.py`、`workers/foodJobs.py`、`app/webUI/foodCaleries/` | 食物參考查詢、相片上傳與分析工作、結果修正、餐點建立及紀錄。這是獨立模組／頁面；存在 API 不代表結果已自動顯示在主對話資料視窗。 |
| 營養與菜單 | `app/backend/nutrtion/nutritionCore/api.py:33-111`、`app/backend/nutrtion/` | 提供工具呼叫、摘要、預覽、確認、歷史與餐點操作；SQLite 資料路徑由營養模組管理。與食物模組的主對話 UI 串接仍需以實際流程確認。 |
| Coach 工具整合 | `app/backend/coach/` | 將可用的戶外／食物工具提供給 Coach；Graphify 圖譜也找到 `foodTools.py` 與食物分析契約。它和使用者可見的 Agent 工具執行紀錄視窗是不同層次。 |
| 持久化資料 | `app/data/`、各模組 migrations/seeds | 本機 SQLite 資料與模組 schema／seed 分開保存。此次 code-only 圖譜排除了資料目錄，且 SQL parser 缺少，因此此圖不描述資料表與欄位。 |

```mermaid
flowchart LR
  U[使用者文字／語音] --> A[CyborAssistant WebUI]
  A --> C[聊天／Realtime client]
  C --> S2S[後端 S2S：STT／對話／TTS]
  S2S --> AV[Avatar／口型服務]
  A --> EV[fitness-conversation-text 事件]
  EV --> KP[fitnessPanel.js 關鍵字判斷]
  KP --> MP[目前：開啟運動資料面板]
  KP --> MAP[地圖關鍵字：展開地圖 iframe]
  KP --> FOOD[飲食關鍵字：只開同一面板]
  MP --> OUT[戶外 API：天氣／路線／設施]
  FOOD -. 尚未主對話自動填入 .-> FAPI[食物 API／分析工作]
  FAPI -. 尚未主對話自動填入 .-> NAPI[營養 API／MCP]
  EV -. 目標：用途辨識 .-> ROUTER[用途／意圖路由]
  ROUTER -. 目標 .-> PANEL[專用視窗：地圖／活動／營養／數學 LaTeX／Agent 結果]
```

## 關鍵字觸發面板：目前行為與目標

主對話在文字輸入及完成語音轉錄時送出 `fitness-conversation-text` 事件（`app/webUI/icon/src/main.js:605,620,1832-1835`）。`app/webUI/dataWindow/fitnessPanel.js:27-41` 目前用兩組正規表示式判斷：

- 地圖組含地圖、慢跑、跑步、走路、附近、天氣、路線、距離及「運動」等詞；命中後開啟面板並展開地圖。
- 飲食組含食物、飲食、餐、熱量、卡路里、營養、蛋白質等詞；命中後只開啟同一個綜合面板。

因此目前是**兩類粗略觸發、一個共用面板**，不是「不同用途各自開窗並填入結果」。例如只問運動／步數也可能落入地圖組；飲食關鍵字會開面板，但不會因此自動呼叫食物／營養服務並填入專用結果卡。

| 用途 | 目前狀態 | 目標互動模式（待實作／驗收） |
| --- | --- | --- |
| 地圖、附近、路線、天氣 | 部分：可自動開面板及地圖；實際資料流程仍需依問題／工具結果確認 | 開啟地圖／戶外資料視窗，填入定位、路線、天氣或設施結果及來源、時間、錯誤狀態 |
| 食物、熱量、營養 | 部分：關鍵字會開共用面板；食物／營養功能另有 API 與頁面 | 開啟食物／營養專用視窗，顯示相片分析、營養素、修正與確認結果，而非只顯示入口連結 |
| 步數、活動 | 未有專用關鍵字路由與結果視窗；「運動」目前會和地圖類共用判斷 | 開啟活動／步數視窗，只有取得實際資料時才顯示，不能由模型補造數字 |
| 數學、公式 | 主 CyborAssistant 未見數學 LaTeX 專用輸出面板 | 沿用舊 CyborAgent 的模式：數學輸出自動展開公式視窗，填入並渲染 LaTeX |
| Agent 工具／結果／用量 | 工具與後端元件存在；主 UI 尚無對話回合的工具呼叫／結果／用量專用資料視窗 | 對應用途自動展開 Agent 視窗，顯示工具、結果與狀態；只呈現實際事件，不虛構紀錄 |

舊版公式視窗的具體模式在 `app/icon/aiTutor/frontend/index.html:248,368-420`：收到 `block` 訊息後呼叫 `addOutputBlock`，立即顯示輸出面板；`kind === 'math'` 時填入 `$$...$$`、執行數學渲染，並捲到結果。新需求要複用的是這個**事件／用途分類 → 專用視窗自動展開 → 結果格式化呈現**模式，不是只複製數學面板，也不是任何訊息都開同一個大面板。

後續驗收需分開確認：觸發意圖是否正確、選中的視窗是否正確、資料是否真的取得、結果格式是否合適，以及 loading／empty／error 是否可見。否定句、引用關鍵字、多用途同時出現時的行為尚未定義，不能把目前的 regex 視為完整意圖解析器。
