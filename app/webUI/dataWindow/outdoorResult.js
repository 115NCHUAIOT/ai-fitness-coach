(() => {
const panel = document.getElementById("fitness-panel");
const outdoorsTab = document.querySelector('[data-panel-tab="outdoors"]');
const resultBox = document.getElementById("fitness-outdoor-result");

function appendText(tag, text, parent = resultBox) {
  const node = document.createElement(tag);
  node.textContent = String(text);
  parent.append(node);
  return node;
}

function render(detail) {
  resultBox.hidden = false;
  if (!detail.append) resultBox.replaceChildren();
  const data = detail.data || {};
  const weather = data.weather || data;
  if (detail.error) {
    appendText("h3", "戶外資料暫時無法取得");
    appendText("p", detail.error);
    appendText("p", `時間：${new Date().toLocaleString()}`);
    return;
  }
  if (detail.kind === "get_current_weather") {
    appendText("h3", "目前天氣");
    appendText("p", `${weather.condition || "狀況未提供"} · ${weather.temperature_c ?? "未提供"} °C · 降水 ${weather.precipitation_mm ?? "未提供"} mm`);
    appendText("p", `來源：${weather.source || "未提供"} · 有效時間：${weather.valid_at || "未提供"}`);
    return;
  }
  if (detail.kind === "plan_running_route") {
    appendText("h3", "慢跑路線結果");
    appendText("p", `目標 ${data.target_km ?? "未提供"} km · 路線 ${data.distance_km ?? "未提供"} km · 路型 ${data.layout || "未提供"} · 候選 ${data.candidate_count ?? "未提供"}`);
    appendText("p", `路線來源：${data.source || "未提供"} · 天氣來源：${weather.source || "未提供"} · ${weather.condition || "天氣未提供"} · ${weather.temperature_c ?? "未提供"} °C · ${weather.valid_at || "時間未提供"}`);
    return;
  }
  appendText("h3", "附近設施");
  const places = Array.isArray(data.places) ? data.places : [];
  appendText("p", places.length ? `找到 ${places.length} 項設施（搜尋半徑 ${data.radius_m ?? "未提供"} 公尺）。` : "目前範圍內沒有找到設施。");
  appendText("p", `來源：${data.source || "未提供"} · 更新：${new Date().toLocaleString()}`);
  if (places.length) {
    const list = document.createElement("ul");
    for (const place of places.slice(0, 12)) {
      const item = document.createElement("li");
      item.textContent = `${place.name || "未命名設施"} · ${place.kind || "類型未提供"} · ${place.distance ?? "距離未提供"} 公尺`;
      list.append(item);
    }
    resultBox.append(list);
  }
}

window.addEventListener("fitness-domain-result", (event) => {
  const detail = event.detail || {};
  const currentIntents = window.fitnessCurrentIntentPanels || [];
  if (detail.view !== "outdoors" || !currentIntents.includes("outdoors")) return;
  panel.open = true;
  outdoorsTab.click();
  render(detail);
});
})();
