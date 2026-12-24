# 天氣、定位與慢跑路線

戶外模組支援裝置自動定位、地圖選點、任意有效座標的天氣及步行路網規劃，並顯示候選路線、海拔、坡度及附近與沿途設施。中興大學與興大康橋保留為手動選區與固定路線展示資料。

正式 Agent 的獨立工具服務與 HTTP 契約見 [Agent 串接指南](../agentIntegration.md)。共用地圖、定位、詳細路線和 GPS 控制器見 [前端模組指南](frontendModules.md)。以下的教練模組為獨立本機展示範例。

## 動態規劃

按「地圖選點」確認出發點，或取得一次裝置定位，輸入 0.5 至 21.1 公里後按「規劃慢跑路線」。即時定位會在送出時停止，使用本次位置作為規劃起點。路線完成後顯示實際公里數、圈數、海拔、坡度、沿途設施、路網吸附距離與使用的教練模式。

獨立展示前端呼叫教練範例入口 POST /api/v1/coach/run-plans/preview，接受下列 JSON。

```json
{"lat":24.1211,"lon":120.6743,"distance_km":3}
```

選填欄位 `preference`：`balanced`（預設）、`easy`（新手，重視爬升與坡度）、`supply`（長跑補給，重視公廁與商店）。地圖頁有對應選單。

服務最多產生 5 條候選（最多嘗試 10 次，總時限 12 秒；已有 3 條且超過 8 秒就停）。海拔與設施各整批查一次、同時進行，合計最多等 10 秒，查不到的設施註明「設施資料不足」。Overpass 先查 overpass-api.de，失敗才查 overpass.private.coffee（連線 2 秒、讀取 5 秒）；連線失敗、逾時或 5xx 的服務暫停 5 分鐘，403、406、429 暫停 30 分鐘，兩個都暫停時直接用本機資料。路線依距離誤差、每公里爬升、最大坡度、公廁、便利商店加權評分，分數越低越好。缺海拔時以同批中位數代替，全部缺少則用中間值並註明。回應中每條路線的 `score` 含各準則分數，`recommendation` 是一兩句理由。候選增加也會增加對公共服務的查詢量。權重與敏感度分析見[演算法報告](../algorithm/report.md)。

流程為前端位置與距離 → Agent 模組 → 天氣 API → 模型選擇路型與圈數 → 路由 API → Agent 回傳 GeoJSON → 前端地圖。

| 模組 | 程式位置與職責 |
| --- | --- |
| 前端 | app/webUI/openStreet/src/pages/outdoors.js，提交位置、公里數並繪製 Agent 回傳路線 |
| Agent | app/backend/coach/api.py 和 planner.py，呼叫戶外 API、呼叫模型並整理規劃結果 |
| 天氣 API | POST /api/v1/weather/current，body 為 lat、lon，回傳當下天氣與溫度 |
| 路由 API | POST /api/v1/routes/plan，body 為 lat、lon、distance_km、strategy。strategy 包含 layout（circuit / return）和 laps（1 / 2），回傳實際距離及 GeoJSON |
| 戶外服務 | app/backend/openStreet/services/dynamic.py，執行天氣查詢與步行路網計算 |

獨立工具服務可使用 `backend.openStreet.outdoorApp:app`，或由主站掛入 `backend.openStreet.api.outdoors.router`。其他組員的 Agent 直接呼叫戶外工具 API，模型金鑰由 Agent 執行環境管理。獨立展示入口 `app/backend/app.py` 仍保留教練範例，可透過 ASGI HTTP transport 或 OUTDOORS_API_BASE_URL 呼叫相同戶外 API。原 POST /api/v1/run-plans/preview 保留為相容入口並標為 deprecated。

動態服務支援路由服務涵蓋區域。頁面載入地圖後，可直接選點並要求 Agent 規劃。地圖傳回的事件為 pace:dynamic-plan，detail 含 geojson、distance_m、distance_km、laps、snap_m、route_id、weather、agent、target_km、layout 及 source。這次新增的 dynamic route_id 是該次預覽識別，後續採用需保存並驗證這份預覽。

