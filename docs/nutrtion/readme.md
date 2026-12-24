# AI Fitness Coach｜營養菜單、資料庫與 MCP 模組

慢跑教練期末專案的營養模組，負責人：王順陞。

- 小組主倉：<https://github.com/115NCHUAIOT/ai-fitness-coach>（流程：功能分支 → PR 到 `dev` → 穩定後進 `main`）
- 小組設計文件：[design.md](../design.md)
- 雲端展示（Swagger）：<https://ai-fitness-nutrition-beige.vercel.app/docs>
- 給 AI agent 的串接規格：[INTEGRATION.md](integration.md)
- 詳細操作與部署筆記：[NUTRITION.md](nutrition.md)

## 1. 模組簡介與負責範圍

這個模組依「跑前或跑後、跑量、體重、飲食型態、過敏原」推薦超商常見食品的搭配，並記錄使用者已確認的實際攝取量。範圍：

| 負責 | 不負責 |
|---|---|
| 超商常見食品的營養資料（`nutrition_product`） | 食物照片辨識與熱量估計（允柔） |
| 跑前／跑後菜單推薦（只預覽），使用者確認後保存 | 對話、人像與教練層 UI（Shaun） |
| 每日已確認攝取量的彙總（`nutrition_intake`） | 天氣、定位與路線（怡禎） |
| MCP 工具 `get_nutrition_context`、`recommend_meal_plan` | 主站登入與正式多使用者帳號 |

**資料庫與階段：** 目前先以本機 SQLite 開發及測試，`NUTRITION_DB` 預設為 `sqlite`，可用 `NUTRITION_SQLITE_PATH` 指定路徑（預設 `app/data/nutrition.db`）。完成本機測試並通過本機驗收後，才開始遷移／部署至 Cloudflare D1；不使用 PostgreSQL。此獨立 nutrition 應用已有 D1 REST API 支援，與主專案未來規劃、尚未實作的 D1 Gateway 不同，本機測試不使用 Gateway。food、nutrition 與 weather 可各自獨立啟動，主應用也掛載這三者的路由；food 使用 `config/.env.food.example` 的 `FOOD_DATABASE_PATH` 和 `DATA_DIR`，weather 不需要資料庫。

## 2. 架構

```mermaid
flowchart LR
    FE["前端／教練層<br/>（Shaun 的對話 UI、允柔的照片流程）"] -->|"HTTPS + Bearer token"| API["FastAPI<br/>app/backend/nutrtion/app.py → app/backend/nutrtion/nutritionCore/api.py"]
    API -->|"每次請求啟動 stdio 子程序<br/>（context / preview）"| MCP["MCP server<br/>app/backend/nutrtion/nutritionCore/server.py"]
    API -->|"保存、歷史、攝取量直接查詢"| DB
    MCP --> DB{"NUTRITION_DB"}
    DB -->|"sqlite（本機）"| SQLITE[("app/data/nutrition.db")]
    DB -->|"d1（Vercel）"| D1[("Cloudflare D1<br/>REST API")]
```

- `GET /api/nutrition/context` 和 `POST /api/meal-plans/preview` 會**每次請求**啟動一個 stdio MCP 子程序，呼叫工具後關閉（逾時 20 秒）。
- 保存菜單、查歷史、同步攝取量等寫入操作由 FastAPI 直接查詢資料庫，不經過 MCP。Agent 只能預覽，保存一定要經過主 API 和使用者確認。

## 3. Windows 快速開始

需要 Python 3.11 或 3.12。在專案根目錄的 PowerShell 執行：

```powershell
.\scripts\windows\startNutritionLocal.cmd
```

啟動檔需要時透過根目錄 `install.py` 建立 `app/.venv`、安裝依賴、初始化 `app/data/nutrition.db`，然後在終端印出：

```
Swagger: http://127.0.0.1:8000/docs
Paste this local token into Authorize: <這次啟動產生的 64 字元 token>
```

**token 每次啟動都會重新產生**，只對這台電腦的本機伺服器有效。Swagger 操作方式：

1. 開啟 <http://127.0.0.1:8000/docs>，按右上角 **Authorize**。
2. 在 `HTTPBearer` 的 Value 欄位貼上終端那串 token（**不要**加 `Bearer ` 前綴，Swagger 會自動加），按 Authorize → Close。
3. 展開任一端點 → **Try it out** → 填入 body → **Execute**。

