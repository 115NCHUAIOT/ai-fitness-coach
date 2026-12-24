# 慢跑教練營養模組

## Windows 本機展示

使用 Python 3.11 或 3.12（可用 py 啟動器或 PATH 中的 python），將 ZIP 完整解壓縮，於 PowerShell 執行 `.\scripts\windows\startNutritionLocal.cmd`。啟動檔會建立虛擬環境、安裝依賴、初始化 SQLite，在終端顯示本機網址及這次啟動用的權杖。資料留在 app/data/nutrition.db，重開後仍可用同一個 demo 身分讀取。本機初始化由啟動檔呼叫 `backend.nutrtion.nutritionCore.db`，會在 nutrition_migration 資料表記錄已執行的 migration，每個 migration 只執行一次，seeds 則每次重新 upsert。

1. 開啟 http://127.0.0.1:8000/docs，按 Authorize，貼上終端顯示的 token。
2. 展開 POST /api/meal-plans/preview，選 Try it out，輸入 `{"occasion":"after_run","distance_km":10,"weight_kg":65,"avoid":["soy"]}`，按 Execute。回傳最多 5 組超商搭配，含各商品、整餐營養、價格、目標值、資料查核狀態與來源。記下其中一筆的 id 與 version。
3. 展開 POST /api/meal-plans，Idempotency-Key 填 demo-save-1。把預覽用的 JSON 原封不動加上 day、recipe_id（填預覽的 id）與 version。執行後會拿到已保存紀錄的 id。相同請求重送會回傳原本的 id；條件或商品資料變了會回 409，請重新預覽。
4. 執行 GET /api/meal-plans 查看歷史。未支援的過敏原會收到 422。
5. GET /api/nutrition/context?day=2026-12-09 只計入實際確認攝取的餐點。沒有資料時回傳 missing_records=true，營養總量為 null。預覽或收藏菜單均不會增加攝取量。

## 推薦條件

| 欄位 | 必填 | 說明 |
|---|---|---|
| occasion | 是 | before_run（跑前 1–2 小時）或 after_run |
| distance_km | 否 | 跑量，未填以 10 km 計 |
| weight_kg | 否 | 體重，未填以 60 kg 計 |
| diet | 否 | omnivore（預設）、vegetarian、vegan |
| avoid | 否 | 依食品過敏原標示分類：shellfish、mango、peanut、milk、egg、tree_nut、sesame、gluten、soy、fish、sulfite |
| budget_twd | 否 | 一餐預算；整組價格超過預算或含未填價格的商品時不會入選。目前價格全部是估計值（price_basis=estimate） |
| stores | 否 | 7-11、family、hilife、ok；未填代表全部。一餐只從同一家店組合，generic 類商品視為各家都有 |

目標值：跑後碳水依跑量 0.6／1.0／1.2 g/kg（≤5 km／≤15 km／更長）、蛋白質 0.3 g/kg；跑前碳水 0.5／0.75／1.0 g/kg、蛋白質 0.1 g/kg、脂肪上限 10 g。這些是一般運動營養的常見經驗值，常數集中在 service.py 開頭，可依組內查到的文獻調整並在報告註明出處；非醫療建議。每餐 1–3 件商品，每種角色最多一件（蛋白質可兩件）。

## 超商商品資料

商品放在 nutrition_product，營養值以**每包裝／每份**計（與超商標示一致）。編輯 `app/backend/nutrtion/seeds/products.csv` 後，在 `app/backend/nutrtion/` 目錄執行：

```powershell
..\..\.venv\Scripts\python.exe -m nutritionCore.importProducts seeds/products.csv
```

驗證通過才會產生 seeds/products.sql；有錯會列出行號，不會寫出檔案。欄位：

| 欄位 | 說明 |
|---|---|
| id | 小寫英數與連字號，例如 711-onigiri-tuna |
| store | 7-11、family、hilife、ok、generic |
| name, serving_desc | 商品名與份量描述（例如「1 個 / 110 g」） |
| role | carb（飯糰、地瓜、麵包）、protein（茶葉蛋、雞胸、無糖豆漿）、main（便當、三明治等完整餐）、fruit、drink |
| serving_g | 選填，每份克數 |
| kcal, protein_g, carbs_g, fat_g | 必填，每份 |
| sodium_mg, price_twd | 選填 |
| price_basis | 選填欄位（舊 CSV 沒有這一欄也能匯入）；retail＝門市或官網核對的售價、wholesale＝批發行情換算、estimate＝粗估。price_twd 與 price_basis 必須同時填或同時留空 |
| diet | vegan、vegetarian、omnivore |
| allergens | none＝已核對無；空白＝未核對（使用者有排除條件時不會入選）；多個用分號分隔 |
| source_url | 必填，官網商品頁或資料集網址 |
| verified_on, data_status | 依包裝或官網核對過填 verified 與日期；推估或份量假設填 unverified |

