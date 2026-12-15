export async function query(path, params, signal) {
  const search = new URLSearchParams(params);
  const response = await fetch(`/api/v1/${path}?${search}`, { signal });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "查詢失敗，請重試。");
  return result.data;
}

// Resolve on-device so browser coordinates do not appear in request URLs or logs.
export function locate(areas, position, now = Date.now()) {
  const { latitude, longitude, accuracy } = position.coords;
  const age = now - position.timestamp;
  if (!(age >= -30000 && age <= 300000 && accuracy > 0 && accuracy <= 150)) {
    throw new Error("定位已過期或精度不足，請重試或手動選區。");
  }
  const area = areas.find(({ bounds: [west, south, east, north] }) =>
    west <= longitude && longitude < east && south <= latitude && latitude < north
  );
  if (!area) throw new Error("目前位置超出興大周邊範圍，請手動選區。");
  return area;
}

export function mealPreview(route, occasion = "before_run") {
  if (!["before_run", "after_run"].includes(occasion)) throw new Error("無效的用餐時機");
  return { distance_km: route.distance_km, occasion };
}