雲端 <https://ai-fitness-nutrition-beige.vercel.app/docs> 的 demo token 存在 Vercel 的環境變數中，需要時請私下向王順陞索取，不要貼到群組、程式碼或截圖。

## 4. API 一覽

所有端點都需要 `Authorization: Bearer <token>`。完整的 request/response 與錯誤處理見 [INTEGRATION.md](integration.md)。

| 方法 | 路徑 | 用途 | 誰會呼叫 |
|---|---|---|---|
| GET | `/api/nutrition/context?day=YYYY-MM-DD` | 當日已確認的攝取量彙總（經 MCP） | Shaun（教練層） |
| POST | `/api/meal-plans/preview` | 依條件預覽最多 5 組搭配（經 MCP，不保存） | Shaun（距離來自怡禎） |
| POST | `/api/meal-plans` | 使用者按下確認後保存一組預覽菜單（需 `Idempotency-Key`） | Shaun |
| GET | `/api/meal-plans?offset=0` | 已保存菜單的歷史（每頁 50 筆，日期新到舊） | Shaun／前端 |
| GET | `/api/meal-plans/{plan_id}` | 單筆已保存菜單 | Shaun／前端 |
| DELETE | `/api/meal-plans/{plan_id}` | 刪除已保存菜單（204） | Shaun／前端 |
| PUT | `/api/meals/{meal_id}` | 同步一筆使用者已確認或修正的餐點營養（可重送） | 允柔 |
| DELETE | `/api/meals/{meal_id}` | 使用者刪除餐點時移除該筆攝取量（204） | 允柔 |

## 5. 推薦條件與目標值

`POST /api/meal-plans/preview` 的 body（`Preferences`，不接受未列出的欄位）：

| 欄位 | 必填 | 預設值 | 可用值與限制 |
|---|---|---|---|
| `occasion` | 是 | — | `before_run`（跑前 1–2 小時）、`after_run` |
| `distance_km` | 否 | `null`，以 10 km 計算 | > 0 且 ≤ 100 |
| `weight_kg` | 否 | `null`，以 60 kg 計算 | 30–200 |
| `diet` | 否 | `omnivore` | `omnivore`、`vegetarian`（排除含肉魚）、`vegan`（只留全植物性） |
| `avoid` | 否 | `[]` | `shellfish`、`mango`、`peanut`、`milk`、`egg`、`tree_nut`、`sesame`、`gluten`、`soy`、`fish`、`sulfite`；有任何排除條件時，過敏原未核對（空白）的商品也會被排除 |
| `budget_twd` | 否 | `null` | 整數 1–2000；整組 `price_twd` 超過預算的不會入選（沒有價格的商品也不會入選） |
| `stores` | 否 | `[]`（全部） | `7-11`、`family`、`hilife`、`ok`；`generic` 商品視為各家都有 |

> ⚠️ 目前 33 項商品全部是 `store=generic`，因此 `stores` 實際上不影響結果。33 項都有價格，但**全部是估計值**（`price_basis=estimate`），不是實際售價；有估計價格時，回傳的 `message` 會加上「價格為估計值，非實際售價，請以門市標價為準。」

價格欄位：每件商品有 `price_twd` 與 `price_basis`（`retail`＝門市或官網核對的售價、`wholesale`＝由批發行情換算、`estimate`＝粗估）。整組的 `price_basis` 取最不確定的一種：任一件是 `estimate` 就是 `estimate`，否則任一件是 `wholesale` 就是 `wholesale`，否則為 `retail`；任一件沒有價格時，整組的 `price_twd` 與 `price_basis` 都是 `null`。

**目標值計算**（常數集中在 `nutritionCore/service.py` 開頭）：

| | 碳水（g/kg 體重） | 蛋白質（g/kg） | 脂肪 |
|---|---|---|---|
| 跑前 `before_run` | ≤ 5 km：0.5；≤ 15 km：0.75；更長：1.0 | 0.1 | 上限 10 g |
| 跑後 `after_run` | ≤ 5 km：0.6；≤ 15 km：1.0；更長：1.2 | 0.3 | 不限 |

例如跑後 10 km、65 kg：碳水 65 g、蛋白質 19.5 g。回傳的 `targets.assumed_weight`／`assumed_distance` 為 `true` 時，代表使用了預設的 60 kg／10 km。