目前 products.csv 共 33 項：5 項 generic- 起始資料（USDA 每 100 g 數值乘上假設份量）與 28 項 fda- 資料（食藥署食品營養成分資料集每 100 g 數值乘上假設份量），全部標為 unverified；未收錄超商品牌商品。匯入程式會檢查熱量與 4P+4C+9F 是否差距過大，以抓出抄錯的數字。

目前 33 項的價格都是估計值（price_basis=estimate），由 docs/nutrtion/priceEstimates.csv 填入，沒有逐項到門市核對。要為沒有價格的商品補上估計價，先編輯 docs/nutrtion/priceEstimates.csv（matches 欄是以分號分隔的關鍵字，比對商品名稱，越前面的列越優先），再執行：

```powershell
..\..\.venv\Scripts\python.exe -m nutritionCore.applyPriceEstimates           # 預覽，每列顯示對到哪個估計品項
..\..\.venv\Scripts\python.exe -m nutritionCore.applyPriceEstimates --write   # 寫回 seeds/products.csv
..\..\.venv\Scripts\python.exe -m nutritionCore.importProducts seeds/products.csv
```

工具只會填入 price_twd 為空的列並標為 estimate，已經有價格的列（例如日後核對過的 retail）會保留。推薦回傳的 message 會在有估計價格時加上「價格為估計值，非實際售價，請以門市標價為準。」

## 小組串接

FastAPI 路由位於 `app/backend/nutrtion/nutritionCore/api.py`。組內主程式使用 app.include_router(router)，並以 app.dependency_overrides[current_owner] 指向主站現有的登入驗證函式，回傳已驗證的穩定使用者 ID。單獨展示時可使用伺服器環境變數 NUTRITION_DEMO_TOKENS，格式為「使用者 ID 對隨機 token」的 JSON 物件；每個 token 至少 32 字元。雲端請以秘密環境變數管理，不要將 token 加入 Git、前端 JS 或截圖。未設定 token 且無主站登入時，業務端點回傳 401。

教練層可直接 await call_tool(owner, tool, arguments)，owner 由登入層供應。可呼叫 get_nutrition_context(day) 和 recommend_meal_plan(preferences)。每次請求初始化並關閉 stdio MCP session。推薦使用明確傳入的跑前／跑後情境、飲食偏好與排除條件；由教練層從使用者設定與跑步紀錄取得這些值。Agent 只能預覽，保存由主 API 確認。

允柔的餐點流程可在保存或修正後呼叫 service.sync_confirmed_meal(owner, meal_id, ConfirmedMeal(...))，刪除時呼叫 remove_confirmed_meal。使用相同 meal_id 重試會更新同一筆。若主系統日後已有正式 meals 資料表，請改為直接讀該表或在同一交易內更新摘要，以免兩邊紀錄不同步。

展示資料包含 5 項無調味食材、6 組食譜。採用 USDA FoodData Central SR Legacy 2018 年 4 月版，各筆 FDC ID 放在 seeds/nutrition.sql。營養值為每 100 克可食部，乘以配方克數加總。商品品牌、醬料與製程交叉接觸未收錄；目前只支援篩選蛋與大豆，正式商品資料須另核對包裝。早餐／跑後等搭配僅為展示情境。食譜資料尚未改用台灣食藥署數值（商品資料已採用，見上節）。

## D1 與 Vercel

以下是 nutrition 獨立版現有 D1 REST 支援的後續部署筆記：先完成本機 SQLite 測試及驗收，再開始 D1 遷移／部署。預設 `NUTRITION_DB=sqlite`，SQLite 路徑可由 `NUTRITION_SQLITE_PATH` 設定。不使用 PostgreSQL。food、nutrition、weather 目前仍是獨立應用；food 使用 `config/.env.food.example` 的 `FOOD_DATABASE_PATH` 與 `DATA_DIR`，weather 不需要資料庫。未來整合版 D1 Gateway 尚未實作，也不供本機測試使用；它不同於此處獨立版 D1 REST 介面。

