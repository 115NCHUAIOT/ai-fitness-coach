# 天氣、定位與慢跑路線

第一階段提供臺中中興大學與興大康橋周邊的慢跑路線預覽。選擇出發時間和目標距離即可看到逐時預報、建議圈數、起終點、路線走法與使用限制。可在地圖選取出發點，或啟用前景即時定位查看裝置位置。

## 動態規劃

按「地圖選點」確認出發點，或取得一次裝置定位，輸入 0.5 至 21.1 公里後按「請教練規劃路線」。即時定位會在送出時停止，使用本次位置作為規劃起點。路線完成後顯示實際公里數、圈數、路網吸附距離與使用的教練模式。

前端呼叫 Agent 入口 POST /api/v1/coach/run-plans/preview，接受下列 JSON。

```json
{"lat":24.1211,"lon":120.6743,"distance_km":3}
```

流程為前端位置與距離 → Agent 模組 → 天氣 API → 模型選擇路型與圈數 → 路由 API → Agent 回傳 GeoJSON → 前端地圖。

| 模組 | 程式位置與職責 |
| --- | --- |
| 前端 | web/src/pages/outdoors.js，提交位置、公里數並繪製 Agent 回傳路線 |
| Agent | backend/app/coach/api.py 和 planner.py，呼叫戶外 API、呼叫模型並整理規劃結果 |
| 天氣 API | POST /api/v1/weather/current，body 為 lat、lon，回傳當下天氣與溫度 |
| 路由 API | POST /api/v1/routes/plan，body 為 lat、lon、distance_km、strategy。strategy 包含 layout（circuit / return）和 laps（1 / 2），回傳實際距離及 GeoJSON |
| 戶外服務 | backend/app/services/dynamic.py，執行天氣查詢與步行路網計算 |

獨立部署你的服務時，只掛入 backend.app.api.outdoors.router。Agent 可在另一個 FastAPI 應用掛入 backend.app.coach.api.router，並將 OUTDOORS_API_BASE_URL 設為你的服務網址。模型金鑰由 Agent 的執行環境管理。獨立展示入口 app.py 將兩個模組掛在同一個程序，Agent 透過 ASGI HTTP transport 呼叫戶外 API。實際拆成兩個服務後，相同 HTTP 契約會透過網路執行。原 POST /api/v1/run-plans/preview 保留為 Agent 的相容入口並標為 deprecated。

動態服務支援路由服務涵蓋區域，畫面下方仍可瀏覽興大參考路線。地圖傳回的事件為 pace:dynamic-plan，detail 含 geojson、distance_m、distance_km、laps、snap_m、route_id、weather、agent、target_km、layout 及 source。這次新增的 dynamic route_id 是該次預覽識別，後續採用需保存並驗證這份預覽。

### 模型設定

在 Agent 的伺服器環境設定以下變數。本機整合展示使用專案根目錄 .env，儲存後重新啟動。

```dotenv
ROUTE_AGENT_MODEL=gpt-6-luna
ROUTE_AGENT_BASE_URL=https://api.openai.com/v1
ROUTE_AGENT_API_KEY=<你的 API 金鑰>
OUTDOORS_API_BASE_URL=
```

目前採用 OpenAI 相容的 Chat Completions 工具呼叫介面。模型依天氣與距離選擇 circuit / return 與 1 / 2 圈，後端驗證工具參數，再綁定使用者出發點計算實際路網。GPT-6 系列呼叫設定 reasoning_effort=none，輸出上限 400 tokens，每次規劃呼叫模型一次。Agent 透過戶外 API 執行已驗證的工具呼叫。模型只讀取氣象與目標距離，工具 API 使用已確認的出發座標。

ROUTE_AGENT_MODEL 留空時，畫面會顯示「規則式教練」並依天氣套用固定策略。設定模型後畫面顯示「模型教練」。真實模型驗證需 API 金鑰，目前模型回傳參數以測試替身驗證。

戶外服務使用 VALHALLA_BASE_URL 設定路由服務網址，預設為 https://valhalla1.openstreetmap.de。Valhalla 採公共測試服務，帶 X-Client-Id，最多嘗試三次並間隔一秒。正式公開服務可改用自架 Valhalla。路線會吸附至附近步行道路，起點距離須在 100 公尺內，路徑終點距起點 15 公尺內，總里程誤差最多 25%，實際值如實呈現。沒有合適路徑時回傳錯誤。環線可能包含重疊路段，通行狀態以現場標示為準。