### 選用的本機教練範例模型設定

在 Agent 的伺服器環境設定以下變數。本機整合展示使用config/.env，儲存後重新啟動。

```dotenv
ROUTE_AGENT_MODEL=gpt-6-luna
ROUTE_AGENT_BASE_URL=https://api.openai.com/v1
ROUTE_AGENT_API_KEY=<你的 API 金鑰>
OUTDOORS_API_BASE_URL=
```

目前採用 OpenAI 相容的 Chat Completions 工具呼叫介面。模型依天氣與距離選擇 circuit / return 與 1 / 2 圈，後端驗證工具參數，再綁定使用者出發點計算實際路網。GPT-6 系列呼叫設定 reasoning_effort=none，輸出上限 400 tokens，每次規劃呼叫模型一次。Agent 透過戶外 API 執行已驗證的工具呼叫。模型只讀取氣象與目標距離，工具 API 使用已確認的出發座標。

ROUTE_AGENT_MODEL 留空時，畫面會顯示「規則式教練」並依天氣套用固定策略。設定模型後畫面顯示「模型教練」。真實模型驗證需 API 金鑰，目前模型回傳參數以測試替身驗證。

戶外服務使用 VALHALLA_BASE_URL 設定路由服務網址，預設為 https://valhalla1.openstreetmap.de。Valhalla 採公共測試服務，帶 X-Client-Id，最多嘗試三次並間隔一秒。正式公開服務可改用自架 Valhalla。路線會吸附至附近步行道路，起點距離須在 100 公尺內，路徑終點距起點 15 公尺內，總里程誤差最多 25%，實際值如實呈現。沒有合適路徑時回傳錯誤。環線可能包含重疊路段，通行狀態以現場標示為準。