組合規則：每餐 1–3 件商品、同一家店；每種角色最多一件（蛋白質可兩件），且至少要有一件 `carb`、`main` 或 `fruit`。依「碳水差距＋蛋白質不足（過量只算一半）＋跑前脂肪超標」排序，取前 5 組。

**同群替換**：排序只看營養目標。若有 `seeds/foodClusters.json`，推薦結果的 `substitutes` 會替每個品項列出最多 2 個同群、同角色且通過相同過敏原、飲食類型、通路與預算限制的商品（依換掉後整組分數排序）。保存時不含這個欄位；缺檔時只是沒有建議。分群方法見[演算法報告](../algorithm/report.md)。

**這些數值是一般運動營養的經驗值，用於課堂專案展示，不是醫療或個人化營養建議。**

## 6. 各組員的串接方式

### 允柔（食物照片辨識與熱量估計）
- 使用者**確認或修正**一筆餐點後，呼叫 `PUT /api/meals/{meal_id}`，body 為 `{"day","kcal","protein_g","carbs_g","fat_g"}`。
- `meal_id` 用妳那邊**穩定不變**的餐點 ID（只能含英數字和 `. _ : -`，最長 128 字元）。同一個 `meal_id` 重送會覆蓋同一筆，所以修正或網路重試都直接重送即可。
- 使用者刪除餐點時呼叫 `DELETE /api/meals/{meal_id}`。
- 只同步「使用者已確認」的數值；辨識中的草稿不要送。

### Shaun（對話與人像，教練層）
1. 教練對話中呼叫 `POST /api/meal-plans/preview` 取得推薦，**顯示回傳的 `message`** 和各組的 `name`、`nutrients`、`targets`。
2. 使用者**明確按下確認**某一組之後，才呼叫 `POST /api/meal-plans`：
   - header `Idempotency-Key`：每一次確認動作產生一個新的 UUID（同一次動作的網路重試沿用同一個）。
   - body：預覽時送出的條件**原封不動**，加上 `day`、`recipe_id`（＝該組預覽回傳的 `id`）和 `version`（＝該組預覽回傳的 `version`）。
3. 收到 409 時重新預覽，並請使用者再確認一次。
4. 需要當日已攝取量時呼叫 `GET /api/nutrition/context?day=YYYY-MM-DD`（使用者當地日期）；`missing_records=true` 代表當天沒有已確認的餐點，營養欄位為 `null`。

### 怡禎（天氣、定位與路線）
- 把規劃路線的距離（公里）作為 `distance_km` 傳給教練層，用於 preview。
- `occasion` 依使用情境決定：出發前規劃 → `before_run`；跑完或結束路線後 → `after_run`。
- 天氣目前**不影響**推薦，列為未來擴充項目（例如高溫時增加運動飲料的權重）。

## 7. 身分驗證（目前的限制）

`current_owner`（`nutritionCore/api.py`）目前只認得環境變數 `NUTRITION_DEMO_TOKENS` 中列出的 token，格式為 `{"使用者ID": "至少 32 字元的 token"}`。**雲端目前只設定了單一 demo 使用者**，所有拿到這個 token 的人都會看到同一份資料，還不能當作正式的多使用者系統。

改成正式多使用者有兩種做法：

1. **掛進主程式**：在主站的 FastAPI 中 `app.include_router(router)`（`from backend.nutrtion.nutritionCore.api import router, current_owner`），並設定 `app.dependency_overrides[current_owner] = 主站的登入驗證函式`，讓它回傳已驗證、穩定的使用者 ID。
2. **維持獨立服務**：另外設計服務間驗證（例如主站簽發、本模組驗證的短效 token），目前尚未實作。

## 8. 部署與環境變數

以下為獨立版／舊版 Vercel 部署說明；入口為 `app/backend/nutrtion/app.py`，依賴清單目前位於 `config/requirements-nutrition.txt`。部署前須依 Vercel 專案根目錄配置依賴。環境變數只設定在伺服器端：