Open-Meteo 接收取至小數點後兩位的出發座標，Valhalla 接收精確座標。模型只接收目標公里數與天氣。一次規劃的天氣與路徑都由後端查詢。這些依賴逾時或回傳無效資料時，頁面顯示錯誤並保留上次預覽。

## 本機展示

使用 Python 3.11 或 3.12。在 Windows 專案根目錄執行 `.\start-local.cmd`。啟動檔會建立 `.venv`、安裝依賴並在 127.0.0.1 的 8001 埠啟動，方便與 8000 埠的營養後端同時執行。按 Ctrl+C 停止。

其他平台可執行下列指令。

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8001 --no-access-log
```

1. 開啟 [慢跑地圖](http://127.0.0.1:8001/)，預設為手動選區「中興大學與興大園道」。換成「興大康橋水岸公園」可查看河濱路線。
2. 按「定位一次」或「開始即時定位」並授權後，地圖會標出裝置位置與精度範圍。「停止定位」會解除位置監聽。也可以按「地圖選點」，點選地圖或拖曳橘點後按「設為出發點」。瀏覽器須在 localhost、127.0.0.1 或 HTTPS 上使用。拒絕、超時、範圍外或精度不足時，保留原選區並提示改用手動選區。
3. 選出發時間與目標 3 km。中興湖會顯示 384 m × 8 圈，總計 3.072 km。切換路線後，可複製走法和里程。地圖右上方按鈕可回到完整路線。
4. 在 [Swagger](http://127.0.0.1:8001/docs) 查看模型與試用 API。只有公開區域、預報與路線的唯讀展示，沒有登入、寫入資料或代呼叫營養服務。

### 環境設定

預設不需 `.env`。需要切換供應者時，複製專案根目錄的 `.env.example` 為 `.env`，在本機設定後重新啟動。已有的環境變數優先。

| 名稱 | 用途 |
| --- | --- |
| `CWA_API_KEY` | [氣象署會員授權碼](https://opendata.cwa.gov.tw/devManual/description)。只由後端透過 Authorization header 發送到 [F-D0047-073](https://opendata.cwa.gov.tw/dataset/forecast/F-D0047-073)。有設定時優先查臺中市南區預報，康橋採北端起點作代表。 |
| `MAP_TILE_URL` | 可選的 [Geoapify 公開圖磚網址](https://apidocs.geoapify.com/docs/maps/map-tiles/)，例如 `https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=<公開圖磚金鑰>`。網址會傳至前端，限用已限定網域與圖磚用途的公開 key。勿放後端密鑰。 |

未設定氣象署授權碼時，使用 [Open-Meteo 逐時預報](https://open-meteo.com/en/docs)，僅傳區域公開參考點。氣象署失敗或該時段完全無資料時，會依序嘗試同來源有效快取、Open-Meteo。個別欄位缺值保留 null，不將兩個來源混成一筆。課堂展示採 [Open-Meteo 非商業使用方案](https://open-meteo.com/en/terms)。

底圖預設使用 [OpenStreetMap 標準圖磚](https://operations.osmfoundation.org/policies/tiles/)，只載入互動地圖需要的範圍。請保留來源標示、Referer 及瀏覽器快取。公開大量使用前請換成適用的圖磚方案。Leaflet 或底圖無法使用時仍顯示路線輪廓與走法。網路恢復後重新載入頁面。

## 與主站整合

使用完整的本機流程時，main.py 會掛入戶外 router 和 Agent router。分工整合時，主站教練負責掛入 Agent router，你的服務負責掛入戶外 router；透過 OUTDOORS_API_BASE_URL 連接。前端的動態規劃呼叫 Agent API。


`app.py` 是獨立展示入口。已有 FastAPI 主站時，只需掛入 router，沿用主站登入驗證。保留 `seeds/` 和 `web/` 路徑。主站需自行載入環境設定並提供前端靜態資源，別把獨立展示的根目錄掛載蓋到主站其他頁面。

```python
from fastapi import Depends
from backend.app.api.outdoors import router

