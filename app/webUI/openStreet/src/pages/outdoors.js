import { areaAt, locate, query, planRoute, weatherAtPosition, supportsLocalPosition, createLocationTracker, validFix }
  from "../modules/outdoors.js?v=gps-follow2";
import { clearPin, drawMap, initializeMap, showDevice, showRouteFacilities, drawGpsTrack, showRunningDestination } from "./map.js?v=gps-follow2";
import { setupGpsDistance } from "./gpsDistance.js?v=gps-follow2";
import { createRunPredictions } from "../modules/runPredictions.js?v=predictions-v2";

const $ = id => document.getElementById(id);
const area = $("area"), time = $("time");
const format = options => new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", ...options });
const stamp = format({ month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const hour = 3600000;
let areas, tileURL, selected, forecastRequest;

const tracker = createLocationTracker();
let weatherData = null, weatherState = "loading";
let followingRoute = false;
let originPoint = null;
let lookupSerial = 0;
let locationSource = "manual_area", locationArea = null, locationTime = null;

const predictions = createRunPredictions({
  root: $("run-predictions"), weight: $("run-weight"), pace: $("run-pace"),
  weightError: $("run-weight-error"), paceError: $("run-pace-error"), departure: () => time.value,
  jump: $("show-predictions"),
  onResult({kcal, distance_km}) {
    if (window.parent !== window) window.parent.postMessage({type: "fitness-run-prediction", kcal, distance_km}, window.location.origin);
  },
});
$("run-weight").oninput = $("run-pace").oninput = () => predictions.refresh();
$("show-predictions").onclick = () => {
  $("run-predictions").scrollIntoView({block: "start"});
  $("run-predictions").focus({preventScroll: true});
};

// 單欄版面時地圖要在預測前面。搬同一個節點（不用 CSS 調順序），鍵盤與報讀順序才會和畫面一致。
const singleColumn = window.matchMedia("(max-width: 760px)");
function placePredictions() {
  (singleColumn.matches ? $("workspace") : document.querySelector(".planner")).append($("run-predictions"));
}
singleColumn.addEventListener("change", placePredictions);
placePredictions();

function publishContext() {
  document.dispatchEvent(new CustomEvent("pace:outdoor-context", {detail: {
    location: {area_id: locationArea, source: locationSource, captured_at: locationTime},
    origin: originPoint ? {lat:originPoint[0], lon:originPoint[1]} : null,
    preview_area_id: area.value, requested_distance_km: $("plan-km").valueAsNumber || null,
    departure_at: time.value || null, weather_status: locationArea || originPoint ? weatherState : "unsupported",
    weather: locationArea || originPoint ? weatherData : null,
  }}));
}

function link(text, url) {
  const a = document.createElement("a");
  a.href = url;
  a.textContent = text;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function departureTimes() {
  const last = time.value;
  const start = Math.floor(Date.now() / hour) * hour;
  time.replaceChildren(new Option("現在出發", ""));
  for (let i = 1; i <= 48; i++) {
    const date = new Date(start + i * hour);
    time.add(new Option(stamp.format(date), date.toISOString()));
  }
  if (last && Date.parse(last) > start) time.value = last;
}

function weatherIcon(condition, at) {
  const hour = Number(clock.format(at).slice(0, 2));
  const night = hour < 6 || hour >= 18;
  if (/雷/.test(condition)) return "CloudLightning";
  if (/雨/.test(condition)) return "CloudRain";
  if (/霧/.test(condition)) return "CloudFog";
  if (/多雲/.test(condition)) return night ? "CloudMoon" : "CloudSun";
  if (/晴/.test(condition)) return night ? "Moon" : "Sun";
  return "Cloud";
}

function weatherValues(w = {}) {
  const metric = (value, unit) => value == null ? "—" : Number(value.toFixed(1)) + unit;
  $("temp").textContent = metric(w.temperature_c, "°");
  $("feels").textContent = w.source ? "體感 " + metric(w.apparent_c, "°C") : "";
  $("rain").textContent = w.precipitation_mm != null ? metric(w.precipitation_mm, " mm") : metric(w.rain_pct, "%");
  $("rain-label").textContent = w.precipitation_mm != null ? "降雨量" : w.rain_period_hours === 3 ? "3 小時降雨機率" : "降雨機率";
  $("humidity").textContent = metric(w.humidity_pct, "%");
  $("wind").textContent = metric(w.wind_mps, " m/s");
  $("condition").textContent = w.condition || "天氣缺值";
  $("sky-icon").setAttribute("href", "/map-assets/icons.svg#" + weatherIcon(w.condition, new Date(w.valid_at || Date.now())));
}

async function loadWeather() {
  forecastRequest?.abort();
  const { signal } = forecastRequest = new AbortController();
  const params = {area_id: area.value};
  if (time.value) params.at = time.value;
  weatherData = null;
  weatherState = "loading";
  publishContext();
  weatherValues({condition: "查詢預報中…"});
  $("forecast").textContent = "";
  $("refresh").disabled = true;
  if (!originPoint && !area.value) {
    weatherState = "unsupported";
    weatherValues({condition:"請先定位"});
    $("forecast").textContent = "請取得目前位置或選擇地圖起點，才能查詢出發地天氣。";
    $("refresh").disabled = false;
    publishContext();
    return;
  }
  try {
    const w = originPoint
      ? await weatherAtPosition({latitude:originPoint[0], longitude:originPoint[1], departureAt:time.value || null}, {signal})
      : await query("weather", params, signal);
    if (signal.aborted) return;
    weatherData = w;
    weatherState = "ready";
    publishContext();
    weatherValues(w);
    const period = stamp.format(new Date(w.valid_at)) + (w.valid_until ? "–" + clock.format(new Date(w.valid_until)) : "");
    const notes = [period + (time.value ? " 預報" : " 天氣")];
    if (w.retrieved_at) notes.push(stamp.format(new Date(w.retrieved_at)) + " 取得");
    if (w.fallback) notes.push("氣象署此時段無資料，改用備援");
    if (w.stale) notes.push("更新失敗，顯示較早快取");
    else if (w.cached) notes.push("快取");
    if (w.missing_fields?.length) notes.push("— 表示缺資料");
    const metNorway = w.source?.startsWith("MET Norway");
    if (metNorway) notes.push("逐時預報備援");
    const provider = w.source === "CWA" ? "中央氣象署・臺中市南區" : metNorway ? "MET Norway" : "Open-Meteo";
    const providerUrl = w.source_url || (metNorway ? "https://api.met.no/" : "https://open-meteo.com/");
    $("forecast").replaceChildren(link(provider, providerUrl),
      " ・ " + notes.join(" ・ "));
  } catch {
    if (signal.aborted) return;
    weatherState = "unavailable";
    publishContext();
    weatherValues({condition: "預報暫時無法使用"});
    $("forecast").textContent = "請點選重新整理再試，仍可查看路線。";
  } finally {
    if (!signal.aborted) $("refresh").disabled = false;
  }
}

function repetitions(r) {
  return r.distance_m.toLocaleString("zh-TW") + " m × " + r.laps + (r.kind === "loop" ? " 圈" : " 趟往返");
}

function selectRoute(route) {
  cancelPlanning();
  selected = route;
  document.querySelector(".summary").hidden = document.querySelector(".details").hidden = false;
  $("total").textContent = route.distance_km;
  $("repeats").textContent = repetitions(route);
  $("name").textContent = route.name;
  $("start").textContent = "起終點 · " + route.start;
  const terrain = route.terrain;
  const amenities = route.facilities;
  const profile = [
    route.route_review,
    route.recommendation?.replace(/。$/, ""),
    terrain ? "海拔 " + terrain.min_m + "–" + terrain.max_m + " m，預估總爬升 " + terrain.ascent_m + " m，最大取樣坡度 " + (terrain.max_grade_pct ?? "未知") + "%（" + terrain.source + "）" : "地形資料未取得",
    amenities ? "沿線 150 m 內公廁 " + amenities.toilets + " 處、" + (amenities.shops === null ? "便利商店資料不足" : "便利商店 " + amenities.shops + " 處") + "（" + amenities.source + "）" : "設施資料不足",
  ].filter(Boolean).join("。");
  $("directions").textContent = route.directions + " " + profile;
  $("restrictions").textContent = route.restrictions;
  $("source").replaceChildren(link(route.dynamic ? "步行路由服務" : "場地介紹", route.source_url), " ・ ",
    link("© OpenStreetMap contributors", "https://www.openstreetmap.org/copyright"),
    " ・ " + (route.verified_at || "") + " " + route.verification);
  $("copy-status").textContent = "";
  $("manual-copy").hidden = true;
  drawMap(route, tileURL);
  showRouteFacilities(route.facilities?.places, route.facilities?.source);
  void predictions.show(route);
  document.dispatchEvent(new CustomEvent("pace:dynamic-plan", {detail: route.plan}));
}

let planRequest = null;
function cancelPlanning() {
  planRequest?.abort();
  planRequest = null;
  $("plan-run").disabled = false;
  $("plan-status").textContent = "";
}

$("plan-run").onclick = async () => {
  cancelPlanning();
  const km = $("plan-km").valueAsNumber;
  if (!$("plan-km").checkValidity() || !Number.isFinite(km)) {
    $("plan-status").textContent = "請輸入 0.5 至 21.1 公里。";
    return;
  }
  if (!originPoint || (locationSource !== "map_pin" && Date.now() - Date.parse(locationTime) > 300000)) {
    $("plan-status").textContent = "請先在地圖上設為出發點，或按「定位一次」取得新位置。";
    return;
  }
  const [lat, lon] = originPoint;
  if (tracker.tracking) {
    stopDevice();
    locationSource = "once";
    $("location-status").textContent = "已取用本次出發點並停止即時定位。";
    publishContext();
  }
  const controller = planRequest = new AbortController();
  $("plan-run").disabled = true;
  $("plan-status").textContent = "正在比較多條路線，約需 10 到 15 秒…";
  try {
    const p = await planRoute({latitude:lat, longitude:lon, distanceKm:km, departureAt:time.value || null,
      preference:$("plan-preference").value || null},
      {signal:controller.signal});
    if (controller.signal.aborted) return;
    const weather = p.weather;

    const style = p.layout === "return" ? "往返" : "環線";
    selectRoute({...p, plan:p, dynamic:true, kind:"loop", name:"路線規劃 · " + style,
      start:"距指定出發點約 " + p.snap_m + " 公尺的步行道路",
      directions:p.agent + "依出發時段天氣（" + weather.condition + "、" + weather.temperature_c +
        "°C）規劃" + style + "。目標 " + p.target_km + " km，沿圖示路線跑 " + p.laps + " 圈，共 " + p.distance_km + " km。",
      restrictions:"請依現場通行標誌與路況行進。", verification:"即時計算",
      source_url:"https://valhalla.openstreetmap.de/"});
    $("plan-status").textContent = "已顯示本次動態路線。氣象資料時間 " + stamp.format(new Date(weather.valid_at)) + "（臺灣時間）。";
  } catch (error) {
    if (!controller.signal.aborted) {
      $("plan-status").textContent = error.message + " 地圖保留上一次預覽。";
    }
  } finally {
    if (planRequest === controller) {
      planRequest = null;
      $("plan-run").disabled = false;
    }
  }
};
$("plan-km").oninput = () => { cancelPlanning(); publishContext(); };
$("plan-preference").onchange = () => cancelPlanning();

function showError(message) {
  $("load-error").hidden = false;
  $("load-error").firstElementChild.textContent = message;
}

function scrollToRequestedHash() {
  const id = window.location.hash.slice(1);
  if (!id) return;
  requestAnimationFrame(() => {
    const target = id === "map" ? $("map").closest(".map-frame") : $(id);
    if (target?.getBoundingClientRect().height > 0) target.scrollIntoView({block: "start"});
  });
}

function changeArea(message = "") {
  cancelPlanning();
  predictions.clear();
  selected = null;
  document.querySelector(".summary").hidden = document.querySelector(".details").hidden = true;
  $("workspace").hidden = false;
  const previewArea = areas.find(item => item.area_id === area.value);
  $("mapRegionLabel").textContent = previewArea?.name || (originPoint ? "目前位置" : "尚未定位");
  initializeMap(previewArea ? [previewArea.lat, previewArea.lon] : [23.7,120.95], tileURL, previewArea ? 16 : 7);
  scrollToRequestedHash();
  $("location-status").textContent = message;
  loadWeather();
}

function setLocation(source, found, message, timestamp = null) {
  const firstFix = !locationTime;
  cancelPlanning();
  if (source === "manual_area") originPoint = null;
  locationSource = source;
  locationTime = timestamp;
  locationArea = found?.area_id || null;
  $("mapRegionLabel").textContent = found?.name || (originPoint ? "目前位置" : "尚未定位");
  if (found && found.area_id !== area.value) {
    area.value = found.area_id;
    changeArea(message);
  } else {
    if (!found && originPoint && area.value) {
      area.value = "";
      changeArea(message);
      return;
    }
    $("location-status").textContent = message;
    publishContext();
    if (originPoint && (source !== "live" || firstFix)) loadWeather();
  }
}

function stopDevice() {
  gpsTest.stop();
  lookupSerial++;
  tracker.stopTracking();
  $("windows-locate").disabled = false;
  followingRoute = false;
  $("live").textContent = "開始即時定位";
  $("locate").disabled = false;
  showDevice(null);
}

async function deviceLookup(live, windows = false, automatic = false) {
  stopDevice();
  if (!automatic) predictions.clear();
  const lookup = lookupSerial;
  clearPin();
  originPoint = null;
  area.value = "";
  if (!windows && !tracker.supported()) {
    setLocation("unavailable", null, "此瀏覽器環境無法定位。請使用 HTTPS 或地圖選點。");
    loadWeather();
    return;
  }
  const source = live ? "live" : "once";
  setLocation(source, null, windows ? "正在取得 Windows 裝置位置…" : "取得裝置位置中…");
  loadWeather();
  $("locate").disabled = true;
  const success = position => {
    $("windows-locate").disabled = false;
    if (!live) $("locate").disabled = false;
    if (!validFix(position)) {
      originPoint = null;
      area.value = "";
      showDevice(null);
      setLocation(source, null, "定位資料無效或已過期，請重試。");
      loadWeather();
      return;
    }
    const {latitude, longitude, accuracy} = position.coords;
    const label = windows ? "Windows 單次定位" : live ? "即時定位中" : "已取得裝置位置";
    const precision = "，誤差約 " + Math.round(accuracy) + " 公尺。";
    let found, message;
    try {
      found = locate(areas, position);
      message = label + precision + "已依定位選區並設為出發點。";
    } catch {
      message = label + precision + (accuracy > 150
        ? "藍圈為估計範圍。請按「地圖選點」，拖曳橘點後按「設為出發點」。"
        : "已設為出發點，天氣將以目前位置查詢。");
    }
    const point = [latitude, longitude];
    originPoint = accuracy <= 150 ? point : null;
    if (!originPoint) area.value = "";
    setLocation(source, found, message, new Date(position.timestamp).toISOString());
    if (!originPoint) loadWeather();
    // A change of area resets the map. Recenter on the actual fix afterwards.
    showDevice(point, accuracy, true);
  };
  const failure = async error => {
    if (windows) {
      stopDevice();
      setLocation("unavailable", null, error.message);
      return;
    }
    if (automatic && error.code !== 1 && await supportsLocalPosition()) {
      if (lookup === lookupSerial) deviceLookup(false, true, automatic);
      return;
    }
    if (lookup !== lookupSerial) return;
    const messages = {1:"未授權定位。", 2:"裝置暫時無法提供位置。", 3:"定位逾時。"};
    if (!live || error.code === 1) stopDevice();
    showDevice(null);
    originPoint = null;
    area.value = "";
    const hint = error.code !== 1 && !$("windows-locate").hidden
      ? "可改按「Windows 定位一次」，或使用地圖選點。" : "可使用地圖選點。";
    setLocation(source, null, (messages[error.code] || "定位失敗。") + hint);
    loadWeather();
  };
  if (windows) {
    $("windows-locate").disabled = true;
    await tracker.getOnce(success, failure, {windows:true});
    return;
  }
  if (live) {
    $("live").textContent = "停止定位";
    tracker.startTracking(success, failure);
  } else {
    tracker.getOnce(success, failure);
  }
}

function toggleRouteTracking() {
  const status = $("location-status");
  const wasFollowing = followingRoute;
  stopDevice();
  if (wasFollowing) {
    status.textContent = "已停止即時定位。";
    return;
  }
  if (!tracker.supported()) {
    status.textContent = "此瀏覽器無法取得位置。請以 HTTPS 開啟地圖。";
    return;
  }
  followingRoute = true;
  status.textContent = "正在取得即時位置…";
  $("live").textContent = "停止定位";
  tracker.startTracking(position => {
    if (!validFix(position)) {
      showDevice(null);
      status.textContent = "定位資料已過期或無效，正在等待更新。";
      return;
    }
    const {latitude, longitude, accuracy} = position.coords;
    showDevice([latitude, longitude], accuracy, "follow");
    status.textContent = "即時定位中 · 誤差約 " + Math.round(accuracy) + " 公尺";
  }, error => {
    if (error.code === 1) stopDevice();
    else showDevice(null);
    status.textContent = {
      1: "未授權定位。可在瀏覽器設定中開啟位置權限。",
      2: "暫時無法取得位置，正在等待更新。",
      3: "定位逾時，正在等待更新。",
    }[error.code] || "暫時無法取得位置。";
  });
}

const gpsTest = setupGpsDistance({
  tracker,
  beforeStart: stopDevice,
  onPosition(position, center) {
    const {latitude, longitude, accuracy} = position.coords;
    showDevice([latitude, longitude], accuracy, center);
  },
  onTrack: drawGpsTrack,
  onActive(active) {
    $("locate").disabled = $("live").disabled = $("windows-locate").disabled = active;
    $("location-status").textContent = active ? "GPS 測距中，請保持地圖頁開啟。" : "GPS 測距已停止。";
  },
});

$("locate").onclick = () => deviceLookup(false);
$("windows-locate").onclick = () => deviceLookup(false, true);
$("live").onclick = () => {
  if (followingRoute || (selected && !tracker.tracking)) return toggleRouteTracking();
  if (!tracker.tracking) return deviceLookup(true);
  stopDevice();
  setLocation("manual_area", {area_id: area.value}, "已停止即時定位，下方顯示所選區域。");
};
window.addEventListener("pagehide", () => {
  stopDevice();
  if (locationSource === "live" || locationSource === "once") {
    setLocation("manual_area", {area_id: area.value}, "定位已結束，下方顯示所選區域。");
  }
});

document.addEventListener("pace:pin-confirmed", ({detail: point}) => {
  stopDevice();
  predictions.clear();
  originPoint = [point.lat, point.lng];
  const found = areaAt(areas, point.lat, point.lng);
  const message = found ? "已設定出發點，附近路線屬於" + found.name + "。"
    : "已設定出發點，可按「規劃慢跑路線」。";
  $("pin-status").textContent = "自訂出發點 " + point.lat.toFixed(5) + ", " + point.lng.toFixed(5);
  setLocation("map_pin", found, message, new Date().toISOString());
});

$("copy").onclick = async () => {
  const route = selected;
  const summary = [route.name + " · " + route.distance_km + " km（" + repetitions(route) + "）",
    "起終點：" + route.start, route.directions, route.restrictions,
    (route.verified_at || "") + " " + route.verification + " · © OpenStreetMap contributors",
    route.source_url].join("\n");
  try {
    await navigator.clipboard.writeText(summary);
    if (selected === route) $("copy-status").textContent = "已複製路線資訊";
  } catch {
    if (selected !== route) return;
    $("manual-copy").value = summary;
    $("manual-copy").hidden = false;
    $("manual-copy").select();
    $("copy-status").textContent = "請手動複製選取的文字。";
  }
};

async function init() {
  $("load-error").hidden = true;
  try {
    const data = await query("areas");
    areas = data.items;
    tileURL = data.tile_url;
    area.replaceChildren(new Option("目前位置（自動定位）", ""), ...areas.map(a => new Option(a.name, a.area_id)));
    area.disabled = time.disabled = false;
    departureTimes();
    locationArea = area.value;
    $("live").disabled = $("locate").disabled = false;
    changeArea();
    supportsLocalPosition().then(enabled => { $("windows-locate").hidden = !enabled; });
    deviceLookup(false, false, true);
    $("gps-distance-start").disabled = false;
  } catch {
    $("condition").textContent = "未取得區域";
    showError("區域載入失敗，請檢查連線。");
  }
}

area.onchange = () => {
  if (!area.value) return deviceLookup(false);
  stopDevice();
  clearPin();
  originPoint = null;
  locationSource = "manual_area";
  locationArea = area.value;
  locationTime = null;
  changeArea();
};
time.onchange = () => {cancelPlanning();loadWeather();predictions.refresh();};
$("refresh").onclick = loadWeather;
$("retry").onclick = init;
// Refresh at the hour boundary as well as at the provider cache interval.
let lastRefresh = Math.floor(Date.now() / 600000);
setInterval(() => {
  const interval = Math.floor(Date.now() / 600000);
  if (area.disabled || document.hidden || interval === lastRefresh) return;
  lastRefresh = interval;
  departureTimes();
  loadWeather();
}, 15000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !area.disabled) {
    departureTimes();
    loadWeather();
  }
});
init();

// Only the same-origin coach frame may update its selected destination/position.
window.addEventListener("message", (event) => {
  if (event.origin !== window.location.origin || event.source !== window.parent) return;
  const data = event.data;
  if (data?.type === "fitness-run-route") {
    if (!tileURL) return;
    const coords = data.route?.geojson?.coordinates;
    if (data.route?.geojson?.type !== "LineString" || !Array.isArray(coords) || coords.length < 2 || coords.length > 10000 ||
        !coords.every(point => Array.isArray(point) && point.length >= 2 && Number.isFinite(point[0]) && Number.isFinite(point[1]) && Math.abs(point[0]) <= 180 && Math.abs(point[1]) <= 85)) return;
    drawMap(data.route, tileURL);
    showRouteFacilities(Array.isArray(data.route.facilities?.places) ? data.route.facilities.places : [],
      data.route.facilities?.source);
    // 同一個 routeKey 只算一次；預測失敗不影響下面的回覆。
    void predictions.show(data.route, typeof data.routeKey === "string" ? data.routeKey : JSON.stringify([coords[0], data.route.distance_km]));
    if (typeof data.routeKey === "string" && data.routeKey.length <= 128) {
      window.parent.postMessage({type:"fitness-run-route-ack", routeKey:data.routeKey}, window.location.origin);
    }
    return;
  }
  if (!data || !Array.isArray(data.position || data.place?.point)) return;
  const point = data.position || data.place.point;
  if (point.length !== 2 || !point.every(Number.isFinite) || Math.abs(point[0]) > 85 || Math.abs(point[1]) > 180) return;
  if (data.type === "fitness-run-destination" && ["wc", "shop"].includes(data.place?.kind) && Number.isFinite(data.place?.distance)) {
    showRunningDestination(data.place);
  } else if (data.type === "fitness-run-position" && Number.isFinite(data.accuracy) && data.accuracy > 0 && data.accuracy <= 8) {
    showDevice(point, data.accuracy, "follow");
  }
});
