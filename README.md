# AI Fitness Coach

以對話為入口的慢跑教練網站（AIoT 課程專題）。整合天氣與路線、食物照片辨識、熱量紀錄、超商菜單推薦與數位人對話，並以三個可量測的演算法支援飲食與路線決策。

## 功能與狀態

- **已完成**：程式存在，且有本機自動化測試或實驗結果。
- **本機未測試**：程式存在，但需要本次沒有的模型、金鑰或環境，未驗證。
- **設計中**：只有設計文件，系統目前沒有。

| 功能 | 狀態 | 說明 |
| --- | --- | --- |
| 天氣、定位、步行路線、附近公廁與商店 | 已完成 | 使用公共服務，是否可用視對方狀態而定 |
| 路線加權評分與偏好（均衡／新手／長跑補給） | 已完成 | 最多 5 條候選，附分數與理由 |
| 食物照片本機分類（15 類） | 已完成 | 需先[重建模型檔](docs/algorithm/report.md#8-重現步驟)；預設仍是示範模式 |
| Gemini 照片辨識 | 本機未測試 | 需要自己的 API key，照片會送到 Google |
| 飲食紀錄、熱量修正與保存 | 已完成 | SQLite |
| 超商菜單推薦、營養 MCP、同群替換建議 | 已完成 | SQLite |
| 資料視窗（DeepSeek 工具選擇） | 本機未測試 | 程式有 Node 測試；未用真實 key 驗收 |
| 數位人、語音辨識／合成、口型 | 本機未測試 | 模型與權重不由安裝器下載 |
| 跑步紀錄的開始／暫停／結束與歷史統計 | 設計中 | |
| 跑步預測：消耗熱量、完成時間、路線難度、補水量、最佳出發時段、熱量收支 | 已完成 | 固定公式的估計值，未用真人資料驗證，不是醫療建議；[公式、規則與限制](docs/design.md#84-跑步預測)；尚未重新部署 |

## 系統架構

```mermaid
flowchart LR
  U[使用者瀏覽器] --> W["① 網頁介面<br/>人像、資料視窗、地圖、飲食"]
  W --> A["② 主應用 FastAPI :8001<br/>教練與存取控制"]
  A --> R["③ 戶外模組<br/>天氣、路線、設施、路線評分"]
  A --> F["④ 食物模組<br/>照片分析、熱量紀錄"]
  A --> N["⑤ 營養模組<br/>菜單推薦、MCP"]
  A -.-> V["⑥ 語音與人像服務<br/>本機未測試"]
  F --> M["⑦ 影像分類模型<br/>MobileNetV3＋SVM"]
  N --> K["⑧ 營養分群<br/>K-means"]
  F --> D[(SQLite)]
  N --> D
  R --> E[Open-Meteo、CWA、Valhalla、Overpass]
```

各編號的說明見 [design.md 的系統架構](docs/design.md#3-architecture系統架構)。

## 三個演算法與主要結果

| 演算法 | 解決的問題 | 主要結果（本專案實測） |
| --- | --- | --- |
| MobileNetV3 特徵＋SVM／KNN | 照片裡是什麼食物 | 15 類測試集 3750 張：SVM Macro-F1 0.8867、KNN 0.8574（隨機猜 0.0667） |
| K-means 營養分群 | 哪些食物熱量來源相近（用於同群替換） | 1962 種食物依熱量占比分 3 群，輪廓係數 0.6139 |
| 路線加權評分（AHP、敏感度分析） | 哪條路線較適合 | AHP 草案 CR=0.0119；單一權重 ±50% 時第一名不變比率最低 0.6071；7 個地標的線上設施是事後用手機網路補查的；8 個地標的規劃時間中位數約 9.2 秒（量測時沒有線上設施資料） |

路線評分是多準則決策，不是機器學習。「不認得的食物」只有 0.4840 被正確擋下，因此辨識結果一律要讓使用者確認。

![SVM 與 KNN 比較](docs/algorithm/figures/svmKnnComparison.png)

完整方法、表格與限制見[演算法報告](docs/algorithm/report.md)。

## 安裝

需求：Python 3.11 以上；安裝網頁介面另需 Node.js 20 以上。

```powershell
git clone https://github.com/115NCHUAIOT/ai-fitness-coach.git
cd ai-fitness-coach
py -3.11 install.py
```

安裝器建立 `app/.venv` 並安裝 Python 依賴。在 Windows 上，最後一步可能因找不到 `npm` 而中斷，此時手動補做：

```powershell
cd app\webUI\icon
npm ci --ignore-scripts
cd ..\..\..
```

私有設定從 `config/config.yaml.example`、`config/.env.example`、`config/.env.food.example` 複製；實際設定檔不進 Git。

本機食物分類另需 `config/requirements-ml.txt` 與模型檔，可下載現成模型或依[演算法報告第 8 節](docs/algorithm/report.md#8-重現步驟)重新訓練，再於 `config/.env.food` 設定 `FOOD_VISION_PROVIDER=local`。

訓練好的模型可以直接下載：[foodClassifier.joblib](https://github.com/115NCHUAIOT/ai-fitness-coach/releases/download/model-v1/foodClassifier.joblib)（約 26.7 MB，[release 說明](https://github.com/115NCHUAIOT/ai-fitness-coach/releases/tag/model-v1)）。

- 放置路徑：`app/backend/foodCaleries/ml/foodClassifier.joblib`
- SHA-256：`6eeacb1d183e0691c2507a21c103b79ad19d1fd795e236ffff5997f9048cd6d5`
- 套件版本需和 `config/requirements-ml.txt` 一致。joblib 檔載入時可以執行程式，只載入本專案提供的檔案。

## 執行

Windows 在專案根目錄執行，每個服務開一個終端機：

| 服務 | 指令 | 網址 |
| --- | --- | --- |
| 主應用 | `.\scripts\windows\startLocal.cmd` | <http://127.0.0.1:8001/>，地圖 `/map.html` |
| 食物（獨立版） | `.\scripts\windows\startFoodLocal.cmd` | <http://127.0.0.1:8002/food.html> |
| 營養（獨立版） | `.\scripts\windows\startNutritionLocal.cmd` | <http://127.0.0.1:8000/docs> |

Linux／WSL 啟動主應用：

```bash
cd app
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8001 --no-access-log
```

## 測試

```powershell
app\.venv\Scripts\python.exe -I -m unittest discover -s tests -t . -p "test*.py"
cd app\backend\nutrtion
$env:PYTHONPATH="..\.."; ..\..\.venv\Scripts\python.exe -m unittest discover -s tests -p testNutrition.py
cd ..\..\webUI\icon
npm test
```

2026-12-24 在 Windows 11 的結果：

| 測試組 | 結果 | 未通過原因 |
| --- | --- | --- |
| 核心 | 134 項中 133 項通過 | `test_shell_exports_quote_values` 依賴 bash 行為，修改前在 Windows 就失敗 |
| 營養 | 7 項全部通過 | |
| 網頁 | 199 項中 196 項通過 | 3 項需要語音後端的 Python 環境，本機未測試 |

## 重現實驗

依[演算法報告第 8 節](docs/algorithm/report.md#8-重現步驟)執行 `scripts/ml/` 的程式；最後以 `scripts/ml/verifyAll.py` 檢查文件中的數字與結果檔一致。需要約 11 GB 磁碟空間與 NVIDIA GPU（本次使用 GTX 1650）。

## Demo

- 網站：<https://cyb.hackmad.net>（由部署主機更新；推送到 GitHub 不會自動更新網站）
- 影片：待補

## 文件

- [系統設計](docs/design.md)
- [專題提案](docs/proposal.md)（[PDF](docs/proposal.pdf)、[LaTeX](docs/proposal.tex)）
- [演算法報告](docs/algorithm/report.md)
- [模組文件索引](docs/readme.md)

## 資料來源與授權

| 資料／元件 | 來源與授權 |
| --- | --- |
| 本專案程式 | [GPL v2](LICENSE)；引用來源見 [cyborProvenance.md](docs/cyborProvenance.md) |
| Food-101 | Bossard 等人整理；圖片版權屬原拍攝者，僅供學術用途，未放入本儲存庫 |
| 食品營養成分資料 | 衛生福利部食品藥物管理署，政府資料開放授權條款第 1 版 |
| MobileNetV3 預訓練權重 | torchvision（ImageNet 預訓練），首次執行時下載 |
| 地圖、路網、設施 | © OpenStreetMap contributors（ODbL）；路由使用 Valhalla 公共服務 |
| 天氣與海拔 | Open-Meteo、中央氣象署開放資料 |