# app 和 require_session 由主站提供
app.include_router(router, dependencies=[Depends(require_session)])
```

所有 API 都使用 GET。成功回傳 `{"data": ..., "request_id": "..."}`，失敗回傳 `{"error":{"code":"...", "message":"...", "retryable":false}, "request_id":"..."}`。欄位型別以 [OpenAPI](http://127.0.0.1:8001/openapi.json) 為準。清單可傳 `cursor` 和 `limit`，預設每頁 20 筆，上限 100 筆。下一頁使用 `next_cursor`，null 表示已到底。

| 呼叫範例 | 回傳重點 |
| --- | --- |
| [GET /api/v1/areas](http://127.0.0.1:8001/api/v1/areas) | `items` 包含 area_id、名稱、區域參考點及 bounds，順序為西、南、東、北，西南含、東北不含。另有 tile_url。 |
| [GET /api/v1/weather?area_id=nchu](http://127.0.0.1:8001/api/v1/weather?area_id=nchu) | 可另帶 `at`。回傳 condition、temperature_c、apparent_c、rain_pct、rain_period_hours、humidity_pct、wind_mps 與資料時效。 |
| [GET /api/v1/routes?area_id=nchu&distance_km=3](http://127.0.0.1:8001/api/v1/routes?area_id=nchu&distance_km=3) | items 內含路線詳細資料、建議重複次數 laps 和規劃總里程 distance_km。 |
| [GET /api/v1/routes/nchu-lake](http://127.0.0.1:8001/api/v1/routes/nchu-lake) | 單次路徑 geojson（LineString，經度在前）、distance_m、起點、走法、限制、核對日期、來源及 OSM way ID。 |

天氣與路線清單的地點參數二選一。

- 手動區域 `area_id=nchu` 或 `area_id=kangqiao`。隨附網頁在裝置上比對範圍，只有區域代碼送進 API。
- 已取得授權的呼叫端也可以傳完整 `lat`、`lon`、`accuracy_m`、`captured_at`。採樣不得早於 5 分鐘前或晚於伺服器時間 30 秒以上，精度需大於 0 且不超過 150 公尺。直接帶座標的呼叫端與反向代理須關閉或遮蔽 query 日誌。

時間傳含時區的 ISO 8601 字串，例如 `2026-12-16T07:30:00+08:00`。請使用 URLSearchParams 或 HTTP client 的 params 編碼加號。省略 `at` 代表現在，可查本小時至未來 48 小時。回應時間採臺灣時間。

- 有效區間為 `[valid_at, valid_until)`。氣象署降雨採所在 3 小時區段，Open-Meteo 的降雨及天氣代碼使用該小時結束時的資料。零降雨與缺值不同，`missing_fields` 列出缺少的欄位。
- 同程序按區域及來源快取整份預報 10 分鐘，查詢失敗後等 30 秒才重試該來源。更新失敗時最多沿用取得未滿 1 小時且涵蓋指定時段的資料。請一併顯示 `source`、`retrieved_at`、`cached`、`stale`、`fallback`。
- `distance_km` 查詢值大於 0 且不超過 100。省略時為一圈或一趟完整往返。指定後取各路線最接近目標的整數圈／趟，依總距離差排序，總里程上限 100 km。起點與使用者之間的移動距離不計入。

| 錯誤 | 呼叫端處理 |
| --- | --- |
| 422 INVALID_QUERY / FORECAST_RANGE | 修正格式或出發時間再送 |
| 422 LOCATION_UNRELIABLE / UNSUPPORTED_AREA | 重新定位或從 error.supported_areas 手動選區 |
| 404 ROUTE_NOT_FOUND | 重新查詢有效候選，不接受自訂路線 |
| 503 WEATHER_UNAVAILABLE | 保留路線，提示暫無預報並稍後重試 |

### 教練如何取得環境與路線資料

同頁的教練介面可在載入戶外模組前訂閱 `pace:outdoor-context`。每次選點、選區、調整距離、收到預報或路線時，事件會提供當次完整快照。教練在使用者要求規劃時讀取最新快照。

```js
let outdoors;
document.addEventListener("pace:outdoor-context", event => { outdoors = event.detail; });
```

| 欄位 | 意義 |
| --- | --- |
| location | 經裝置比對的 area_id、來源 manual_area / map_pin / once / live 及採樣或選點時間。區域無法確認時 area_id 為 null。 |
| requested_distance_km、departure_at | 使用者的目標公里數與出發時間。null 分別代表單次路線與現在。 |
| weather、weather_status | 出發時段的區域預報、來源、有效時間及缺值。狀態為 loading、ready、unavailable 或 unsupported。 |
| candidates | 已核對的候選 route_id、名稱、起點、限制、來源、單次公尺數、圈數及總公里數。straight_line_to_start_m 是出發點至路線起點的直線距離，手動選區時為 null。清單載入中為 null。 |
| preview_area_id | 目前畫面展示的區域。位置超出範圍時，事件回傳空候選與空預報。 |

戶外模組提供候選與資料時效。教練可依天氣、距離偏好、到起點的距離與路線限制說明選擇，最後以 route_id 向主後端核對。精確座標只用於本機地圖和距離計算。處理來自瀏覽器的快照時，主後端可依 area_id 及出發時間重新查詢下列 services。實際模型呼叫由主站教練層負責。

### 教練工具與營養預覽

程序內直接呼叫同步 service。非同步 Agent 可用 `asyncio.to_thread` 執行會等待外部網路的 `get_weather`。輸入及輸出模型可用 `model_json_schema()` 取得結構。

```python
from backend.app.services.routes import RouteQuery, find_running_routes, get_route
from backend.app.services.weather import WeatherQuery, get_weather

