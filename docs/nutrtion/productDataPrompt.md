# 商品資料擴充（選用）

目前 `seeds/products.csv` 有 33 項通用食品：5 項 `generic-` 起始資料（USDA 數值 × 假設份量）與 28 項 `fda-` 資料（食藥署數值 × 假設份量），全部標為 unverified。超商官網大多沒有完整營養標示，因此本專案不收錄品牌商品。日後若要擴充通用食品，可把下方 Prompt 貼給 AI 助手，從食藥署資料庫整理。

---

## A. Prompt（貼給 VS Code 裡的 AI 助手）

請幫我為慢跑教練專案，從台灣衛福部食藥署「食品營養成分資料庫」整理通用食品的營養資料，新增到 `seeds/products.csv`。請用繁體中文回報。

**資料來源**（擇一，可跟隨轉址）：
- 食藥署食品營養成分資料庫：https://consumer.fda.gov.tw/Food/TFND.aspx（會轉址，請跟進）
- 或食藥署開放資料平台 https://data.fda.gov.tw/ 搜尋「食品營養成分資料庫」下載整份資料檔，從檔案中查找

**品項**（找不到的直接略過）：茶葉蛋或水煮蛋、香蕉、烤地瓜、白吐司、全麥吐司、無糖豆漿、全脂鮮奶、低脂鮮奶、原味優格、雞胸肉（熟）、白飯、蕎麥麵或涼麵、御飯糰常見米飯（可用白飯）、毛豆、無糖茶（可略）。

**規則（很重要）**：
1. 每一個數字都必須來自你實際開啟的食藥署頁面或下載的資料檔。找不到就略過這一項，**絕對不要憑記憶、推估或其他網站補數字**。
2. 資料庫是每 100 g 的數值。請依下表的假設份量換算成每份（四捨五入到小數兩位），並在 `serving_desc` 寫明「份量為假設」：
   茶葉蛋 1 顆 55 g、香蕉 1 根可食 100 g、地瓜 1 條 150 g、吐司 1 片 35 g、豆漿 1 瓶 400 ml（以 400 g 計）、鮮奶 1 瓶 290 ml（以 300 g 計）、優格 1 杯 100 g、雞胸肉 1 包 100 g、白飯 1 碗 180 g、麵 1 盒 200 g、毛豆 1 盒 100 g。
3. 每列填：`store=generic`、`data_status=unverified`、`verified_on` 留空、`price_twd` 留空、`source_url` 填你開啟的食藥署頁面或資料集網址。
4. `role`：蛋、雞胸、豆漿、鮮奶、優格、毛豆填 protein；飯、麵、吐司、地瓜填 carb；香蕉填 fruit。
5. `diet`：肉類 omnivore；蛋、奶 vegetarian；其他植物性 vegan。
6. `allergens`：蛋類填 egg；奶類填 milk；豆漿、毛豆填 soy；吐司、麵填 gluten；其餘確定無過敏原填 none。不確定就留空。
7. `id` 用 `fda-` 開頭，小寫英數與連字號，例如 `fda-tea-egg`；與現有 `fda-` id 重複時更新那一列。`generic-` 開頭的 5 列是測試依賴的起始資料，**不要修改或刪除**。
8. 欄位順序與標題列不要改：
   `id,store,name,role,serving_desc,serving_g,kcal,protein_g,carbs_g,fat_g,sodium_mg,price_twd,diet,allergens,source_url,verified_on,data_status`

**完成後**：
1. 執行匯入與測試（見文末指令），有錯就修 CSV 重跑，直到匯入顯示 `Wrote N products`、測試全部通過。
2. 回報一個表格：每個品項的食藥署樣品名稱、每 100 g 的原始數值、換算後的每份數值、來源網址。這個表格是為了讓我逐筆抽查。
3. 列出略過的品項與原因。
4. 除了 `seeds/products.csv` 和自動產生的 `seeds/products.sql`，不要修改其他檔案。

---

## 匯入與測試（在 `app/backend/nutrtion/` 目錄的 PowerShell 執行）

```powershell
..\..\.venv\Scripts\python.exe -m nutritionCore.importProducts seeds/products.csv
$env:PYTHONPATH = "..\.."
..\..\.venv\Scripts\python.exe -m unittest discover -s tests -p testNutrition.py
```

更新雲端：

```powershell
npx wrangler d1 execute ai-fitness-nutrition --remote --file=seeds/products.sql
```
