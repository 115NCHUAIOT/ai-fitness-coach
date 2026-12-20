export function inCampusArea(center) {
  return center.lat >= 24.114 && center.lat <= 24.126 &&
    center.lng >= 120.671 && center.lng <= 120.681;
}

// Use the same outdoor API as an Agent and keep coordinates out of URLs.
export async function searchNearby(latitude, longitude, {signal} = {}) {
  if (!Number.isFinite(latitude) || Math.abs(latitude) > 85 ||
      !Number.isFinite(longitude) || Math.abs(longitude) > 180) {
    throw new RangeError("無效的搜尋座標");
  }
  const response = await fetch("/api/v1/facilities/nearby", {
    method:"POST", headers:{"Content-Type":"application/json"}, signal,
    body:JSON.stringify({lat:latitude, lon:longitude}),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "無法載入附近設施圖資");
  return result.data;
}