Open-Meteo 接收取至小數點後兩位的出發座標，Valhalla 接收精確座標。Open-Meteo 天氣無法使用時，改由 [MET Norway Locationforecast](https://api.met.no/weatherapi/locationforecast/2.0/documentation) 提供逐時預報並標示來源。海拔資料無法取得時改查 [Open Topo Data Mapzen](https://www.opentopodata.org/datasets/mapzen/)。模型只接收目標公里數與天氣。一次規劃的天氣與路徑都由後端查詢。這些依賴逾時或回傳無效資料時，頁面顯示錯誤並保留上次預覽。

## 本機展示

使用 Python 3.11 或 3.12。在 Windows 專案根目錄執行 `.\scripts\windows\startLocal.cmd`。啟動檔需要時透過根目錄的 `install.py` 建立 `app/.venv`、安裝依賴並在 127.0.0.1 的 8001 埠啟動，方便與 8000 埠的營養後端同時執行。按 Ctrl+C 停止。

其他平台可執行下列指令。

```sh
python install.py
cd app
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8001 --no-access-log
```

1. 開啟 [慢跑地圖](http://127.0.0.1:8001/map.html)，頁面載入後會自動請求裝置定位。亦可手動選取「中興大學與興大園道」或「興大康橋水岸公園」後選點。
2. 按「定位一次」或「開始即時定位」並授權後，地圖會標出裝置位置與精度範圍。「停止定位」會解除位置監聽。也可以按「地圖選點」，點選地圖或拖曳橘點後按「設為出發點」。瀏覽器須在 localhost、127.0.0.1 或 HTTPS 上使用。拒絕、超時、範圍外或精度不足時，保留原選區並提示改用手動選區。
3. 在地圖選擇出發點，輸入目標公里數後按「規劃慢跑路線」。取得動態路線後可複製走法與實際里程，地圖右上方按鈕可回到完整路線。附近設施可依公廁及便利商店分類搜尋。
4. 在 [Swagger](http://127.0.0.1:8001/docs) 查看模型與試用 API。只有公開區域、預報與路線的唯讀展示，沒有登入、寫入資料或代呼叫營養服務。

### 環境設定

預設不需 `.env`。需要切換供應者時，複製 `config/.env.example` 為 `config/.env`，在本機設定後重新啟動。已有的環境變數優先。

| 名稱 | 用途 |
| --- | --- |
| `CWA_API_KEY` | [氣象署會員授權碼](https://opendata.cwa.gov.tw/devManual/description)。只由後端透過 Authorization header 發送到 [F-D0047-073](https://opendata.cwa.gov.tw/dataset/forecast/F-D0047-073)。有設定時優先查臺中市南區預報，康橋採北端起點作代表。 |
| `MAP_TILE_URL` | 可選的 [Geoapify 公開圖磚網址](https://apidocs.geoapify.com/docs/maps/map-tiles/)，例如 `https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=<公開圖磚金鑰>`。網址會傳至前端，限用已限定網域與圖磚用途的公開 key。勿放後端密鑰。 |
| `PACE_WINDOWS_LOCATION` | Windows 本機備援定位，設為 1 時只接受 loopback 本機展示的定位請求。 |
| `GEOAPIFY_API_KEY` | 後端 Geoapify Places API 金鑰，用於主要線上附近及沿途設施查詢。 |
| `NOMINATIM_SEARCH_URL` | 選用的 Nominatim 相容 HTTPS 搜尋端點；預設使用 OpenStreetMap 公共 Nominatim，用來解析使用者明確輸入的目的地。 |
| `MOENV_API_KEY` | 選用的環境部資料開放平臺金鑰，用於全國公廁圖資更新。 |
| `OUTDOORS_API_TOKEN` | 獨立戶外服務的團隊 Bearer Token，部署至 Render 必須設定。原有本機展示可直接使用。 |

未設定氣象署授權碼時，使用 [Open-Meteo 逐時預報](https://open-meteo.com/en/docs)，僅傳區域公開參考點。氣象署失敗或該時段完全無資料時，會依序嘗試同來源有效快取、Open-Meteo。個別欄位缺值保留 null，不將兩個來源混成一筆。課堂展示採 [Open-Meteo 非商業使用方案](https://open-meteo.com/en/terms)。

也可以在本機 `config/config.yaml` 的 `cwa.api_key` 填入氣象署授權碼。留空不會覆蓋已設定的 `CWA_API_KEY`；變更設定後需重新啟動 Web 服務。此設定供既有的區域預報使用，目前即時天氣查詢仍使用 Open-Meteo。

底圖預設使用 [OpenStreetMap 標準圖磚](https://operations.osmfoundation.org/policies/tiles/)，只載入互動地圖需要的範圍。請保留來源標示、Referer 及瀏覽器快取。公開大量使用前請換成適用的圖磚方案。Leaflet 或底圖無法使用時仍顯示路線輪廓與走法。網路恢復後重新載入頁面。

## 設施資料來源與設定

附近設施查詢 `POST /api/v1/facilities/nearby` 及路線規劃 `POST /api/v1/routes/plan` 共用設施服務，兩個 API 的請求及回傳格式保持相容。

| 模組 | 職責 |
| --- | --- |
| app/backend/openStreet/services/facilities.py | 正規化、合併、去重、精確距離過濾與來源備援 |
| app/backend/openStreet/integrations/facilityProviders.py | Geoapify、Overpass 設施查詢及 Nominatim 目的地地理編碼；15 分鐘快取，設施查詢失敗時可使用最多 24 小時既有結果 |
| app/backend/openStreet/integrations/publicToilets.py | 官方開放資料下載、更新與本機查詢 |

公廁優先採用官方建檔座標與名稱，再合併 Geoapify 資訊。Geoapify 提供公廁與便利商店，服務無法取得完整結果時使用 Overpass 備援。興大本機圖資也會補充校園周邊。重複設施在短距離內合併，附近搜尋仍為 1000 公尺、沿途搜尋仍為 150 公尺。回傳的 `source` 會標示各來源、快取或部分資料缺漏。

### 目的地名稱地理編碼（Nominatim）

只有使用者明確送出目的地路線時，後端才會把目的地文字與出發座標送往 OpenStreetMap Nominatim Search API；不支援自動完成。服務以位置附近的 bounded viewbox 查詢，結果限於約 21.1 公里內；會快取 15 分鐘、最多沿用 24 小時既有結果，並在後端全域限制每秒最多一個新查詢。請求帶有本服務的 User-Agent、Referer；地圖與路線結果標示 OpenStreetMap 來源。

預設使用 `https://nominatim.openstreetmap.org/search`，不需要 API key。若需依 Nominatim 使用政策切換服務，可在後端環境設定 `NOMINATIM_SEARCH_URL` 為其他 HTTPS 相容搜尋端點，無須改程式碼。使用前請閱讀 [Nominatim 使用政策](https://operations.osmfoundation.org/policies/nominatim/) 與 [Search API 文件](https://nominatim.org/release-docs/latest/api/Search/)；目的地名稱及出發位置會傳至所選服務，OSM 資料依 ODbL 授權並需保留來源標示。

### Geoapify API Key 申請

1. 進入 [Geoapify My Projects](https://myprojects.geoapify.com/)，使用免費帳號註冊並登入。
2. 按 Create project，輸入專案名稱，例如 PACE。
3. 進入 API keys 頁籤，複製自動產生的 API Key。免費方案不需信用卡。
4. 在本機 `config/.env` 增加一行：

```dotenv
GEOAPIFY_API_KEY=你的金鑰
```

5. 重新啟動服務，透過 Swagger 的 POST /api/v1/facilities/nearby 測試：

```json
{"lat":24.1211,"lon":120.6743}
```

6. 回應的 `data.source` 包含 Geoapify 時代表成功取得供應者資料。若顯示 Overpass、官方圖資或前次快取，請檢查 Geoapify 的金鑰及使用額度。

Geoapify Places 依搜尋結果收取點數，免費方案目前每日 3,000 點數，詳見 [Places API 文件](https://apidocs.geoapify.com/docs/places/) 與 [官方申請指南](https://www.geoapify.com/get-started-with-maps-api/)。此金鑰只由後端使用，請勿加入公開圖磚網址或提交本機 .env。

### 官方公廁資料更新

隨附 `app/backend/openStreet/seeds/public-toilets-taichung.json` 是 2026-12-15 的臺中市政府環境保護局[建檔公廁開放資料](https://data.gov.tw/dataset/84010) 整理版，採政府資料開放授權條款第 1 版，含 6,099 筆有效建檔記錄。多個廁間可能共用一個位置，查詢時會做地理去重。

可在 `app/` 目錄更新臺中市圖資：

```powershell
python -m backend.openStreet.integrations.publicToilets
```

若要使用環境部環境管理署 [全國公廁建檔資料 FAC_P_07](https://data.gov.tw/dataset/30794)，可同步全國資料至本機（每月更新，不必每次設施查詢都呼叫官方 API）：

```powershell
python -m backend.openStreet.integrations.publicToilets --national
```

公開下載連結有共享額度限制。若出現額度不足，可在 [環境部開放資料平台](https://data.moenv.gov.tw/) 免費註冊申請自己的 API Key，於 `config/.env` 設定 `MOENV_API_KEY` 後重試。同步成功後使用本機全國圖資；下載失敗會保留原有資料。全國快取檔案 `app/backend/openStreet/seeds/public-toilets-taiwan.json` 已列入 Git 忽略清單。全國資料尚未同步時，臺中以外範圍由 Geoapify 或 Overpass 提供設施。

也可以從環境部資料集頁面的歷史資料下載取得全國 CSV 或 JSON，再使用以下指令離線匯入：

```powershell
python -m backend.openStreet.integrations.publicToilets --national-file "C:\path\to\FAC_P_07.csv"
```

## 與主站整合

使用完整的本機展示時，main.py 會掛入戶外 router 和教練範例 router。分工整合時，可由 Agent 組員呼叫獨立戶外服務的 REST API，資料格式與使用方式見 [Agent 串接指南](../agentIntegration.md)。


`app/backend/app.py` 是主站入口。已有 FastAPI 主站時，只需掛入 router，沿用主站登入驗證。戶外服務程式與種子資料位於 `app/backend/openStreet/`，瀏覽器介面位於 `app/webUI/openStreet/`。主站需自行載入環境設定並提供前端靜態資源，別把獨立展示的根目錄掛載蓋到主站其他頁面。

```python
from fastapi import Depends
from backend.openStreet.api.outdoors import router

# app 和 require_session 由主站提供
app.include_router(router, dependencies=[Depends(require_session)])
```

天氣與地區查詢使用 GET，當下天氣、動態路由與 Agent 規劃使用 POST。成功回傳 `{"data": ..., "request_id": "..."}`，失敗回傳 `{"error":{"code":"...", "message":"...", "retryable":false}, "request_id":"..."}`。欄位型別以 [OpenAPI](http://127.0.0.1:8001/openapi.json) 為準。清單可傳 `cursor` 和 `limit`，預設每頁 20 筆，上限 100 筆。下一頁使用 `next_cursor`，null 表示已到底。

| 呼叫範例 | 回傳重點 |
| --- | --- |
| [GET /api/v1/areas](http://127.0.0.1:8001/api/v1/areas) | `items` 包含 area_id、名稱、區域參考點及 bounds，順序為西、南、東、北，西南含、東北不含。另有 tile_url。 |
| [GET /api/v1/weather?area_id=nchu](http://127.0.0.1:8001/api/v1/weather?area_id=nchu) | 可另帶 `at`。回傳 condition、temperature_c、apparent_c、rain_pct、rain_period_hours、humidity_pct、wind_mps 與資料時效。 |
| [GET /api/v1/routes/nchu-lake](http://127.0.0.1:8001/api/v1/routes/nchu-lake) | 單次路徑 geojson（LineString，經度在前）、distance_m、起點、走法、限制、核對日期、來源及 OSM way ID。 |

GET /weather 的地點參數二選一。

- 手動區域 `area_id=nchu` 或 `area_id=kangqiao`。隨附網頁在裝置上比對範圍，只有區域代碼送進 API。
- 已取得授權的呼叫端也可以傳完整 `lat`、`lon`、`accuracy_m`、`captured_at`。採樣不得早於 5 分鐘前或晚於伺服器時間 30 秒以上，精度需大於 0 且不超過 150 公尺。直接帶座標的呼叫端與反向代理須關閉或遮蔽 query 日誌。

時間傳含時區的 ISO 8601 字串，例如 `2026-12-16T07:30:00+08:00`。請使用 URLSearchParams 或 HTTP client 的 params 編碼加號。省略 `at` 代表現在，可查本小時至未來 48 小時。回應時間採臺灣時間。

- 有效區間為 `[valid_at, valid_until)`。氣象署降雨採所在 3 小時區段，Open-Meteo 的降雨及天氣代碼使用該小時結束時的資料。零降雨與缺值不同，`missing_fields` 列出缺少的欄位。
- 同程序按區域及來源快取整份預報 10 分鐘，查詢失敗後等 30 秒才重試該來源。更新失敗時最多沿用取得未滿 1 小時且涵蓋指定時段的資料。請一併顯示 `source`、`retrieved_at`、`cached`、`stale`、`fallback`。

| 錯誤 | 呼叫端處理 |
| --- | --- |
| 422 INVALID_QUERY / FORECAST_RANGE | 修正格式或出發時間再送 |
| 422 LOCATION_UNRELIABLE / UNSUPPORTED_AREA | 重新定位或從 error.supported_areas 手動選區 |
| 404 ROUTE_NOT_FOUND | 重新查詢有效候選，不接受自訂路線 |
| 503 WEATHER_UNAVAILABLE | 保留路線，提示暫無預報並稍後重試 |

### 教練如何取得環境與路線資料

同頁的教練介面可在載入戶外模組前訂閱 `pace:outdoor-context`。每次選點、選區、調整距離、收到預報時，事件會提供當次完整快照。教練在使用者要求規劃時讀取最新快照。

```js
let outdoors;
document.addEventListener("pace:outdoor-context", event => { outdoors = event.detail; });
```

| 欄位 | 意義 |
| --- | --- |
| location | 經裝置比對的 area_id、來源 manual_area / map_pin / once / live 及採樣或選點時間。區域無法確認時 area_id 為 null。 |
| origin | 已確認出發點的 lat、lon，尚未確認時為 null。 |
| requested_distance_km、departure_at | 使用者的目標公里數與出發時間。距離讀取目標公里數欄位，出發時間 null 代表現在。 |
| weather、weather_status | 出發時段位置或區域的預報、來源、有效時間及缺值。狀態為 loading、ready、unavailable 或 unsupported。 |
| preview_area_id | 目前畫面展示的區域。位置超出範圍時，事件中的區域預報為 null。 |

動態規劃由前端呼叫 Agent API。pace:outdoor-context 提供畫面位置與預報摘要，pace:dynamic-plan 事件提供本次規劃的實際路線與總里程。與營養模組整合時，採用本次規劃回傳的 distance_km 並依情境設定 occasion。

GET /api/v1/routes 固定清單端點已移除。GET /api/v1/routes/{route_id} 仍提供既有固定路線的單筆資料，動態規劃使用 POST /api/v1/routes/plan。

## 路線核對與授權

[地區設定](../../app/backend/openStreet/seeds/areas.json)與[路線種子](../../app/backend/openStreet/seeds/routes.geojson)為唯讀，可隨服務部署，不需額外資料庫。2026-12-15 依公開場地介紹及 OpenStreetMap 步道節點核對，沿相鄰座標以 Haversine 公式加總後四捨五入至公尺。以下名稱為展示用。尚未實地踏查，不保證即時通行；校園活動、路口號誌、河道封閉與現場告示優先。

| 路線 | 單次長度 | 對照來源與節點 |
| --- | ---: | --- |
| 中興湖環湖步道 | 384 m | [校方步道介紹](https://chinese.nchu.edu.tw/front/bdp/tr1/pages.php?ID=5a4326493836406d4c77532548645968dc091fb4ce6f164e974ee2507406cd11ba9d6c22846e56395630ed)，[77606445](https://www.openstreetmap.org/way/77606445) |
| 興大園道折返 | 2,371 m | [臺中市園道介紹](https://www.taichung.gov.tw/8868/8872/9962/2889535)，由東往西接 [1417067660](https://www.openstreetmap.org/way/1417067660)、[1417067661](https://www.openstreetmap.org/way/1417067661)、[211850155](https://www.openstreetmap.org/way/211850155)，原路折返 |
| 康橋西岸環線 | 781 m | [興大康橋](https://travel.taichung.gov.tw/zh-tw/Attractions/Intro/1141/)，[464622045](https://www.openstreetmap.org/way/464622045)、[383425451 西段](https://www.openstreetmap.org/way/383425451)、[547205906](https://www.openstreetmap.org/way/547205906) 經橋頭回起點 |
| 康橋河畔折返 | 1,056 m | [興大康橋](https://travel.taichung.gov.tw/zh-tw/Attractions/Intro/1141/)，[399256080](https://www.openstreetmap.org/way/399256080) 原路折返 |

- 路線幾何含 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) 資料。衍生路線資料庫 `app/backend/openStreet/seeds/routes.geojson` 依 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。
- 互動地圖使用本機隨附的 [Leaflet 1.9.4](../../app/webUI/openStreet/vendor/leaflet/LICENSE)。圖示取自 Lucide 0.468.0，選取部分圖示轉為 SVG sprite，[授權聲明](../../app/webUI/openStreet/lucide-license.txt)。

## 驗證

```sh
app/.venv/bin/python -I -m unittest discover -s tests -t . -p "test*.py" -v
```

路線評分測試在 `tests/testRouteScoring.py`。2026-12-24 核心測試共 104 項，103 項通過（另 1 項是 Windows 上原有的 bash 相關失敗）。上述測試離線執行，使用固定的氣象署、Open-Meteo 及路由範例回應。瀏覽器測試另需安裝 Chrome 與 Playwright，會啟動暫時的本機服務，使用測試圖磚及氣象路由回應驗證地圖操作與模組重用，並以模擬座標測試位置。

```sh
app/.venv/bin/python -m pip install playwright
app/.venv/bin/python -m tests.browser_smoke
```

若要改用實際的公開圖磚、路由及氣象服務，在 PowerShell 設定 `$env:LIVE_OUTDOORS="1"` 後執行相同瀏覽器測試。

驗證正式氣象署授權時請在本機配置 `CWA_API_KEY`，重新啟動服務並查詢 `/api/v1/weather?area_id=nchu`，確認回傳 `source="CWA"`、`fallback=false` 及正確時段。沒有授權碼時，免金鑰流程的測試成功不代表氣象署已連線。

### Conversation route targets

In an explicit running-route conversation, distance, run duration, or a destination
name is sufficient; bare follow-ups are accepted. Duration uses the existing
6 min/km default when no pace is known. Distance keeps the existing loop planner.
A destination preview posts `{lat, lon, destination}` to
`/api/v1/coach/run-plans/preview`, which calls `/api/v1/routes/destination`.
At least one of `distance_km` and `destination` is required. When both are
provided, destination determines geometry and distance remains `target_km` metadata. Browser location is the
origin; destination routes use one-way pedestrian routing and include facilities
matched against the returned geometry. Transcript and Realtime consumers share
one preview promise per utterance, including failures.

Destination names are sent server-side to the Geoapify Geocoding API using only
`GEOAPIFY_API_KEY`. Lookup uses origin proximity and a 21,100 m circle, requires
a result with confidence at least 0.8 and valid nearby coordinates. With multiple
results, the top name must match exactly after Unicode/case/whitespace normalization,
have confidence at least 0.9, and lead every other candidate by at least 0.1.
Another exact-name candidate, a tie, or a near tie requires clarification. The actual pedestrian route
must also be at most 21.1 km and snap within 100 m of both endpoints. Queries,
request URLs and credentials are not logged or returned in errors. Authentication
and the no-cookie policy are unchanged. No live provider calls are used in tests.

## 跑步預測 API

`POST /api/v1/run-predictions`，JSON 欄位：`lat`、`lon`、`distance_km`（0.1–30）必填；`ascent_m`（0–5000）、`weight_kg`（30–200）、`pace_min_per_km`（3–12）、`departure_at`（含時區，48 小時內）可省略。回傳 `calories`、`duration`、`difficulty`、`hydration`、`best_start`、`inputs`、`weather_source`、`assumed_weight`、`assumed_pace`。查不到天氣時 `hydration`、`best_start` 為 `null`，其餘照常計算。逐時天氣快取 10 分鐘，Open-Meteo 失敗改用 MET Norway。

| 預測 | 公式 |
| --- | --- |
| 平路攝氧量 VO2（ml/kg/min） | 0.2 × 速度（公尺／分）＋ 3.5（ACSM 跑步公式） |
| 消耗熱量（大卡） | 平路：VO2 × 分鐘 × 體重 × 5 ／ 1000；爬升：0.9 × 爬升公尺 × 體重 × 5 ／ 1000 |
| 完成時間 | 距離 × 配速，再加 0.9 × 爬升公尺 ／ VO2（分鐘），取到 5 秒 |
| 每日消耗（大卡） | (10 × 體重 ＋ 6.25 × 身高 − 5 × 年齡 ＋ 5〔男〕或 −161〔女〕) × 活動係數（Mifflin-St Jeor） |
| 熱量收支 | 每日消耗 ＋ 本次跑步 − 當天已確認攝取 |

以下數值是**小組自訂的規則，不是官方標準**。

| 規則 | 數值 |
| --- | --- |
| 距離難度 | 未滿 5 公里輕鬆；5 到未滿 10 公里中等；10 公里以上吃力 |
| 爬升難度 | 未滿 50 公尺輕鬆；50 到未滿 150 公尺中等；150 公尺以上吃力 |
| 氣溫難度 | 未滿 25°C 輕鬆；25 到未滿 30°C 中等；30°C 以上吃力；低於 5°C 算中等 |
| 整體難度 | 輕鬆、中等、吃力記 0、1、2 分相加：0–1 分輕鬆、2–3 分中等、4 分以上吃力；任一項吃力時至少中等 |
| 流汗率（60 公斤，公升／小時） | 未滿 20°C：0.5；20–25°C：0.6；25–30°C：0.7；30°C 以上：0.9；濕度 80% 以上加 0.1；依體重等比例 |
| 補水 | 跑前 200 毫升；45 分鐘以上途中補流汗量的 60%；跑後補（流汗量 − 途中量）× 1.25，至少 200 毫升 |
| 出發時段 | 比較 05–21 時尚未過去的整點，剩不到 3 個改看明天；罰分 = 3 × 超出 15–20°C 的度數 ＋ 0.2 × 降雨機率，取最低者 |
| 不建議出發 | 雷雨、氣溫 35°C 以上、體感 40°C 以上 |
| 提醒 | 氣溫 32°C 以上或體感 40°C 以上標高溫；降雨機率 50% 以上標可能下雨 |
| 活動係數（不含這次跑步） | 久坐 1.2；偶爾走動 1.375；經常走動 1.55 |

ACSM 跑步公式經由下列兩篇同儕審查論文引用（不是直接引自 ACSM 原書）：

- Koutlianos N, Dimitros E, Metaxas T, Cansiz M, Deligiannis AS, Kouidi E. Indirect estimation of VO2max in athletes by ACSM's equation: valid or not? Hippokratia, 2013, 17(2):136-140. <https://pmc.ncbi.nlm.nih.gov/articles/PMC3743617/>
- Jang WY, Kang DO, Park Y, Lee J, Kim W, Choi JY, Roh SY, Jang Y, Park SH, Kim WS, Na JO, Choi CU, Rha SW, Park CG, Seo HS, Kim EJ. Validation of FRIEND and ACSM Equations for Cardiorespiratory Fitness: Comparison to Direct Measurement in CAD Patients. J Clin Med, 2020, 9(6):1889. <https://doi.org/10.3390/jcm9061889>

限制：

- 只計上坡，不計下坡。
- ACSM 是跑步公式，配速很慢（接近走路）時會高估。
- Koutlianos 等人發現用這個公式推估運動員的最大攝氧量時，平均高估 14.6%。那是最大攝氧量的推估誤差，不是本系統熱量估算的誤差，兩者不要混為一談。
- 跑步熱量包含安靜時的消耗，加到每日消耗時會稍微重複計算。
- Mifflin-St Jeor 的原始研究對象是 19 到 78 歲的健康成人；本系統接受 18 到 100 歲，範圍外更不可靠。
- 沒有用真人資料驗證任何一項預測的準確度。
- 不是醫療建議；懷孕、慢性病或有疾病者應詢問專業人員。
