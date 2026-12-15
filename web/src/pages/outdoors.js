import { locate, mealPreview, query } from "../api/outdoors.js";
import { drawMap, outline } from "./map.js";

const $ = id => document.getElementById(id);
const area = $("area"), time = $("time"), distance = $("distance");
const format = options => new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", ...options });
const stamp = format({ month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const hour = 3600000;
let areas, tileURL, selected, routeRequest, forecastRequest, locationAttempt = 0;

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
  weatherValues({condition: "查詢預報中…"});
  $("forecast").textContent = "";
  $("refresh").disabled = true;
  try {
    const w = await query("weather", params, signal);
    if (signal.aborted) return;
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
  selected = route;
  for (const el of $("options").children) el.setAttribute("aria-pressed", el.dataset.id === route.route_id);
  $("total").textContent = route.distance_km;
  $("repeats").textContent = repetitions(route);
  $("name").textContent = route.name;
  $("start").textContent = "起終點 · " + route.start;
  $("directions").textContent = route.directions;
  $("restrictions").textContent = route.restrictions;
  $("source").replaceChildren(link("場地介紹", route.source_url), " ・ ",
    link("© OpenStreetMap contributors", "https://www.openstreetmap.org/copyright"),
    " ・ " + route.verified_at + " " + route.verification);
  $("copy-status").textContent = "";
  $("manual-copy").hidden = true;
  drawMap(route, tileURL);
  // The host coach can consume the preview, without exposing a nutrition token.
  document.dispatchEvent(new CustomEvent("pace:route-selected", {detail: {
    route_id: route.route_id, area_id: route.area_id, laps: route.laps,
    nutrition: mealPreview(route),
  }}));
}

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
  } catch {
    if (!signal.aborted) showError("暫時無法顯示這個區域的路線。");
  }
}

function showError(message) {
  $("load-error").hidden = false;
  $("load-error").firstElementChild.textContent = message;
}

function changeArea(message = "") {
  locationAttempt++;
  $("locate").disabled = false;
  $("location-status").textContent = message;
  loadWeather();
  loadRoutes();
}

$("locate").onclick = () => {
  const status = $("location-status");
  if (!navigator.geolocation || !window.isSecureContext) {
    status.textContent = "瀏覽器未支援定位，請使用 HTTPS 或手動選區。";
    return;
  }
  const attempt = ++locationAttempt;
  $("locate").disabled = true;
  status.textContent = "正在取得這一次的位置…";
  navigator.geolocation.getCurrentPosition(position => {
    if (attempt !== locationAttempt) return;
    $("locate").disabled = false;
    try {
      area.value = locate(areas, position).area_id;
      changeArea("已依本次定位選區，精度約 " + Math.round(position.coords.accuracy) + " 公尺。");
    } catch (e) {
      status.textContent = e.message + " 下方顯示原先選區。";
    }
  }, error => {
    if (attempt !== locationAttempt) return;
    $("locate").disabled = false;
    status.textContent = (error.code === 1 ? "未授權定位。" : "本次定位失敗。") + "可手動選區，下方顯示原先選區。";
  }, {maximumAge: 0, timeout: 10000, enableHighAccuracy: true});
};

$("copy").onclick = async () => {
  const route = selected;
  const summary = [route.name + " · " + route.distance_km + " km（" + repetitions(route) + "）",
    "起終點：" + route.start, route.directions, route.restrictions,
    route.verified_at + " " + route.verification + " · © OpenStreetMap contributors",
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
    changeArea();
  } catch {
    $("condition").textContent = "未取得區域";
    showError("區域載入失敗，請檢查連線。");
  }
}

area.onchange = () => changeArea();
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