| 變數 | 用途 |
|---|---|
| `NUTRITION_DB` | `sqlite`（本機，預設）或 `d1`（Vercel 上必須是 `d1`） |
| `NUTRITION_SQLITE_PATH` | 選填，本機 SQLite 路徑，預設 `app/data/nutrition.db` |
| `CLOUDFLARE_ACCOUNT_ID` | D1 所屬的 Cloudflare 帳號 ID |
| `CLOUDFLARE_D1_DATABASE_ID` | D1 資料庫 ID |
| `CLOUDFLARE_API_TOKEN` | 限定該帳號、具 D1 讀寫權限的 API Token |
| `NUTRITION_DEMO_TOKENS` | demo 使用者對 token 的 JSON（見第 7 節） |

D1 初始化與更新商品的指令見 [NUTRITION.md](nutrition.md#d1-與-vercel)。

## 9. 資料來源與限制

- 商品共 33 項，全部 `store=generic`、`data_status=unverified`：
  - 28 項 `fda-`：衛福部食藥署「食品營養成分資料集」（[開放資料 JSON](https://data.fda.gov.tw/data/opendata/export/20/json)）每 100 g 數值，依**假設份量**換算成每份；`source_url` 結尾的 `#編號` 是食藥署的整合編號。運動飲料的脂肪原始資料為空值，以 0 計。
  - 5 項 `generic-`：起始資料，USDA FoodData Central 每 100 g 數值乘上假設份量（測試依賴這 5 列，請勿修改）。
- **沒有收錄任何超商品牌商品**：超商官網缺少完整營養標示，因此採用通用食品數值。
- **價格全部是估計值**：33 項的 `price_twd` 由 `docs/nutrtion/priceEstimates.csv` 的超商常見價位粗估填入，`price_basis=estimate`，沒有逐項到門市核對，也不一定和本模組假設的份量完全一致（例如鮮奶以 290 ml 的瓶裝估價，營養則以 300 g 計算）。
- 補價格的方式：先編輯 `docs/nutrtion/priceEstimates.csv`（`matches` 欄位是以分號分隔的關鍵字，比對商品名稱，越前面的列越優先），再執行：

  ```powershell
  ..\..\.venv\Scripts\python.exe -m nutritionCore.applyPriceEstimates           # 預覽對照
  ..\..\.venv\Scripts\python.exe -m nutritionCore.applyPriceEstimates --write   # 寫回 products.csv
  ..\..\.venv\Scripts\python.exe -m nutritionCore.importProducts seeds/products.csv
  ```

  這個工具只會填入**還沒有價格**的列，並把它們標為 `estimate`；已經有價格的列會保留。
- 只有生鮮樣品的品項（例如雞胸肉、地瓜、鮭魚）沒有收錄，避免用生重數值代表熟食。
- 選用的資料擴充方式：[docs/PRODUCT_DATA_PROMPT.md](productDataPrompt.md)（把 Prompt 貼給 AI 助手，從食藥署資料整理新品項）。

## 測試

在 `app/backend/nutrtion/` 執行：

```powershell
$env:PYTHONPATH = "..\.."
..\..\.venv\Scripts\python.exe -m unittest discover -s tests -p testNutrition.py
```

測試會建立暫存 SQLite，經過 HTTP 路由與實際的 MCP 握手；D1 介面以模擬 HTTP 回應驗證。

## 目錄結構

以下路徑相對於 `app/backend/nutrtion/`；Windows 啟動檔位於倉庫根目錄的 `scripts/windows/startNutritionLocal.cmd`。

```
app.py                         獨立部署入口（Vercel）
nutritionCore/
  api.py                       FastAPI 路由、Bearer 驗證、啟動 MCP 子程序
  server.py                    stdio MCP server（兩個工具）
  service.py                   推薦邏輯、目標值常數、保存與攝取量
  db.py                        SQLite／D1 查詢介面、本機初始化
  import_products.py           驗證 seeds/products.csv 並產生 products.sql
  applyPriceEstimates.py     依 docs/nutrtion/priceEstimates.csv 為沒有價格的商品填入估計價格
migrations/nutrition/          資料表定義（SQLite 與 D1 共用）
seeds/
  products.csv                 商品資料（人工編輯的來源）
  products.sql                 由 import_products 產生，勿手改
  nutrition.sql                展示用食材與食譜
tests/testNutrition.py        單元與整合測試
docs/PRODUCT_DATA_PROMPT.md    選用：用 AI 助手擴充食藥署資料
docs/nutrtion/priceEstimates.csv       估計價格對照表（apply_price_estimates 使用）
NUTRITION.md                   詳細操作與部署筆記
INTEGRATION.md                 給組員 AI agent 的串接規格
```
