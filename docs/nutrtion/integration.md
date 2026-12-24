# 營養模組串接規格（INTEGRATION）

這份文件是串接營養模組的規格，請依此修改你負責的模組。

- 規格以 `app/backend/nutrtion/nutritionCore/api.py`、`service.py`、`server.py` 的實際程式為準；以下範例是用 `fastapi.testclient.TestClient` 與暫存 SQLite 實際呼叫取得的輸出。為避免誤判為機密，`version` 只保留頭尾，實際值是 64 個小寫十六進位字元。
- Base URL：雲端 `https://ai-fitness-nutrition-beige.vercel.app`；本機 `http://127.0.0.1:8000`。
- 所有日期都用 ISO 格式 `YYYY-MM-DD`，代表**使用者當地的日曆日期**。
- 所有營養數值的單位：`kcal`；`protein_g`、`carbs_g`、`fat_g` 為公克。

---

## 0. 共通規則

### 0.1 Headers

| Header | 何時需要 | 值 |
|---|---|---|
| `Authorization` | **所有端點** | `Bearer <token>`。token 由伺服器端的 `NUTRITION_DEMO_TOKENS` 決定（見 README 第 7 節） |
| `Content-Type` | 有 body 的請求 | `application/json` |
| `Idempotency-Key` | 只有 `POST /api/meal-plans` | 1–128 字元，見 0.3 |

### 0.2 必須遵守的規則

1. **推薦只能預覽。** `recommend_meal_plan` 和 `POST /api/meal-plans/preview` 都不會保存。必須等使用者**明確確認**某一組之後，才能呼叫 `POST /api/meal-plans`。Agent 不可以自行替使用者保存。
2. **token 不得寫進前端 JavaScript，也不得提交到 Git**（包括 `.env`、設定檔、測試、截圖、文件）。token 只能放在伺服器端的環境變數或秘密管理中，由你的後端代為呼叫本模組。
3. **Idempotency-Key**：每一次「使用者按下確認」的動作，用 `crypto.randomUUID()`（JS）或 `uuid.uuid4()`（Python）產生一個新的 UUID。只有在**同一個動作**因網路錯誤重試時，才沿用同一個 key。不同的保存請求絕對不要共用 key。
4. **version 一定要用預覽回傳的值。** 把使用者選中那一組的 `version` 原樣帶回。不可以自行計算、不可以沿用之前的預覽、也不可以從別的組合複製。商品資料或條件只要有變動，`version` 就會不同，伺服器會回 409。
5. **`data_status` 為 `unverified` 時，必須向使用者顯示回傳的 `message`。** 目前所有商品都是 `unverified`。
6. 保存時的 body 必須是**預覽時送出的同一份條件**，再加上 `day`、`recipe_id`、`version`。不可以增加其他欄位（會回 422），也不可以改動條件（會回 409）。

### 0.3 錯誤回應格式

- 401／404／409／503／504：`{"detail": "<繁體中文訊息>"}`
- 422：FastAPI 驗證錯誤，`{"detail": [{"type", "loc", "msg", "input", "ctx"?}]}`；`loc` 會指出出錯的欄位，例如 `["body","kcal"]`、`["header","idempotency-key"]`、`["path","meal_id"]`。

### 0.4 狀態碼與處理方式

| 狀態碼 | 意義 | 呼叫端怎麼處理 |
|---|---|---|
| 200 | 成功，有 JSON body | 解析 body |
| 204 | 成功，沒有 body | 不要解析 body |
| 401 | 沒有帶 token、token 錯誤或太短。`{"detail":"需要登入或有效的展示權杖。"}` | 不要自動重試；檢查伺服器端的 token 設定，或請使用者重新登入 |
| 404 | 菜單不存在，或屬於其他使用者。`{"detail":"找不到菜單。"}`（只有 `GET /api/meal-plans/{plan_id}` 會回） | 從清單移除該筆，或提示已刪除 |
| 409 | 見各端點：Idempotency-Key 重複使用，或菜單／條件已變更 | 依 `detail` 處理：換新的 key，或重新預覽並請使用者再確認 |
| 422 | request 格式不符（欄位缺漏、型別、範圍、enum、多餘欄位、`meal_id` 格式） | 這是呼叫端的 bug，依 `loc` 修正 request，不要重試 |
| 503 | MCP 子程序或資料庫無法使用。`{"detail":"營養工具暫時無法使用。"}`（只有 context 和 preview 會回） | 向使用者顯示「營養建議暫時無法使用」，稍後再試（建議指數退避，最多 2–3 次） |
| 504 | MCP 工具超過 20 秒。`{"detail":"營養工具逾時，請稍後重試。"}`（只有 context 和 preview 會回） | 同 503 |

