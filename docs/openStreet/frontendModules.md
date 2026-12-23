# 戶外前端模組串接

所有地圖與定位功能可透過 ES modules 使用。前端頁面可自訂版面，地圖模組只要求獨立容器、Leaflet 與資料。每個地圖與定位實例均可自行建立和釋放。

## 雲端測試頁

測試網址：[PACE 雲端慢跑地圖](https://pace-weather-map.onrender.com/)。開啟後輸入團隊測試 Token、允許瀏覽器定位，即可使用慢跑地圖。手機可直接使用 Chrome 或 Safari 開啟此 HTTPS 網址。

Render 地圖示範服務使用 `backend.openStreet.frontendApp:app`，同網域代理已部署的戶外工具 API，以 HTTPS 提供地圖、定位、路線與附近設施。開啟測試頁後，輸入與 Swagger 相同的團隊 Bearer Token 即可登入；瀏覽器透過有效期 12 小時的 HttpOnly 工作階段 Cookie 使用既有 `/api/v1/` 路徑。後端代理把 Bearer Token 加入對戶外服務的請求。前端模組和 JS 檔案不需包含 API 金鑰。

| Render 設定 | 值 |
| --- | --- |
| Branch | codex/weather-route |
| Runtime | Python 3 |
| Build Command | `pip install -r config/requirements.txt` |
| Start Command | `cd app && uvicorn backend.openStreet.frontendApp:app --host 0.0.0.0 --port $PORT --no-access-log` |
| Health Check Path | `/healthz` |
| OUTDOORS_API_BASE_URL | `https://pace-weather-route.onrender.com` |
| OUTDOORS_API_TOKEN | 與戶外工具服務的團隊 Token 相同，透過 Render Environment 設定 |

兩個 Render 免費服務閒置後可能各自休眠。第一次開啟地圖，以及第一次從前端查詢後端時，可能需要等待啟動。瀏覽器需允許此 HTTPS 網址取得裝置定位。若頁面已過期，重新開啟測試頁並登入即可。

## 資源與入口

| 路徑 | 提供功能 |
| --- | --- |
| app/webUI/openStreet/src/modules/outdoors.js | 公開匯入入口 |
| app/webUI/openStreet/src/modules/runningMap.js | 地圖實例、路線、實際軌跡、定位、設施圖示及選點 |
| app/webUI/openStreet/src/api/location.js | 裝置單次 / 即時定位、選用本機 Windows 備援 |
| app/webUI/openStreet/src/api/outdoors.js | routes、weather、areas 等 API 呼叫 |
| app/webUI/openStreet/src/api/facilities.js | 附近設施查詢 |
| app/webUI/openStreet/src/modules/routePreview.js | Agent 回傳路線的可展開詳細地圖 |
| app/webUI/openStreet/src/modules/runRecorder.js | GPS 位置監聽、排隊傳送及跑步紀錄 UI 介面 |
| app/webUI/openStreet/src/modules/gpsDistance.js | 裝置端距離計算、定位品質與速度過濾、分段軌跡 |
| app/webUI/openStreet/src/modules/runningMap.css | 地圖及設施標記樣式 |
| app/webUI/openStreet/src/modules/routePreview.css | 詳細路線預覽樣式 |

主站應提供 `app/webUI/openStreet/src/`、`app/webUI/openStreet/vendor/` 目錄中的靜態資源，並將 `/api/v1/` 轉接至戶外 API 或直接掛入其 router。下列範例以專案內建的靜態路徑為例。

部署於 Render 且啟用 Token 驗證時，由主站後端加入 Bearer Token 並代理 API 請求；前端 JavaScript 使用原同域 API 路徑即可，團隊 Token 放在伺服器端環境變數。

設施 API 的 `source` 可能包含官方公廁、Geoapify、Overpass 與本機圖資，或標示部分資料暫缺。新前端應將這個欄位與設施清單一併顯示，依來源提供相應的 Geoapify、OpenStreetMap 及政府開放資料標示。

```html
<link rel="stylesheet" href="/vendor/leaflet/leaflet.css">
<link rel="stylesheet" href="/src/modules/runningMap.css">
<link rel="stylesheet" href="/src/modules/routePreview.css">
<script src="/vendor/leaflet/leaflet.js"></script>
<div id="running-map" style="height:400px"></div>
<details id="coach-plan"><summary>查看詳細路線</summary></details>
```

## 初始化、定位、設施與路線

```js
import {
  createRunningMap, createLocationTracker, validFix,
  query, searchNearby, routeCandidates, weatherAtPosition,
} from "/src/modules/outdoors.js";

const {tile_url} = await query("areas", {});
const map = createRunningMap({
  container: document.getElementById("running-map"),
  leaflet: window.L,
  tileUrl: tile_url,
  center: [23.7, 120.9], // 尚未定位時的地圖視野
  zoom: 8,
});
const tracker = createLocationTracker();
let position = null;

tracker.getOnce(fix => {
  if (!validFix(fix)) return;
  position = fix.coords;
  map.updatePosition(fix, {center: true});
}, error => console.warn(error.message));

// 接到使用者確認規劃動作後，使用定位產生路線
async function plan(distanceKm) {
  if (!position || position.accuracy > 150) throw Error("請先取得準確定位");
  const route = await routeCandidates({
    latitude: position.latitude, longitude: position.longitude,
    distanceKm, strategy: {layout: "circuit", laps: 1},
  });
  map.drawRoute(route);
  map.showFacilities(route.facilities?.places || [], {alongRoute: true, source: route.facilities?.source || ""});
  return route;
}

async function nearby() {
  const {lat, lng} = map.getCenter();
  const {places, source} = await searchNearby(lat, lng);
  map.showFacilities(places, {source});
}

// 由宿主的開始跑步按鈕呼叫
function followPosition() {
  tracker.startTracking(fix => {
    if (validFix(fix)) map.updatePosition(fix, {center: true});
  }, console.warn);
}

// 離開畫面時釋放
// tracker.stopTracking();
// map.destroy();
```

天氣可呼叫 `weatherAtPosition({latitude, longitude, departureAt})`；`departureAt` 省略時查現在。現有獨立展示用的 `planRoute` 呼叫原有教練預覽入口，正式 Agent 可直接呼叫工具 API 並將結果傳給地圖。

## 顯示 Agent 規劃的詳細地圖

```js
import {createRoutePreview} from "/src/modules/routePreview.js";

// candidate 為 /routes/plan 的 data，或其中一筆 alternatives
document.querySelector("#coach-plan").append(createRoutePreview(candidate));
```

展開時載入底圖、路線及沿途圖示，可搜尋附近設施、回到完整路線。收合時釋放地圖與未完成請求，底圖失敗時使用路線輪廓。此元件只使用既有路線資料。

## GPS 實際跑步紀錄

### 雲端地圖的 GPS 測距測試

從 [雲端慢跑地圖](https://pace-weather-map.onrender.com/) 登入後，按 **開始測距**。當畫面顯示定位已就緒，就可以攜手機在戶外走動。畫面顯示累積實際移動距離（公尺）、目前 GPS 誤差及紫色軌跡。按停止測距可保留結果並暫停監聽，繼續測距時會開始新的軌跡段，按歸零清除結果。測試距離資料保存在當前頁面的記憶體，移動的 GPS 點無須上傳至服務。

計算使用 Haversine 地表距離加總，依 PACE 既有跑步 GPS 紀錄的取樣限制，精度大於 35 公尺、重複或無效時間戳、異常高速跳點及小幅定位抖動不計入。速度合理上限為 20 m/s（72 km/h），另依兩點定位誤差增加最多 15 公尺容許值。超過 30 秒的定位中斷會開始新軌跡段，避免將失去訊號時的直線距離算進總距離。合理的短暫中斷以紫色虛線顯示，並持續跟隨即時定位。實際測試建議保持頁面在前景並在戶外移動足夠距離。

其他前端可以匯入純計算模組，使用已授權的 GPS 樣本：

```js
import {createGpsDistanceTracker} from "/src/modules/outdoors.js";

const measurement = createGpsDistanceTracker();
measurement.start();
// 在 createLocationTracker 的定位成功 callback 中更新
function onGpsFix(position) {
  const data = measurement.append(position);
  map.drawTrack(data.segments, {gaps: data.gaps});
  // data.distance_m 為累積公尺，data.accuracy_m 為 GPS 誤差
}
```

### 正式運動紀錄整合

地圖的 `map.drawTrack(segments)` 接受獨立軌跡段陣列，座標格式為 [緯度, 經度]。暫停前後分成不同 segment 可避免畫出錯誤直線。

```js
map.drawTrack([[[24.1211, 120.6743], [24.1213, 120.6745]]]);
```

`createRunRecorder` 是可共用的瀏覽器 GPS 控制器。跑步紀錄組提供持久化、距離與配速計算 API 後可接上此介面。控制器會送出有效 GPS 位置、依序處理回應、更新地圖，並在暫停或離開時停止監聽及等候佇列完成。

```js
import {createRunRecorder} from "/src/modules/outdoors.js";

const recorder = createRunRecorder({
  api: async (path, body) => {
    const response = await fetch("/api/" + path, {
      method: "POST", headers: {"Content-Type": "application/json"},
      credentials: "same-origin", body: JSON.stringify(body),
    });
    if (!response.ok) throw Error("GPS 紀錄失敗");
    return response.json();
  },
  onUpdate: data => map.drawTrack(data.segments),
  onPosition: fix => map.updatePosition(fix),
  onStatus: message => console.log(message),
});

// recorder.setSnapshot(previousData); // 載入先前紀錄
// await recorder.start(runId);
// await recorder.stop();
```

預期的宿主 API 契約（相容完整 PACE 版，可調整傳入的 api adapter）：

- POST `run/{runId}/gps/start`，body 為 {}，回傳 `session`、`distance_m`、`points`、配速等當前統計。
- POST `run/{runId}/gps`，body 包含 session、latitude、longitude、accuracy、timestamp（毫秒），回傳上述統計及 accepted、reason； accepted 為 true 時包含 point.segment、point.position（[緯度, 經度]）。
- 歷史快照包含統計及 `segments`；跑步紀錄服務負責持久化、會話授權、有效取樣、分段距離及平均配速計算。

宿主應在跑步暫停、完成或頁面卸載時呼叫 stop。純戶外服務提供地圖、定位與 GPS 控制器，持久化跑步紀錄由宿主提供。

## 獨立展示

`backend.app:app` 提供完整地圖範例與原有規則式教練預覽，`backend.openStreet.outdoorApp:app` 則提供可供 Agent 使用的純工具 API。裝置定位預設在地圖初始化後自動請求；定位失敗可以手動選區、選點或重試。Windows 本機備援只適用使用者自己的電腦，手機須使用裝置本身的定位。
