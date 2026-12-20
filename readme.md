# AI Fitness Coach

AIoT 課程專題：整合運動資料、戶外路線、食物熱量、營養服務與對話介面。開發與驗收以本機 SQLite 為主；Cloudflare D1 是後續遷移目標，整合版 D1 Gateway 尚未實作。

## 文件索引

- [系統設計](docs/design.md) — 架構、資料流與設計決策
- [整合計畫與目前狀態](docs/plan.md)
- [Agent API](docs/AGENT_INTEGRATION.md)
- [戶外、天氣與地圖](docs/OUTDOORS.md)
- [前端地圖模組](docs/FRONTEND_MODULES.md)
- [食物熱量模組](docs/FOOD_CALORIES.md)
- [Cybor 來源與授權紀錄](docs/CYBOR_PROVENANCE.md)
- [CyborAssistant WebUI 說明](app/integrations/cybor_assistant/proj/webUI/README.md)
- [CyborAssistant 語音後端說明](app/integrations/cybor_assistant/proj/backend/s2s/README.md)

## 功能與現況

| 部分 | 功能 | 狀態 |
| --- | --- | --- |
| 主應用 | Gmail 白名單登入、Assistant 首頁、教練 API、天氣／戶外工具、地圖 | 本機 FastAPI；登入設定缺漏時拒絕登入 |
| 運動資料介面 | PC 與手機版資料面板，連結地圖、食物與營養服務 | 已整合至主介面 |
| 食物熱量 | 食物照片及熱量服務 | 獨立服務與 SQLite 資料庫 |
| 營養 | 菜單／營養 API 與 MCP | 獨立服務與 SQLite 資料庫 |
| CyborAssistant | 數位人像與聊天 WebUI | UI 已掛載；S2S 語音及動態口型需另外設定、安裝與驗收 |
| CyborAgent | 對話助理來源快照 | 保留於整合目錄；家教 runtime 尚未接入健身教練流程 |

**語音與模型尚非開箱即用。** DeepSeek、Gmail、Edge TTS、STT 與 ICON LIVE GPU 的設定欄位已集中管理，但 API 金鑰、S2S 執行環境、模型權重及 GPU 服務不會由安裝器自動設定或下載。

## 本機服務入口

Windows 可在專案根目錄執行 `scripts/windows/` 中的啟動檔；每個服務使用不同終端視窗。啟動器只綁定 loopback：

| 服務 | 啟動檔 | 本機入口 | 資料 |
| --- | --- | --- | --- |
| 主應用 | `scripts/windows/start-local.cmd` | `http://127.0.0.1:8001/`；地圖 `/map.html`；API 文件 `/docs` | 主應用不使用業務 SQLite |
| 食物熱量 | `scripts/windows/start-food-local.cmd` | `http://127.0.0.1:8002/food.html`；API 文件 `/docs` | `app/data/food_calories.db` |
| 營養 | `scripts/windows/start-nutrition-local.cmd` | `http://127.0.0.1:8000/docs` | `app/data/nutrition.db` |
| 戶外工具（選用） | 手動啟動，見下方 | `http://127.0.0.1:8003/docs` | 不需資料庫 |

主應用的登入頁為 `/login`；未登入時受保護頁面會導向登入。`/healthz` 是健康檢查端點。食物、營養仍是獨立服務，不代表已合併成主應用內的資料庫。

Linux／WSL 啟動主應用：

```bash
cd app
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8001 --no-access-log
```

選用的獨立戶外工具服務：

```bash
cd app
.venv/bin/python -m uvicorn backend.app.outdoor_app:app --host 127.0.0.1 --port 8003 --no-access-log
```

## 安裝

需求：Python 3.11 以上。若要安裝 CyborAssistant WebUI，另需 Node.js 20 以上；專案 `.nvmrc` 指定 Node 26。`npm` 版本與 Node 版本分開計算，安裝器會檢查 Node 版本。

安裝 WebUI 前，先在目前 shell 啟用 Node.js 20 以上；專案 `.nvmrc` 指定 Node 26。使用標準 nvm 時，可在 WebUI 目錄執行 `nvm install && nvm use`；其他版本管理器請選用等效方式。

```bash
git clone https://github.com/115NCHUAIOT/ai-fitness-coach.git
cd ai-fitness-coach
git checkout dev
node --version  # 確認為 20 以上
python install.py --check
python install.py
```

`install.py` 會在 `app/.venv` 安裝核心、食物及營養 Python 依賴，並在 WebUI 目錄依 lockfile 執行 `npm ci --ignore-scripts`。若找不到 npm，WebUI 相依套件不會安裝。安裝器不會下載語音／LLM 模型，也不會重設本機資料庫。Windows 使用對應的 `.venv\Scripts\python.exe`；啟動檔會在虛擬環境不存在時呼叫安裝器。

## 私有設定與資料

安裝時若 `config/config.yaml` 不存在，安裝器會由 `config/config.yaml.example` 建立；不覆寫既有檔案。實際 `config/config.yaml` 已列入 `.gitignore`，不得提交含憑證的設定。Linux 建立檔案時會設為 `0600`。`config/.env.example` 與 `config/.env.food.example` 是其他模組的無機密範本，按需複製為本機 `.env` 檔。

私有 YAML 主要欄位：

- `auth.email_whitelist`、`auth.secret`、`gmail.user`、`gmail.app_password`：登入白名單與 Gmail SMTP。白名單填精確的 Gmail 地址；`auth.secret` 可在本機以 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 產生。缺少必要值會 fail closed。
- `model_api`：預設 DeepSeek（`deepseek-flash`）；API 金鑰需自行填入。
- `edge_tts`：預設停用。啟用會把文字送至 Microsoft 線上 TTS，並非本機語音合成。
- `stt`：預設 Faster Whisper、繁體中文 `zh`、CUDA／FP16；仍需安裝 S2S 依賴與模型權重。
- `icon_live_gpu`：Tunnel URL／金鑰欄位目前停用；尚未取得服務 API 契約，沒有接線或呼叫。

食物、營養與登入服務使用各自的本機 SQLite 檔；測試前請確認資料庫路徑，不要用驗收資料覆蓋既有資料。專案不使用 PostgreSQL；整合版 Cloudflare D1 Gateway 仍是未來工作。

## 測試

Linux／WSL 核心測試：

```bash
app/.venv/bin/python -I -m unittest discover -s tests -t . -p 'test_*.py'
cd app/nutrition
../.venv/bin/python -m unittest discover -s tests -p 'test_nutrition.py'
```

WebUI 測試位於 `app/integrations/cybor_assistant/proj/webUI/`，使用 `npm test`。Realtime/WebRTC 測試另需 S2S 測試後端 Python 環境；以 `S2S_PYTHON` 指定其直譯器，並依 WebUI／S2S 說明準備相依套件。瀏覽器 smoke tests 位於 `tests/assistant_browser_smoke.py` 與 `tests/browser_smoke.py`，需另外安裝 Playwright 與瀏覽器。

## 專案結構

```text
app/       FastAPI 應用、前端、食物／營養與 Cybor 整合來源
config/    依賴清單、無機密範本；實際私有設定不納入版控
docs/      架構、計畫、API 與模組說明
scripts/   本機啟動工具（目前提供 Windows 啟動檔）
tests/     主應用及瀏覽器整合測試
install.py 建立本機 Python 環境並安裝鎖定依賴
```

主倉庫：<https://github.com/115NCHUAIOT/ai-fitness-coach.git>。