> 補充：保存、歷史、攝取量同步等端點直接查詢資料庫，沒有包成 503。資料庫故障時會變成未處理的 **500**，請和 503 用同樣方式處理。

---

## 1. `GET /api/nutrition/context`

取得某天**已確認**的攝取量彙總（經過 MCP 工具 `get_nutrition_context`）。預覽或保存菜單**都不會**增加攝取量，只有 `PUT /api/meals/{meal_id}` 的資料會被計入。

- Query：`day`（必填，`YYYY-MM-DD`）
- 回應 200：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `day` | string | 查詢的日期 |
| `missing_records` | boolean | 當天沒有任何已確認餐點時為 `true` |
| `meals` | integer | 已確認餐點數 |
| `kcal`、`protein_g`、`carbs_g`、`fat_g` | number 或 `null` | 合計；`missing_records=true` 時全部為 `null` |

範例：`GET /api/nutrition/context?day=2026-12-09`

當天沒有紀錄：
```json
{"day": "2026-12-09", "missing_records": true, "meals": 0, "kcal": null, "protein_g": null, "carbs_g": null, "fat_g": null}
```
同步一筆餐點之後：
```json
{"day": "2026-12-09", "missing_records": false, "meals": 1, "kcal": 450.0, "protein_g": 20.0, "carbs_g": 60.0, "fat_g": 12.0}
```
錯誤：401、422（`day` 缺漏或格式錯誤）、503、504。

---

## 2. `POST /api/meal-plans/preview`

依條件預覽最多 5 組搭配（經過 MCP 工具 `recommend_meal_plan`），**不保存**。