以下為獨立版／舊版 Vercel 部署筆記；入口為 `app/backend/nutrtion/app.py`，依賴清單位於 `config/requirements-nutrition.txt`，部署前須依 Vercel 專案根目錄配置依賴。併入已有入口的主專案時，保留主專案入口、合併依賴與忽略清單，只掛載上述 router。

1. 在 Cloudflare 的 D1 頁面建立資料庫，例如 ai-fitness-nutrition，記下 Database ID 和 Account ID。在終端登入 Wrangler，從 `app/backend/nutrtion/` 目錄依序執行以下命令。0001、0002 與 seeds 可重跑；0003 是 ALTER TABLE，只能執行一次（重跑會顯示 duplicate column，代表已經加過）。

   ```powershell
   npx wrangler login
   npx wrangler d1 execute ai-fitness-nutrition --remote --file=migrations/nutrition/0001_catalog.sql
   npx wrangler d1 execute ai-fitness-nutrition --remote --file=seeds/nutrition.sql
   npx wrangler d1 execute ai-fitness-nutrition --remote --file=migrations/nutrition/0002_products.sql
   npx wrangler d1 execute ai-fitness-nutrition --remote --file=migrations/nutrition/0003_price_basis.sql
   npx wrangler d1 execute ai-fitness-nutrition --remote --file=seeds/products.sql
   ```

   之後每次更新商品，重新產生 products.sql 後只需執行最後一行；已有的 id 會更新，不會重複。

2. 建立限定專案所屬 Cloudflare 帳號、有 D1 讀寫權限的 API Token。僅在 Vercel 專案的伺服器端設定 NUTRITION_DB=d1、CLOUDFLARE_ACCOUNT_ID、CLOUDFLARE_D1_DATABASE_ID、CLOUDFLARE_API_TOKEN。獨立展示需另設 NUTRITION_DEMO_TOKENS，或先整合主站登入。
3. 重新部署後在 /docs 重做上面的預覽、保存、查回及刪除步驟。預覽會經過真正的 MCP 子程序，因此也能測出雲端環境是否支援啟動它。若預覽回 503，檢查 D1 設定、初始化及子程序能否啟動；不要改用 /tmp 保存使用者資料。
4. 驗證重新部署後仍能查回前一次保存的菜單。Swagger 展示目前依賴使用者主動操作；前端卡片、正式登入、運動紀錄與照片辨識由主專案整合。

## 驗證

在 `app/backend/nutrtion/` 目錄執行測試前，先將 `PYTHONPATH` 設為 `../..`（PowerShell：`$env:PYTHONPATH = "..\.."`），再執行 `../../.venv/bin/python -m unittest discover -s tests -p testNutrition.py`（Windows 使用 `..\..\.venv\Scripts\python.exe`）。測試會建立暫存 SQLite 並經過 HTTP 路由與實際 MCP 握手。D1 介面另以模擬 HTTP 回應驗證；本機驗收完成後才開始 D1 遷移／部署，屆時再進行遠端驗收。

[Cloudflare D1 REST API](https://developers.cloudflare.com/api/d1/methods/query/) · [USDA FoodData Central](https://fdc.nal.usda.gov/)

## 熱量收支 API

`POST /api/nutrition/energy-balance`（需要與其他營養 API 相同的身分）。`day`、`run_kcal`（0–5000）必填；`daily_kcal`（800–6000）直接填，或改給 `weight_kg`、`height_cm`、`age`（18–100）、`sex`、`activity`（`low`、`light`、`moderate`）由後端估算。身體資料不寫入資料庫。

每日消耗 = (10 × 體重 ＋ 6.25 × 身高 − 5 × 年齡 ＋ 5〔男〕或 −161〔女〕) × 活動係數（1.2／1.375／1.55，係數為小組採用值，不含本次跑步）。剩餘 = 每日消耗 ＋ 跑步 − 當天已確認攝取。當天沒有已確認的紀錄時 `intake_kcal`、`remaining_kcal` 為 `null`，不當成 0。結果為負只顯示超出多少，不建議節食或加跑。

限制：估計值，未用真人資料驗證；跑步熱量含安靜消耗，會稍微重複計算；公式的原始研究對象為 19–78 歲健康成人；不是醫療建議，懷孕、慢性病或有疾病者應詢問專業人員。

來源：Mifflin MD, St Jeor ST, Hill LA, Scott BJ, Daugherty SA, Koh YO. A new predictive equation for resting energy expenditure in healthy individuals. Am J Clin Nutr, 1990, 51(2):241-7. <https://doi.org/10.1093/ajcn/51.2.241>
