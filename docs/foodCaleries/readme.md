# 食物拍照辨識與熱量模組（允柔）

本模組為 AI Fitness Coach 第一階段「拍照、食物熱量、教練工具契約」之獨立可運作版本，對應分支 `feat/food-calories`（[design.md](../design.md) 第 7.3、8.1、9.1–9.3、12.3 節）。

## 本機快速啟動

### Windows 一鍵啟動

```cmd
.\scripts\windows\startFoodLocal.cmd
```

啟動後：
- 飲食前端頁：<http://127.0.0.1:8002/food.html>
- Swagger API 文件：<http://127.0.0.1:8002/docs>
- 健康檢查：<http://127.0.0.1:8002/health/ready>

### 展示帳號（隔離測試用）

- `yunrou` / `demo-password-yunrou`（Bearer: `demo-token-yunrou`）
- `runner2` / `demo-password-runner2`（Bearer: `demo-token-runner2`）

## 環境設定說明（`config/.env.food.example` → `config/.env.food`）

1. **無 API Key 開發模式（預設）**：`FOOD_VISION_PROVIDER=mock`，不需 `GEMINI_API_KEY` 即可在本機執行照片上傳、EXIF 移除、非同步 job、份量修正重算、保存與刪圖。
2. **切換真實 Gemini Vision**：將 `FOOD_VISION_PROVIDER=gemini` 並填入 `GEMINI_API_KEY`。
3. **本機分類**：`FOOD_VISION_PROVIDER=local`，使用 MobileNetV3 特徵＋SVM 辨識 15 類，照片不送出。需先安裝 `config/requirements-ml.txt` 並依[演算法報告第 8 節](../algorithm/report.md#8-重現步驟)建立模型檔。低信心時若已設定 `GEMINI_API_KEY` 會改交給 Gemini（照片會送到 Google），否則回傳最可能的一項與前三名。份量為每類預設值；拉麵、味噌湯、咖哩雞、漢堡、薯條的營養值取自 USDA FoodData Central（美國配方，僅供參考）。
4. **對接順陞營養模組**。填入 `NUTRITION_API_BASE_URL`（如 `http://127.0.0.1:8000`）與 `NUTRITION_API_TOKEN`。設定 `NUTRITION_SYNC_USER_ID` 為權杖持有人對應的飲食帳號 ID，預設為 `user-yunrou`。該帳號保存或刪除餐點時會呼叫 `PUT / DELETE /api/meals/{meal_id}`。其他帳號維持本機保存，並顯示 `nutrition_sync_status=not_configured`。

## 測試

```powershell
app\.venv\Scripts\python.exe -I -m unittest discover -s tests -t . -p "testFood*.py" -v
```