### Request schema（`Preferences`，`additionalProperties: false`）

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["occasion"],
  "properties": {
    "occasion":    {"enum": ["before_run", "after_run"]},
    "diet":        {"enum": ["omnivore", "vegetarian", "vegan"], "default": "omnivore"},
    "avoid":       {"type": "array", "maxItems": 11, "default": [],
                    "items": {"enum": ["shellfish", "mango", "peanut", "milk", "egg", "tree_nut",
                                       "sesame", "gluten", "soy", "fish", "sulfite"]}},
    "distance_km": {"type": ["number", "null"], "exclusiveMinimum": 0, "maximum": 100, "default": null},
    "weight_kg":   {"type": ["number", "null"], "minimum": 30, "maximum": 200, "default": null},
    "budget_twd":  {"type": ["integer", "null"], "exclusiveMinimum": 0, "maximum": 2000, "default": null},
    "stores":      {"type": "array", "maxItems": 4, "default": [],
                    "items": {"enum": ["7-11", "family", "hilife", "ok"]}}
  }
}
```

- `distance_km` 為 `null` 時以 10 km 計算，`weight_kg` 為 `null` 時以 60 kg 計算；回傳的 `targets.assumed_distance`／`assumed_weight` 會是 `true`。
- 有任何 `avoid` 時，過敏原未核對（`allergens: null`）的商品會被排除。
- `budget_twd`：整組 `price_twd` 超過預算的組合不會入選；沒有價格的商品也不會入選。目前 33 項商品都有價格，但**全部是估計值**（`price_basis=estimate`）。實測：`budget_twd: 60` 會回傳 5 組 45–60 元的組合；`budget_twd: 5` 回傳空清單（最便宜的單品是 6 元）。
- `stores` 目前不影響結果（全部是 `generic`）。

### Request 範例
```json
{"occasion": "after_run", "distance_km": 10, "weight_kg": 65, "avoid": ["soy"]}
```

### Response 200
```json
{
  "plans": [
    {
      "id": "fda-boiled-egg+fda-mantou+fda-yogurt-plain",
      "name": "水煮蛋 + 白饅頭 + 原味優格（全脂凝態發酵乳）",
      "store": "generic",
      "store_name": "各通路常見",
      "items": [
        {
          "id": "fda-boiled-egg",
          "store": "generic",
          "name": "水煮蛋",
          "role": "protein",
          "serving_desc": "1 顆（約 55 g，份量為假設）",
          "source_url": "https://data.fda.gov.tw/data/opendata/export/20/json#K0111101",
          "verified_on": null,
          "data_status": "unverified",
          "diet": "vegetarian",
          "allergens": ["egg"],
          "serving_g": 55.0,
          "price_twd": 15,
          "price_basis": "estimate",
          "kcal": 79.2,
          "protein_g": 7.7,
          "carbs_g": 0.94,
          "fat_g": 5.06
        },
        {
          "id": "fda-mantou",
          "store": "generic",
          "name": "白饅頭",
          "role": "carb",
          "serving_desc": "1 個（約 100 g，份量為假設）",
          "source_url": "https://data.fda.gov.tw/data/opendata/export/20/json#R2400201",
          "verified_on": null,
          "data_status": "unverified",
          "diet": "vegan",
          "allergens": ["gluten"],
          "serving_g": 100.0,
          "price_twd": 20,
          "price_basis": "estimate",
          "kcal": 248.0,
          "protein_g": 8.1,
          "carbs_g": 51.3,
          "fat_g": 1.2
        }
      ],
      "nutrients": {"kcal": 424.2, "protein_g": 18.9, "carbs_g": 65.84, "fat_g": 9.56},
      "price_twd": 65,
      "price_basis": "estimate",
      "targets": {"carbs_g": 65.0, "protein_g": 19.5, "fat_max_g": null,
                  "assumed_weight": false, "assumed_distance": false},
      "data_status": "unverified",
      "version": "ff5e4244…0151"
    }
  ],
  "message": "部分商品營養值尚未依包裝標示查核，僅供參考；購買時請以包裝標示為準。價格為估計值，非實際售價，請以門市標價為準。"
}
```
（實際回傳 5 組；此處只列第 1 組，第 3 件商品 `fda-yogurt-plain` 也省略。）

Plan 欄位：

| 欄位 | 說明 |
|---|---|
| `id` | 商品 id 依字母排序後以 `+` 連接；保存時當作 `recipe_id` |
| `name` | 給使用者看的組合名稱 |
| `store`／`store_name` | 這組的通路；全部是 generic 時為 `generic`／`各通路常見` |
| `items[]` | 每件商品：`role` 是 `carb`／`protein`／`main`／`fruit`／`drink` 之一；`allergens` 為 `[]` 代表已核對不含、`null` 代表未核對；營養值為每份 |
| `nutrients` | 整組合計 |
| `price_twd` | 整組合計價格（元）；任一商品沒有價格時為 `null` |
| `price_basis` | 價格來源：`retail`（門市或官網核對）、`wholesale`（批發行情換算）、`estimate`（粗估）。取組內最不確定的一種：有任一 `estimate` 就是 `estimate`，否則有任一 `wholesale` 就是 `wholesale`，否則為 `retail`；`price_twd` 為 `null` 時也是 `null`。`items[]` 內的每件商品也有自己的 `price_twd`／`price_basis` |
| `targets` | 這次條件算出的目標值；`fat_max_g` 只有跑前為 10，跑後為 `null` |
| `data_status` | 全部商品都是 `verified` 才會是 `verified` |
| `version` | 64 字元十六進位，保存時原樣帶回 |

`message` 由兩段組成。第一段（三選一）：
- 有 `unverified` 商品：`"部分商品營養值尚未依包裝標示查核，僅供參考；購買時請以包裝標示為準。"`
- 全部 `verified`：`"營養值依包裝標示整理，僅供一般飲食參考，非醫療建議。"`
- 沒有結果（`plans: []`）：`"目前沒有符合全部條件的搭配，可放寬預算、通路或排除條件。"`（實測：送出 `{"occasion":"after_run","budget_twd":5}` 會得到空清單）

第二段（依回傳的所有 plan 判斷，可能沒有）：
- 任一組的 `price_basis` 是 `estimate`：接上 `"價格為估計值，非實際售價，請以門市標價為準。"`（目前一律會出現）
- 否則，任一組是 `wholesale`：接上 `"價格由批發行情換算，通常低於零售價。"`

顯示價格時，`price_basis` 不是 `retail` 的話，請標示為估計價格。

**分群欄位**：有 `foodClusters.json` 時，`items[]` 另含 `cluster_id`（整數）與 `cluster_name`（字串）；沒有分群資料的商品不保證有值。上方範例是加入分群前擷取的輸出，未列出這兩個欄位。

**同群替換**：預覽回傳的每個 plan 另含 `substitutes`，格式為 `{品項 id: [{"id": …, "name": …}]}`，每個品項最多 2 個，沒有替代品的品項不會出現。它在 `version` 算好之後才附上，保存的菜單不含此欄位。

### 錯誤
- 422 範例（不支援的過敏原）：送出 `{"occasion":"after_run","avoid":["peanuts"]}`
  ```json
  {"detail": [{"type": "literal_error", "loc": ["body", "avoid", 0], "msg": "Input should be 'shellfish', 'mango', 'peanut', 'milk', 'egg', 'tree_nut', 'sesame', 'gluten', 'soy', 'fish' or 'sulfite'", "input": "peanuts", "ctx": {"expected": "'shellfish', 'mango', 'peanut', 'milk', 'egg', 'tree_nut', 'sesame', 'gluten', 'soy', 'fish' or 'sulfite'"}}]}
  ```
- 503 範例（資料庫設定錯誤，MCP 子程序失敗）：`{"detail": "營養工具暫時無法使用。"}`
- 401、504：見 0.4。

---

## 3. `POST /api/meal-plans`

保存使用者確認的一組菜單。**只在使用者明確確認後呼叫。**

- Header：`Idempotency-Key`（必填，1–128 字元，建議 UUID v4）
- Body schema：`Preferences` 的全部欄位（必須和預覽時相同），加上：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `day` | string（date） | 這份菜單要算在哪一天 |
| `recipe_id` | string（1–400 字元） | 預覽回傳的那一組 `id` |
| `version` | string（`^[a-f0-9]{64}$`） | 預覽回傳的那一組 `version` |

### Request 範例
```
POST /api/meal-plans
Authorization: Bearer <token>
Idempotency-Key: 4f0c2c1e-8a8e-4c55-9d1b-2f4c3a9b7e10
```
```json
{"occasion": "after_run", "distance_km": 10, "weight_kg": 65, "avoid": ["soy"],
 "day": "2026-12-09", "recipe_id": "fda-boiled-egg+fda-mantou+fda-yogurt-plain",
 "version": "4814f8a4…f20b（實際送出 64 字元完整值）"}
