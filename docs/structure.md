# 模組結構與入口

主應用的入口為 `app/backend/app.py`，啟動後由首頁進入人像、地圖、飲食及營養功能。前端集中於 `app/webUI/`，執行中的 Python 後端與領域套件集中於 `app/backend/`：

| 位置 | 內容 |
| --- | --- |
| `app/webUI/icon/` | 人像與對話前端、靜態資源及 Node 測試 |
| `app/backend/icon/` | CyborAssistant 的 Avatar、S2S 及 WebUI FastAPI 伺服器與 Python 測試 |
| `app/backend/openStreet/` | 戶外 API、地圖服務、路線／天氣、設施資料與獨立 API 入口 |
| `app/backend/foodCaleries/` | 食物辨識、飲食 API、服務、worker、migration 及 seed |
| `app/backend/nutrtion/` | 營養 API、MCP、migration、seed 與測試 |
| `app/backend/contracts/` | 後端工具與卡片契約 |
| `app/backend/migrations/` | 主站登入資料庫 migration |
| `app/webUI/openStreet/` | 地圖、天氣與路線介面 |
| `app/webUI/foodCaleries/` | 食物辨識與飲食紀錄介面 |
| `app/webUI/dataWindow/` | 資料視窗前端程式、樣式及測試 |
| `app/data/` | 本機持久化 SQLite 資料庫；搬移模組不搬動或重建此目錄。`app/data/ml/` 放資料集與特徵（不進 Git） |
| `scripts/ml/` | 分群、特徵擷取、分類訓練與評估、路線實驗、文件表格與驗收 |
| `scripts/docs/` | 由 `proposal.md` 產生圖、LaTeX 與 PDF |
| `docs/algorithm/` | 演算法報告、結果 JSON 與圖 |
| `app/backend/foodCaleries/ml/` | 分類類別與模型資訊；模型檔需自行重建，不進 Git |

主站組裝、登入、跨模組教練、地圖、食物、營養及 CyborAssistant 執行中後端都位於 `app/backend/`。`app/backend/openStreet/web/src/api/facilities-data.json` 是戶外服務資料，不是瀏覽器介面；實際地圖及食物前端分別位於 `app/webUI/openStreet/` 與 `app/webUI/foodCaleries/`。`app/backend/icon/webServer/` 提供 WebUI FastAPI 伺服器，靜態檔由 `app/webUI/icon/` 提供。`app/data/` 的 SQLite 檔維持原位；`app/icon/.runtime/` 保存本機模型／執行資產；`app/icon/aiTutor/` 是未接線的 CyborAgent 上游參考快照，不是執行中後端。

文件集中於 `docs/`，啟動和安裝腳本集中於 `scripts/`。各模組不另設 `script` 或 `docs` 目錄。

自有程式檔名使用 camelCase。Python 的 `__init__.py`、Node 的 `package.json` 等必要標準檔名，以及上游 S2S／aiTutor 快照中的檔名與協定欄位維持相容性。已套用的資料庫遷移名稱維持原樣，以免重複執行。

服務啟動和測試方式見[專案說明](readme.md)。`app/icon/backend` 暫以相容連結保留給既有 CyborAssistant 服務，待該服務改用新入口並驗證後才移除。
