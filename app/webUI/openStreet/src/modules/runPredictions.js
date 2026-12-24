// 跑步預測卡片。數字全部來自 /api/v1/run-predictions，這裡不另寫公式。
// 體重與配速只留在欄位裡並隨單次請求送出，不寫入任何儲存空間、網址或 log。

const clock = new Intl.DateTimeFormat("zh-TW", {timeZone: "Asia/Taipei", hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
const CRITERIA = {distance: "距離", ascent: "爬升", temperature: "氣溫"};

export function parseWeight(text) {
  const raw = String(text ?? "").trim();
  if (!raw) return {value: null, error: ""};
  const value = Number(raw);
  return Number.isFinite(value) && value >= 30 && value <= 200
    ? {value, error: ""} : {value: null, error: "體重請填 30 到 200 公斤。"};
}

export function parsePace(text) {
  const raw = String(text ?? "").trim().replace("：", ":");
  if (!raw) return {value: null, error: ""};
  const parts = /^(\d{1,2}):([0-5]\d)$/.exec(raw);
  const value = parts ? Number(parts[1]) + Number(parts[2]) / 60
    : /^\d{1,2}(\.\d+)?$/.test(raw) ? Number(raw) : NaN;
  return value >= 3 && value <= 12
    ? {value, error: ""} : {value: null, error: "配速請填每公里 3 到 12 分鐘，例如 6:30。"};
}

// 最多 8 個連續整點，建議時刻一定在裡面。
export function pickHours(hours, bestAt, size = 8) {
  const found = hours.findIndex(hour => hour.at === bestAt);
  const start = Math.max(0, Math.min(found - 3, hours.length - size));
  return hours.slice(start, start + size);
}

function durationText(seconds) {
  const hours = Math.floor(seconds / 3600), minutes = Math.floor(seconds % 3600 / 60);
  return "約 " + (hours ? hours + " 小時 " : "") + minutes + " 分 " + seconds % 60 + " 秒";
}

const paceText = pace => {
  const total = Math.round(pace * 60);
  return Math.floor(total / 60) + " 分" + (total % 60 ? " " + total % 60 + " 秒" : "");
};

export function createRunPredictions({root, weight, pace, weightError, paceError, departure,
  document: doc = globalThis.document, fetch: request = (...args) => globalThis.fetch(...args),
  onResult = () => {}, delay = 400, jump = null}) {
  let route = null, routeKey = null, controller = null, timer = null, serial = 0;

  function node(tag, text, className, parent) {
    const element = doc.createElement(tag);
    if (text != null) element.textContent = String(text);
    if (className) element.className = className;
    parent?.append(element);
    return element;
  }

  function card(title, value, lines = []) {
    const element = node("article", null, "prediction-card", root);
    node("h3", title, "", element);
    if (value != null) node("p", value, "prediction-value", element);
    for (const line of lines) node("p", line, "", element);
    return element;
  }

  // 「看跑步預測」只在有預測結果時出現。
  const offerJump = shown => { if (jump) jump.hidden = !shown; };

  function message(text, retry = false) {
    offerJump(false);
    root.replaceChildren();
    root.hidden = false;
    node("h2", "跑步預測", "", root);
    node("p", text, "prediction-message", root);
    if (retry) {
      const button = node("button", "重試", "", root);
      button.type = "button";
      button.addEventListener("click", () => void compute());
    }
  }

  function cancel() {
    clearTimeout(timer);
    controller?.abort();
    controller = null;
    serial++;
  }

  function clear() {
    cancel();
    route = routeKey = null;
    offerJump(false);
    root.replaceChildren();
    root.hidden = true;
  }

  function chart(parent, title, unit, hours, read, bestAt, scale) {
    const values = hours.map(read);
    const figure = node("figure", null, "prediction-chart", parent);
    node("figcaption", title + "（" + unit + "）", "", figure);
    const bars = node("div", null, "prediction-bars", figure);
    bars.setAttribute("role", "img");
    bars.setAttribute("aria-label", title + "（" + unit + "）：" + hours.map((hour, i) =>
      clock.format(new Date(hour.at)) + " " + (values[i] ?? "資料不足")).join("，"));
    const [low, high] = scale(values.filter(value => value != null));
    hours.forEach((hour, i) => {
      const column = node("div", null, hour.at === bestAt ? "prediction-column best" : "prediction-column", bars);
      node("span", values[i] == null ? "—" : Math.round(values[i] * 10) / 10, "", column);
      const track = node("div", null, "prediction-track", column);
      const bar = node("i", null, "", track);
      const share = values[i] == null ? 0 : (values[i] - low) / (high - low || 1);
      bar.style.height = Math.round(Math.max(0, Math.min(1, share)) * 100) + "%";
      node("small", clock.format(new Date(hour.at)).slice(0, 2) + " 時", "", column);
    });
  }

  function bestStartCard(data) {
    const best = data.best_start;
    if (!best) return void card("最佳出發時段", null, ["天氣資料不足"]);
    const value = best.best_at ? best.day + " " + clock.format(new Date(best.best_at)) : "這段時間不建議戶外跑步";
    const element = card("最佳出發時段", value, best.best_at ? [] : ["比較範圍：" + best.day]);
    const chosen = data.inputs.departure_at;
    if (best.best_at && chosen && best.best_at.slice(0, 13) !== chosen.slice(0, 13)) {
      node("p", "和你選的出發時間不同；這只是建議，不會自動更改。", "prediction-note", element);
    }
    const hours = pickHours(best.hours, best.best_at);
    if (!hours.length) return;
    chart(element, "氣溫", "°C", hours, hour => hour.temperature_c, best.best_at,
      values => values.length ? [Math.min(...values) - 4, Math.max(...values)] : [0, 1]);
    const percent = hours.every(hour => hour.rain_pct != null);
    chart(element, percent ? "降雨機率" : "雨量", percent ? "%" : "毫米", hours,
      hour => percent ? hour.rain_pct : hour.precipitation_mm, best.best_at,
      values => [0, percent ? 100 : Math.max(1, ...values)]);
    if (best.best_at) node("p", "加框的時段是建議時刻。", "prediction-note", element);
    const warnings = ["高溫", "可能下雨", "雷雨"].map(kind => {
      const times = hours.filter(hour => hour.warnings.includes(kind)).map(hour => clock.format(new Date(hour.at)));
      return times.length ? "⚠ " + kind + "：" + times.join("、") : "";
    }).filter(Boolean);
    for (const line of warnings) node("p", line, "prediction-warning", element);
  }

  function render(data, facilities) {
    root.replaceChildren();
    root.hidden = false;
    const heading = node("h2", "跑步預測", "", root);
    node("small", "估計值", "prediction-badge", heading);
    const inputs = data.inputs;
    node("p", "體重 " + inputs.weight_kg + " 公斤" + (data.assumed_weight ? "（預設值）" : "") +
      " ・ 配速每公里 " + paceText(inputs.pace_min_per_km) + (data.assumed_pace ? "（預設值）" : "") +
      " ・ 天氣來源：" + (data.weather_source || "資料不足"), "prediction-note", root);

    const energy = data.calories;
    card("消耗熱量", "約 " + energy.kcal + " 大卡", [energy.climb_kcal == null
      ? "平路 " + energy.flat_kcal + " 大卡，未計入爬升"
      : "平路 " + energy.flat_kcal + " ＋ 爬升 " + energy.climb_kcal + " 大卡"]);

    const time = data.duration;
    card("完成時間", durationText(time.seconds), [
      "預計 " + clock.format(new Date(time.finish_at)) + " 跑完",
      time.climb_s == null ? "未計入爬升" : "爬升多花約 " + time.climb_s + " 秒",
    ]);

    const level = data.difficulty;
    card("路線難度", level.level, [
      ...Object.entries(CRITERIA).map(([key, name]) => name + "：" + (level.criteria[key] ?? "資料不足")),
      ...(level.missing.length ? [level.missing.map(key => CRITERIA[key]).join("、") + "資料不足，未列入整體難度"] : []),
    ]);

    const water = data.hydration;
    const shops = facilities?.shops;
    const shopLine = "沿線便利商店：" + (Number.isFinite(shops) ? shops + " 家" : "資料不足");
    if (!water) card("補水量", null, ["天氣資料不足", shopLine]);
    else card("補水量", "約 " + water.total_ml + " 毫升", [
      "跑前 " + water.before_ml + " 毫升",
      "途中" + (water.during_ml ? " " + water.during_ml + " 毫升" : "口渴再喝"),
      "跑後 " + water.after_ml + " 毫升",
      shopLine, "依口渴調整，不要硬喝。",
    ]);

    bestStartCard(data);
    offerJump(true);
  }

  async function compute() {
    cancel();
    if (!route) return;
    const body = parseWeight(weight.value), speed = parsePace(pace.value);
    weightError.textContent = body.error;
    paceError.textContent = speed.error;
    if (body.error || speed.error) return message("請修正欄位後再計算。");
    const [lon, lat] = route.geojson?.coordinates?.[0] ?? [];
    if (![lat, lon, route.distance_km].every(Number.isFinite)) return message("路線資料不足，無法預測。");
    const current = serial, signal = (controller = new AbortController()).signal;
    const facilities = route.facilities;
    message("計算中…");
    try {
      const response = await request("/api/v1/run-predictions", {
        method: "POST", credentials: "same-origin", headers: {"Content-Type": "application/json"}, signal,
        body: JSON.stringify({lat, lon, distance_km: route.distance_km,
          ascent_m: route.terrain?.ascent_m ?? null, weight_kg: body.value,
          pace_min_per_km: speed.value, departure_at: departure() || null}),
      });
      const result = await response.json();
      if (current !== serial) return;
      if (!response.ok || !result?.data) throw new Error("prediction failed");
      render(result.data, facilities);
      onResult({kcal: result.data.calories.kcal, distance_km: route.distance_km});
    } catch {
      if (current === serial) message("預測暫時無法使用", true);
    }
  }

  return {
    clear,
    // key 相同代表主頁重送同一條路線，只算一次。
    show(next, key = null) {
      if (key !== null && key === routeKey) return Promise.resolve();
      route = next;
      routeKey = key;
      return compute();
    },
    // 欄位或出發時間改變：先丟掉進行中的舊請求，稍後再算一次，不重新規劃路線。
    refresh() {
      if (!route) {
        weightError.textContent = parseWeight(weight.value).error;
        paceError.textContent = parsePace(pace.value).error;
        return;
      }
      cancel();
      timer = setTimeout(() => void compute(), delay);
    },
  };
}
