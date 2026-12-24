export async function query(path, params, signal) {
  const search = new URLSearchParams(params);
  const response = await fetch(`/api/v1/${path}?${search}`, { signal });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "查詢失敗，請重試。");
  return result.data;
}

// Route preview through the Agent; returns the documented plan with GeoJSON.
export async function planRoute({latitude, longitude, distanceKm, departureAt = null, preference = null}, {signal} = {}) {
  const response = await fetch("/api/v1/coach/run-plans/preview", {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    signal,
    body:JSON.stringify({lat:latitude, lon:longitude, distance_km:distanceKm, departure_at:departureAt,
      ...(preference ? {preference} : {})}),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || result.detail || "規劃失敗，請重試。");
  return result.data;
}

export async function weatherAtPosition({latitude, longitude, departureAt = null}, {signal} = {}) {
  const response = await fetch("/api/v1/weather/" + (departureAt ? "forecast" : "current"), {
    method:"POST", headers:{"Content-Type":"application/json"}, signal,
    body:JSON.stringify({lat:latitude, lon:longitude, ...(departureAt ? {departure_at:departureAt} : {})}),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "無法取得出發地天氣");
  return result.data;
}

export async function routeCandidates({latitude, longitude, distanceKm, strategy}, {signal} = {}) {
  const response = await fetch("/api/v1/routes/plan", {
    method:"POST", headers:{"Content-Type":"application/json"}, signal,
    body:JSON.stringify({lat:latitude, lon:longitude, distance_km:distanceKm, strategy}),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "無法規劃路線");
  return result.data;
}

// Resolve on-device so browser coordinates do not appear in request URLs or logs.
export function areaAt(areas, latitude, longitude) {
  return areas.find(({bounds: [west, south, east, north]}) =>
    west <= longitude && longitude < east && south <= latitude && latitude < north);
}

export function locate(areas, position, now = Date.now()) {
  const { latitude, longitude, accuracy } = position.coords;
  const age = now - position.timestamp;
  if (!(age >= -30000 && age <= 300000)) throw new Error("定位時間已失效，請重試。");
  if (!(accuracy > 0 && accuracy <= 150)) {
    throw new Error("定位誤差約 " + Math.round(accuracy) + " 公尺，自動選區需要 150 公尺以內。可用地圖選點。");
  }
  const area = areaAt(areas, latitude, longitude);
  if (!area) throw new Error("目前位置超出興大周邊範圍，請手動選區。");
  return area;
}

export function mealPreview(route, occasion = "before_run") {
  if (!["before_run", "after_run"].includes(occasion)) throw new Error("無效的用餐時機");
  return { distance_km: route.distance_km, occasion };
}