```

### Response 200
```json
{"id": "1eac22dc-7515-4154-908b-e58c49110620"}
```
用同一個 key、同一個 body 重送，會回傳**同一個** `id`（實測相同），所以網路逾時後可以安全重試。

### 錯誤
| 狀態 | `detail` | 原因 | 處理 |
|---|---|---|---|
| 409 | `請為不同的保存要求使用新的 Idempotency-Key。` | 同一個 key 搭配不同的 body（實測：只改 `day` 就會觸發） | 產生新的 UUID 再送；檢查是否誤用舊 key |
| 409 | `菜單內容或條件已變更，請重新預覽。` | `version` 不符、`recipe_id` 不在條件允許的範圍內（例如含排除的過敏原），或商品資料已更新 | 重新呼叫 preview，讓使用者重新選擇並確認，再用新的 key 保存 |
| 422 | 例：`{"detail": [{"type": "missing", "loc": ["header", "idempotency-key"], "msg": "Field required", "input": null}]}` | 缺少 header、`version` 格式錯誤、多餘欄位等 | 修正 request |
| 401 | 見 0.4 | | |

---

## 4. `GET /api/meal-plans`

- Query：`offset`（選填，整數 ≥ 0，預設 0）。每次最多 50 筆，依 `day` 由新到舊排序。
- Response 200：陣列，每筆 `{"id", "day", "plan"}`；`plan` 是保存當下的完整 plan 快照（格式同 preview 的單組 plan，包含完整 `version`）。

```json
[{"id": "1eac22dc-7515-4154-908b-e58c49110620", "day": "2026-12-09",
  "plan": {"id": "fda-boiled-egg+fda-mantou+fda-yogurt-plain", "name": "水煮蛋 + 白饅頭 + 原味優格（全脂凝態發酵乳）", "store": "generic", "...": "同 preview 的 plan"}}]