forecast = get_weather(WeatherQuery(area_id="nchu"))
options = find_running_routes(RouteQuery(area_id="nchu", distance_km=3))
chosen = options.items[0]  # 示範第一筆，實際要對應使用者選擇
route = get_route(chosen.route_id)
preview = {"occasion": "before_run", "distance_km": route.distance_m * chosen.laps / 1000}
```

頁面首次顯示候選和切換路線時會送出 `document` 的 `pace:route-selected` 事件，`event.detail` 範例如下。

```json
{"route_id":"nchu-lake","area_id":"nchu","laps":8,"nutrition":{"occasion":"before_run","distance_km":3.072}}
```

此事件只代表預覽。教練層應以後端候選重新核對 route_id、area_id 及 laps，將 `nutrition` 的兩個欄位送到[營養模組](https://github.com/115NCHUAIOT/ai-fitness-nutrition/blob/main/INTEGRATION.md)的 `POST /api/meal-plans/preview`。跑完依實際情境改傳 `after_run`，有確認里程時優先用實際值。營養 token 留在伺服器，保存菜單仍需使用者確認。本頁不呼叫保存端點。

## 路線核對與授權

[地區設定](../seeds/areas.json)與[路線種子](../seeds/routes.geojson)為唯讀，可隨服務部署，不需額外資料庫。2026-12-15 依公開場地介紹及 OpenStreetMap 步道節點核對，沿相鄰座標以 Haversine 公式加總後四捨五入至公尺。以下名稱為展示用。尚未實地踏查，不保證即時通行；校園活動、路口號誌、河道封閉與現場告示優先。

| 路線 | 單次長度 | 對照來源與節點 |
| --- | ---: | --- |
| 中興湖環湖步道 | 384 m | [校方步道介紹](https://chinese.nchu.edu.tw/front/bdp/tr1/pages.php?ID=5a4326493836406d4c77532548645968dc091fb4ce6f164e974ee2507406cd11ba9d6c22846e56395630ed)，[77606445](https://www.openstreetmap.org/way/77606445) |
| 興大園道折返 | 2,371 m | [臺中市園道介紹](https://www.taichung.gov.tw/8868/8872/9962/2889535)，由東往西接 [1417067660](https://www.openstreetmap.org/way/1417067660)、[1417067661](https://www.openstreetmap.org/way/1417067661)、[211850155](https://www.openstreetmap.org/way/211850155)，原路折返 |
| 康橋西岸環線 | 781 m | [興大康橋](https://travel.taichung.gov.tw/zh-tw/Attractions/Intro/1141/)，[464622045](https://www.openstreetmap.org/way/464622045)、[383425451 西段](https://www.openstreetmap.org/way/383425451)、[547205906](https://www.openstreetmap.org/way/547205906) 經橋頭回起點 |
| 康橋河畔折返 | 1,056 m | [興大康橋](https://travel.taichung.gov.tw/zh-tw/Attractions/Intro/1141/)，[399256080](https://www.openstreetmap.org/way/399256080) 原路折返 |

- 路線幾何含 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) 資料。衍生路線資料庫 `seeds/routes.geojson` 依 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。
- 互動地圖使用 [Leaflet 1.9.4](https://github.com/Leaflet/Leaflet/blob/v1.9.4/LICENSE) 及 jsDelivr，附完整性雜湊。圖示取自 Lucide 0.468.0，選取部分圖示轉為 SVG sprite，[授權聲明](../web/lucide-license.txt)。

## 驗證

```sh
python -m unittest discover -v
```

上述測試離線執行，使用固定的氣象署與 Open-Meteo 範例回應。瀏覽器測試另需安裝 Chrome 與 Playwright，會啟動暫時的本機服務、連線公開圖磚及天氣服務，以模擬座標測試位置，不會使用裝置真實位置。

```sh
python -m pip install playwright
python -m tests.browser_smoke
```

驗證正式氣象署授權時請在本機配置 `CWA_API_KEY`，重新啟動服務並查詢 `/api/v1/weather?area_id=nchu`，確認回傳 `source="CWA"`、`fallback=false` 及正確時段。沒有授權碼時，免金鑰流程的測試成功不代表氣象署已連線。
