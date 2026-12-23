# 戶外工具 API — Agent 組員串接指南

戶外服務負責出發地天氣、步行路網、距離、地形與設施資料。Agent 負責理解跑者需求、呼叫工具、評估候選路線，並將建議與選中的路線交付前端。後端工具可以獨立啟動，無須設定語言模型 API Key。

## 1. 啟動服務

### 雲端服務（組員串接）

- Swagger：[pace-weather-route.onrender.com/docs](https://pace-weather-route.onrender.com/docs)
- OpenAPI：[pace-weather-route.onrender.com/openapi.json](https://pace-weather-route.onrender.com/openapi.json)
- Agent 工具基底網址：`https://pace-weather-route.onrender.com/api/v1`
- 私下取得團隊 Bearer Token，並依下方 Token 驗證方式呼叫。免費實例閒置後，第一次請求可能需要約一分鐘啟動。
- [雲端慢跑地圖測試頁](https://pace-weather-map.onrender.com/) 使用同一團隊 Token 登入，部署方式及模組見 [前端模組指南](openStreet/frontendModules.md)。

### 本機開發

在 `codex/weather-route` 分支的專案根目錄執行（Windows PowerShell）。

```powershell
python install.py
cd app
.\.venv\Scripts\python.exe -m uvicorn backend.openStreet.outdoorApp:app --host 127.0.0.1 --port 8003 --no-access-log
```

- Swagger 互動測試：http://127.0.0.1:8003/docs
- OpenAPI JSON：http://127.0.0.1:8003/openapi.json
- 提供給 Agent 的服務基底網址：http://127.0.0.1:8003/api/v1

若 Agent 是另一個程序，將服務基底網址設定為戶外服務的實際網址。在 Render 雲端部署時，服務啟動必須設定 `OUTDOORS_API_TOKEN`。本機獨立 API 設定此變數後也會啟用驗證。Swagger 文件與基本健康檢查可公開開啟，所有 `/api/v1/` 工具均受 Token 保護。

### Token 驗證

組員只需要服務的 HTTPS 基底網址及管理者私下提供的戶外測試 Token。

1. 開啟雲端服務的 `/docs`。
2. 按 Swagger 右上角 **Authorize**，貼上 Token 本身，按 Authorize。
3. 使用 Try it out 呼叫需要的工具。

Agent 後端呼叫時在 HTTP 請求中加入 `Authorization: Bearer <token>`。將 Token 存在 Agent 伺服器端環境變數 `OUTDOORS_API_TOKEN`。如果收到 HTTP 401 / UNAUTHORIZED，請檢查或向管理者取得更新的 Token。個別氣象、設施供應者金鑰由戶外服務管理。

### Render 部署（服務管理者）

| 設定 | 值 |
| --- | --- |
| GitHub repository | 115NCHUAIOT/ai-fitness-coach |
| Branch | codex/weather-route |
| Runtime | Python 3 |
| Build Command | `pip install -r config/requirements.txt` |
| Start Command | `cd app && uvicorn backend.openStreet.outdoorApp:app --host 0.0.0.0 --port $PORT --no-access-log` |
| Health Check Path | `/healthz` |
| Instance | Free（閒置時服務會休眠） |

在 Render 的 Environment 設定 CWA_API_KEY、GEOAPIFY_API_KEY 與 OUTDOORS_API_TOKEN 為秘密環境變數。Token 可使用 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 產生並保存。免費方案可能需要額外等待冷啟動。

已使用 FastAPI 的主站也可直接掛入 router：

```python
from fastapi import Depends
from backend.openStreet.api.outdoors import router

# app、require_session 由主站提供
app.include_router(router, dependencies=[Depends(require_session)])
```

## 2. 工具清單

| Agent 工具名稱（建議） | HTTP 介面 | 用途 |
| --- | --- | --- |
| get_current_weather | POST /api/v1/weather/current | 目前位置的即時溫度、降水量及天氣 |
| get_forecast | POST /api/v1/weather/forecast | 指定出發時間的預報（未來 48 小時） |
| plan_running_route | POST /api/v1/routes/plan | 步行路網候選、實際距離、坡度及沿途設施 |
| get_nearby_facilities | POST /api/v1/facilities/nearby | 地點周圍 1 公里內的公廁及便利商店 |
| list_areas | GET /api/v1/areas | 展示區域、邊界及圖磚網址 |
| get_area_weather | GET /api/v1/weather?area_id=nchu | 既有展示區域的詳細預報 |
| get_saved_route | GET /api/v1/routes/{route_id} | 既有固定路線的單筆資料 |

所有 POST 使用 `Content-Type: application/json`，啟用 Token 驗證的服務使用 `Authorization: Bearer <token>`。成功的外層格式為 `{"data": ..., "request_id": "..."}`。

### 2.1 天氣

當下天氣的請求為：

```json
{"lat": 24.1211, "lon": 120.6743}
```

指定時段的請求在同樣的座標加上 `departure_at`，使用附時區的 ISO 8601 日期時間。

```json
{"lat": 24.1211, "lon": 120.6743, "departure_at": "2026-12-17T07:00:00+08:00"}
```

以下為示意回傳，實際資料取決於送出當下的時間及位置。

```json
{
  "data": {
    "source": "Open-Meteo",
    "valid_at": "2026-12-16T14:00:00Z",
    "temperature_c": 23.4,
    "precipitation_mm": 0,
    "condition": "多雲"
  },
  "request_id": "example"
}
```

溫度單位 °C，該筆氣象資料的降水量單位 mm。主要來源 Open-Meteo 無法取得資料時，使用 [MET Norway Locationforecast](https://api.met.no/weatherapi/locationforecast/2.0/documentation) 的逐時預報作為備援，`precipitation_mm` 是該預報時段下一小時的預估降水量，source 標明 MET Norway。詳細區域預報另外提供體感、降雨機率、風速等欄位，詳見 [OUTDOORS.md](openStreet/outdoors.md)。

### 2.2 路線與地形

```json
{
  "lat": 24.1211,
  "lon": 120.6743,
  "distance_km": 3,
  "strategy": {"layout": "circuit", "laps": 1}
}
```

| 參數 | 規則 |
| --- | --- |
| lat / lon | 已確認的出發點，緯度 -85 至 85，經度 -180 至 180 |
| distance_km | 總目標距離，0.5 至 21.1 公里 |
| strategy.layout | circuit（環線）或 return（折返） |
| strategy.laps | 1 或 2 圈 |

回傳的 `data` 是服務排序後的首選路線，`alternatives` 包含零或一條其他候選路線。每條候選皆有下列完整欄位：

| 欄位 | 說明 |
| --- | --- |
| geojson | LineString，coordinates 格式為 [經度, 緯度]，單圈完整步行路網 |
| distance_m | 單圈路網距離（公尺） |
| distance_km | 所有圈數合計的實際總距離（公里） |
| snap_m | 出發座標到路網起點的距離（公尺） |
| laps | 跑步圈數 |
| terrain | min_m、max_m（最低及最高海拔）、ascent_m（所有圈數的累積爬升）、max_grade_pct（最大估計坡度百分比，可為 null）、sample_spacing_m、source |
| facilities | toilets、shops（數量）、corridor_m（150 公尺）、source、places |
| alternatives | 其他候選（根物件才包含此欄位） |

路徑來自 Valhalla pedestrian routing。後端驗證路網起點距出發點最多 100 公尺、終點距路線起點最多 15 公尺、實際距離與目標相差最多 25%。候選依距離偏差、海拔爬升、坡度與公廁/商店供給排序。送給前端時保留原始 GeoJSON 與設施資訊，Agent 可以對候選重新評估。

`terrain` 使用 Open-Meteo 海拔服務的 Copernicus DEM 估計值，無法取得時採 [Open Topo Data 的 Mapzen DEM](https://www.opentopodata.org/datasets/mapzen/)。同一候選路線的海拔均使用同一來源。坡度及累積爬升來自抽樣，不代表每一小段步道的實測結果。缺少地形或所有設施來源時，對應欄位是 null。若沿途沒有查到設施，則數量為 0。設施資料來自多個來源，`source` 可能標示部分結果、前次快取或某類設施暫時無法取得。Agent 應以這項資訊判斷資料完整程度，避免將暫時缺漏解釋為沿途沒有設施。位置與開放狀態仍需以現場為準。

### 2.3 附近設施

```json
{"lat": 24.1211, "lon": 120.6743}
```

回傳 `data.radius_m` 為 1000、`data.source` 為圖資來源，以及按照直線距離排序的 `data.places`。每一筆設施與路線內的 `facilities.places` 共用以下格式。

附近及沿途查詢均合併官方公廁資料、Geoapify、必要時的 Overpass 備援及興大本機圖資，並移除重複設施。官方圖資可在網路失敗時獨立提供公廁；如果其他類別暫時無資料，`source` 會註明。只有沒有任何可用來源時才回傳 503。現有 JSON 格式、路線距離、搜尋半徑及設施種類維持相容。

```json
{
  "point": [24.1212, 120.6744],
  "kind": "wc",
  "name": "公廁",
  "distance": 15,
  "hours": "",
  "fee": ""
}
```

`point` 使用 [緯度, 經度]，`kind` 為 wc（公廁）或 shop（便利商店），`distance` 單位公尺，附近搜尋為距搜尋中心、沿途搜尋為距路線。空字串表示圖資未提供該資訊。沿途最多回傳 50 筆標記，toilets 和 shops 為完整計數。

## 3. Python Agent 呼叫範例

以下可以放進任何 Agent 執行工具的程式中。位置由已授權的前端取得；Agent 可以根據需求選擇策略，並利用真實的工具回應組織建議。

```python
import os
import httpx

BASE = os.getenv("OUTDOORS_TOOL_BASE", "https://pace-weather-route.onrender.com/api/v1")
TOKEN = os.getenv("OUTDOORS_API_TOKEN", "")

async def outdoor_tool(client, path, payload):
    response = await client.post(f"{BASE}/{path}", json=payload)
    result = response.json()
    if not response.is_success:
        raise RuntimeError(result.get("error", {}).get("message", response.reason_phrase))
    return result["data"]

async def running_context(lat, lon, distance_km, departure_at=None):
    position = {"lat": lat, "lon": lon}
    headers = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
    async with httpx.AsyncClient(timeout=120, headers=headers) as client:
        weather = await outdoor_tool(
            client, "weather/forecast" if departure_at else "weather/current",
            {**position, **({"departure_at": departure_at} if departure_at else {})}
        )
        # 依 Agent 的分析替換下列策略
        route = await outdoor_tool(client, "routes/plan", {
            **position, "distance_km": distance_km,
            "strategy": {"layout": "circuit", "laps": 1},
        })
        return {"weather": weather, "route": route}
```

建議 Agent 工作流程如下。

1. 確認跑者的目標距離、出發時間及裝置定位。
2. 依出發時間查詢天氣，決定適合的路線型態及圈數。
3. 呼叫路線工具，比較實際距離、坡度、爬升、沿途設施與需求。
4. 將選定的候選路線完整交給前端，同時用自然語言說明訓練建議。若需營養建議，傳送實際總距離 `distance_km` 給營養模組。
5. 附近設施僅在跑者有需要時查詢。Agent 可使用摘要欄位，完整座標陣列保留給前端地圖以節省模型 token。

## 4. 錯誤及環境設定

錯誤回應範例：

```json
{
  "error": {"code": "NO_MATCHING_ROUTE", "message": "附近找不到距離相近且能返回起點的步行路線。請移動出發點或調整距離。", "retryable": false},
  "request_id": "example"
}
```

| HTTP | code | Agent 處理 |
| --- | --- | --- |
| 401 | UNAUTHORIZED | 檢查 Bearer Token 或向管理者取得更新後的 Token |
| 422 | INVALID_QUERY / FORECAST_RANGE | 修正輸入或出發時間 |
| 422 | NO_MATCHING_ROUTE | 調整公里數、路型或起點後重新規劃 |
| 503 | WEATHER_UNAVAILABLE | 提示天氣資料暫不可用 |
| 503 | ROUTER_UNAVAILABLE | 延後重試，保留既有路線 |
| 503 | FACILITIES_UNAVAILABLE | 提示設施資料暫缺 |

戶外服務預設可使用 Open-Meteo、Valhalla 公共測試路由、臺中市政府公廁資料、OpenStreetMap/Overpass 與本機校園圖資。選配 `GEOAPIFY_API_KEY` 啟用主要線上設施服務，`MOENV_API_KEY` 可更新全國公廁資料，`CWA_API_KEY` 用於詳細區域預報，`MAP_TILE_URL` 用於公開圖磚。金鑰申請與資料更新方式見 [戶外服務說明](openStreet/outdoors.md#設施資料來源與設定)。Valhalla 可藉由 `VALHALLA_BASE_URL` 更換部署。模型金鑰由 Agent 組員的服務管理。瀏覽器定位需使用 HTTPS 或 localhost 並取得使用者授權，座標應透過 POST 傳送。

前端如何直接顯示這些資料，請參考 [前端模組指南](openStreet/frontendModules.md)。