```
沒有資料時回 `[]`。錯誤：401、422（offset < 0）。

## 5. `GET /api/meal-plans/{plan_id}`

- Path：`plan_id` 為保存時回傳的 UUID（格式錯誤會回 422）。
- Response 200：`{"id", "day", "plan"}`，格式同上。
- 404：`{"detail": "找不到菜單。"}`（不存在、已刪除，或屬於其他使用者）。

## 6. `DELETE /api/meal-plans/{plan_id}`

- Response **204**，沒有 body。菜單不存在或屬於其他使用者時**一樣回 204**（不會洩漏是否存在），所以可以重複呼叫。
- 錯誤：401、422（UUID 格式錯誤）。

---

## 7. `PUT /api/meals/{meal_id}`（允柔）

使用者確認或修正一筆餐點後，同步該餐的營養。同一個 `meal_id` 重送會**更新同一筆**（upsert），可以安全重試。

- Path：`meal_id`，1–128 字元，正規表示式 `^[A-Za-z0-9._:-]+$`。請用照片模組中穩定不變的餐點 ID。
- Body schema（`ConfirmedMeal`）：

| 欄位 | 型別 | 限制 |
|---|---|---|
| `day` | string（date） | 必填 |
| `kcal` | number | 必填，≥ 0，不可為 NaN／Infinity |
| `protein_g` | number | 同上 |
| `carbs_g` | number | 同上 |
| `fat_g` | number | 同上 |

### Request 範例
```
PUT /api/meals/photo-123
```
```json
{"day": "2026-12-09", "kcal": 450, "protein_g": 20, "carbs_g": 60, "fat_g": 12}
```
Response：**204**，沒有 body。

### 錯誤
- 422（數值為負）：
  ```json
  {"detail": [{"type": "greater_than_equal", "loc": ["body", "kcal"], "msg": "Input should be greater than or equal to 0", "input": -1, "ctx": {"ge": 0.0}}]}
  ```
- 422（`meal_id` 含空白等不允許的字元，例如 `bad id`）：
  ```json
  {"detail": [{"type": "string_pattern_mismatch", "loc": ["path", "meal_id"], "msg": "String should match pattern '^[A-Za-z0-9._:-]+$'", "input": "bad id", "ctx": {"pattern": "^[A-Za-z0-9._:-]+$"}}]}
  ```
- 401：見 0.4。

## 8. `DELETE /api/meals/{meal_id}`（允柔）

使用者刪除餐點時呼叫。Response **204**；`meal_id` 不存在時也回 204，可以重複呼叫。錯誤：401、422（`meal_id` 格式）。

---

## 9. MCP 工具

MCP server 是 `app/backend/nutrtion/nutritionCore/server.py`（`FastMCP("nutrition")`，stdio 傳輸）。它**不對外開放**：使用者身分由宿主程式透過環境變數 `NUTRITION_OWNER` 傳入，所以只能由已完成驗證的後端啟動。HTTP 端點就是透過 `app/backend/nutrtion/nutritionCore/api.py` 的 `call_tool` 來呼叫它。教練層如果和本模組在同一個 Python 程式中，可以直接呼叫：

```python
from backend.nutrtion.nutritionCore.api import call_tool
result = await call_tool(owner_id, "recommend_meal_plan", {"preferences": {"occasion": "after_run", "distance_km": 10}})
```
`call_tool` 每次都會啟動並關閉一個子程序，20 秒逾時；失敗時會丟出 `HTTPException(503)`，逾時則丟出 `HTTPException(504)`。

### 9.1 `get_nutrition_context`
- 說明：Summarize confirmed food records for the signed-in user and local calendar date.
- 參數（inputSchema）：
  ```json
  {"type": "object", "required": ["day"], "properties": {"day": {"type": "string", "format": "date"}}}
  ```
- 回傳（structuredContent）：與第 1 節的 response 相同，`{"day", "missing_records", "meals", "kcal", "protein_g", "carbs_g", "fat_g"}`。

### 9.2 `recommend_meal_plan`
- 說明：Preview convenience-store meal combos for a run: before/after, distance, weight, budget, stores, diet and allergens. Preview only; saving needs user confirmation.
- 參數（inputSchema）：`{"preferences": Preferences}`，必填；`Preferences` 的 schema 與第 2 節相同（`additionalProperties: false`）。
  ```json
  {"preferences": {"occasion": "before_run", "distance_km": 5, "diet": "vegan"}}
  ```
- 回傳（structuredContent）：與第 2 節的 response 相同，`{"plans": [Plan, ...最多 5 組], "message": string}`。
- 這個工具**只能預覽**。Agent 取得結果後應展示給使用者；保存一定要經過 `POST /api/meal-plans`，並由使用者確認。

---

## 10. 串接檢查清單

### 允柔（食物照片辨識與熱量估計）
- [ ] 只在使用者**確認或修正**後才呼叫 `PUT /api/meals/{meal_id}`，辨識中的草稿不送
- [ ] `meal_id` 使用照片模組中穩定不變的 ID，且符合 `^[A-Za-z0-9._:-]+$`、≤ 128 字元
- [ ] body 只有 `day`、`kcal`、`protein_g`、`carbs_g`、`fat_g`，數值 ≥ 0；`day` 用使用者當地日期
- [ ] 修正餐點時用同一個 `meal_id` 重送；網路失敗可以直接重試
- [ ] 使用者刪除餐點時呼叫 `DELETE /api/meals/{meal_id}`
- [ ] 預期回 204、不解析 body；遇到 422 時修正 request，不重試
- [ ] token 只放在伺服器端，不出現在前端 JS 或 Git

### Shaun（對話與人像，教練層）
- [ ] 推薦時呼叫 `POST /api/meal-plans/preview`，並**顯示 `message`**（目前全部是 `unverified`）
- [ ] 顯示每組的 `name`、`nutrients`、`targets`、`items[].serving_desc`；`plans` 為空陣列時顯示 `message`
- [ ] 可以傳 `budget_twd`；顯示 `price_twd` 時，若 `price_basis` 不是 `retail`，要標示為「估計價格」（目前全部是 `estimate`）
- [ ] 只有使用者**明確按下確認**後，才呼叫 `POST /api/meal-plans`
- [ ] 每次確認動作產生新的 UUID 當 `Idempotency-Key`；只在同一動作重試時沿用
- [ ] 保存的 body = 預覽時的條件（原封不動）+ `day` + `recipe_id`（＝plan.id）+ `version`（＝plan.version）
- [ ] 遇到 409「菜單內容或條件已變更」時重新預覽，請使用者再確認一次
- [ ] 需要當日已攝取量時呼叫 `GET /api/nutrition/context?day=`，並處理 `missing_records=true`（數值為 `null`）
- [ ] 503／504／500 時顯示「暫時無法使用」，並以退避方式重試，最多 2–3 次
- [ ] token 只放在伺服器端，不出現在前端 JS 或 Git

### 怡禎（天氣、定位與路線）
- [ ] 把路線距離換算成公里，作為 `distance_km` 提供給教練層（> 0 且 ≤ 100；沒有距離時傳 `null`，會以 10 km 計算）
- [ ] 依情境提供 `occasion`：出發前 → `before_run`；跑完後 → `after_run`
- [ ] 天氣資料目前**不要**傳給營養模組（沒有對應欄位，多餘欄位會回 422）；未來若要擴充，再與王順陞討論新增欄位
