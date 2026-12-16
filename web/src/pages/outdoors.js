import { areaAt, locate, mealPreview, query } from "../api/outdoors.js";
import { clearPin, drawMap, outline, showDevice } from "./map.js";

const $ = id => document.getElementById(id);
const area = $("area"), time = $("time"), distance = $("distance");
const format = options => new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", ...options });
const stamp = format({ month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const hour = 3600000;
let areas, tileURL, selected, routeRequest, forecastRequest, locationAttempt = 0;

let watch = null, weatherData = null, weatherState = "loading", candidateRoutes = null;
let originPoint = null;
let locationSource = "manual_area", locationArea = null, locationTime = null;

function startDistance(start) {
  if (!originPoint) return null;
  const radians = Math.PI / 180;
  const [lat, lon] = originPoint;
  const [startLon, startLat] = start;
  const h = Math.sin((startLat - lat) * radians / 2) ** 2 +
    Math.cos(lat * radians) * Math.cos(startLat * radians) * Math.sin((startLon - lon) * radians / 2) ** 2;
  return Math.round(12742017.6 * Math.asin(Math.sqrt(Math.min(1, h))));
}

function publishContext() {
  document.dispatchEvent(new CustomEvent("pace:outdoor-context", {detail: {
    location: {area_id: locationArea, source: locationSource, captured_at: locationTime},
    preview_area_id: area.value, requested_distance_km: Number(distance.value) || null,
    departure_at: time.value || null, weather_status: locationArea ? weatherState : "unsupported",
    weather: locationArea ? weatherData : null,
    candidates: locationArea ? candidateRoutes?.map(({start_point, ...candidate}) => ({
      ...candidate, straight_line_to_start_m: startDistance(start_point)
    })) ?? null : [],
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
  $("rain").textContent = metric(w.rain_pct, "%");
  $("rain-label").textContent = w.rain_period_hours === 3 ? "3 小時降雨機率" : "降雨機率";
  $("humidity").textContent = metric(w.humidity_pct, "%");
  $("wind").textContent = metric(w.wind_mps, " m/s");
  $("condition").textContent = w.condition || "天氣缺值";
  $("sky-icon").setAttribute("href", "/icons.svg#" + weatherIcon(w.condition, new Date(w.valid_at || Date.now())));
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
  try {
    const w = await query("weather", params, signal);
    if (signal.aborted) return;
    weatherData = w;
    weatherState = "ready";
    publishContext();
    weatherValues(w);
    const period = stamp.format(new Date(w.valid_at)) + "–" + clock.format(new Date(w.valid_until));
    const notes = [period + " 預報", stamp.format(new Date(w.retrieved_at)) + " 取得"];
    if (w.fallback) notes.push("氣象署此時段無資料，改用備援");
    if (w.stale) notes.push("更新失敗，顯示較早快取");
    else if (w.cached) notes.push("快取");
    if (w.missing_fields.length) notes.push("— 表示缺資料");
    $("forecast").replaceChildren(link(w.source === "CWA" ? "中央氣象署・臺中市南區" : "Open-Meteo", w.source_url),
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
  for (const el of $("options").children) el.setAttribute("aria-pressed", el.dataset.id === route.route_id);
  $("total").textContent = route.distance_km;
  $("repeats").textContent = repetitions(route);
  $("name").textContent = route.name;
  $("start").textContent = "起終點 · " + route.start;
  $("directions").textContent = route.directions;
  $("restrictions").textContent = route.restrictions;
  $("source").replaceChildren(link(route.dynamic ? "步行路由服務" : "場地介紹", route.source_url), " ・ ",
    link("© OpenStreetMap contributors", "https://www.openstreetmap.org/copyright"),
    " ・ " + (route.verified_at || "") + " " + route.verification);
  $("copy-status").textContent = "";
  $("manual-copy").hidden = true;
  drawMap(route, tileURL);
  // The host coach can consume the preview, without exposing a nutrition token.
  if (route.dynamic) {
    document.dispatchEvent(new CustomEvent("pace:dynamic-plan", {detail: route.plan}));
    return;
  }
  document.dispatchEvent(new CustomEvent("pace:route-selected", {detail: {
    route_id: route.route_id, area_id: route.area_id, laps: route.laps,
    nutrition: mealPreview(route),
  }}));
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
  if (watch !== null) {
    stopDevice();
    locationSource = "once";
    $("location-status").textContent = "已取用本次出發點並停止即時定位。";
    publishContext();
  }
  const controller = planRequest = new AbortController();
  $("plan-run").disabled = true;
  $("plan-status").textContent = "教練正在查詢出發點天氣與步行路網…";
  try {
    const response = await fetch("/api/v1/coach/run-plans/preview", {
      method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
      body:JSON.stringify({lat, lon, distance_km:km}),
    });
    const json = await response.json();
    if (!response.ok) throw new Error(json.error?.message || "規劃失敗，請重試。");
    if (controller.signal.aborted) return;
    const p = json.data;
    const weather = p.weather;
    const style = p.layout === "return" ? "往返" : "環線";
    selectRoute({...p, plan:p, dynamic:true, kind:"loop", name:"教練規劃 · " + style,
      start:"距指定出發點約 " + p.snap_m + " 公尺的步行道路",
      directions:p.agent + "依出發點當下天氣（" + weather.condition + "、" + weather.temperature_c +
        "°C）規劃" + style + "。目標 " + p.target_km + " km，沿圖示路線跑 " + p.laps + " 圈，共 " + p.distance_km + " km。",
      restrictions:"請依現場通行標誌與路況行進。", verification:"即時計算",
      source_url:"https://valhalla.openstreetmap.de/"});
    $("plan-status").textContent = "已顯示本次動態路線。氣象資料時間 " + stamp.format(new Date(weather.valid_at)) + "（臺灣時間）。";
  } catch (error) {
    if (!controller.signal.aborted) $("plan-status").textContent = error.message + " 地圖保留上一次預覽。";
  } finally {
    if (planRequest === controller) {
      planRequest = null;
      $("plan-run").disabled = false;
    }
  }
};
$("plan-km").oninput = cancelPlanning;

function routeButton(route) {
  const button = document.createElement("button");
  button.dataset.id = route.route_id;
  const description = document.createElement("span");
  const name = document.createElement("b");
  name.textContent = route.name;
  const info = document.createElement("small");
  info.textContent = distance.value ? repetitions(route) : (route.kind === "loop" ? "環狀路線" : "原路折返");
  description.append(name, info);
  const km = document.createElement("strong");
  km.textContent = route.distance_km + " km";
  button.append(outline(route), description, km);
  button.onclick = () => selectRoute(route);
  return button;
}

async function loadRoutes() {
  cancelPlanning();
  candidateRoutes = null;
  publishContext();
  routeRequest?.abort();
  const { signal } = routeRequest = new AbortController();
  const params = {area_id: area.value};
  if (distance.value) params.distance_km = distance.value;
  $("workspace").hidden = $("load-error").hidden = true;
  try {
    const { items } = await query("routes", params, signal);
    if (signal.aborted) return;
    if (!items.length) throw new Error("empty");
    $("options").replaceChildren(...items.map(routeButton));
    $("workspace").hidden = false;
    selectRoute(items[0]);
    candidateRoutes = items.map(({route_id, name, start, distance_m, laps, distance_km,
      restrictions, verified_at, source_url, geojson}) => ({route_id, name, start, start_point: geojson.coordinates[0], distance_m, laps,
      distance_km, restrictions, verified_at, source_url}));
    publishContext();
  } catch {
    if (!signal.aborted) {
      candidateRoutes = [];
      publishContext();
      showError("暫時無法顯示這個區域的路線。");
    }
  }
}

function showError(message) {
  $("load-error").hidden = false;
  $("load-error").firstElementChild.textContent = message;
}

function changeArea(message = "") {
  candidateRoutes = null;
  $("location-status").textContent = message;
  loadWeather();
  loadRoutes();
}

function setLocation(source, found, message, timestamp = null) {
  cancelPlanning();
  if (source === "manual_area") originPoint = null;
  locationSource = source;
  locationTime = timestamp;
  locationArea = found?.area_id || null;
  if (found && found.area_id !== area.value) {
    area.value = found.area_id;
    changeArea(message);
  } else {
    $("location-status").textContent = message;
    publishContext();
  }
}

function stopDevice() {
  locationAttempt++;
  if (watch !== null) navigator.geolocation.clearWatch(watch);
  watch = null;
  $("live").textContent = "開始即時定位";
  $("locate").disabled = false;
  showDevice(null);
}

function deviceLookup(live) {
  stopDevice();
  clearPin();
  originPoint = null;
  if (!navigator.geolocation || !window.isSecureContext) {
    setLocation("unavailable", null, "此瀏覽器環境無法定位。請使用 HTTPS 或地圖選點。");
    return;
  }
  const attempt = locationAttempt;
  const source = live ? "live" : "once";
  setLocation(source, null, "取得裝置位置中…");
  $("locate").disabled = true;
  const success = position => {
    if (attempt !== locationAttempt) return;
    const {latitude, longitude, accuracy} = position.coords;
    let found, message;
    try {
      found = locate(areas, position);
      message = (live ? "即時定位中" : "已依本次定位選區") +
        "，誤差約 " + Math.round(accuracy) + " 公尺。";
    } catch (error) {
      message = error.message + " 下方顯示手動可選的展示區域。";
    }
    const age = Date.now() - position.timestamp;
    if (age >= -30000 && age <= 300000 && Number.isFinite(accuracy) && accuracy > 0) {
      showDevice([latitude, longitude], accuracy, true);
    } else {
      showDevice(null);
    }
    originPoint = age >= -30000 && age <= 300000 && accuracy > 0 && accuracy <= 150
      ? [latitude, longitude] : null;
    setLocation(source, found, message, new Date(position.timestamp).toISOString());
    if (!live) $("locate").disabled = false;
  };
  const failure = error => {
    if (attempt !== locationAttempt) return;
    const messages = {1:"未授權定位。", 2:"裝置暫時無法提供位置。", 3:"定位逾時。"};
    if (!live || error.code === 1) stopDevice();
    showDevice(null);
    originPoint = null;
    setLocation(source, null, (messages[error.code] || "定位失敗。") + "可使用地圖選點。");
  };
  const options = {maximumAge: 0, timeout: 10000, enableHighAccuracy: true};
  if (live) {
    $("live").textContent = "停止定位";
    watch = navigator.geolocation.watchPosition(success, failure, options);
  } else {
    navigator.geolocation.getCurrentPosition(success, failure, options);
  }
}

$("locate").onclick = () => deviceLookup(false);
$("live").onclick = () => {
  if (watch === null) return deviceLookup(true);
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
  originPoint = [point.lat, point.lng];
  const found = areaAt(areas, point.lat, point.lng);
  const message = found ? "已設定出發點，附近路線屬於" + found.name + "。"
    : "已設定出發點，可按「請教練規劃路線」。下方參考路線屬於原選區。";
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
    area.replaceChildren(...areas.map(a => new Option(a.name, a.area_id)));
    area.disabled = time.disabled = false;
    departureTimes();
    locationArea = area.value;
    $("live").disabled = $("locate").disabled = false;
    changeArea();
  } catch {
    $("condition").textContent = "未取得區域";
    showError("區域載入失敗，請檢查連線。");
  }
}

area.onchange = () => {
  stopDevice();
  clearPin();
  originPoint = null;
  locationSource = "manual_area";
  locationArea = area.value;
  locationTime = null;
  changeArea();
};
distance.onchange = loadRoutes;
time.onchange = $("refresh").onclick = loadWeather;
$("retry").onclick = () => areas ? loadRoutes() : init();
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
