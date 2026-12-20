for (const [id, port, path] of [["fitness-food", "8002", "/food.html"], ["fitness-nutrition", "8000", "/docs"]]) {
  const url = new URL(window.location.href);
  url.port = port;
  url.pathname = path;
  url.search = "";
  url.hash = "";
  document.getElementById(id).href = url.href;
}

// Completed user messages control the data view; manual controls remain available.
const panel = document.querySelector(".fitness-panel");
const mapToggle = document.getElementById("fitness-map-toggle");
const mapContainer = document.getElementById("fitness-map");
const mapFrame = mapContainer.querySelector("iframe");
mapFrame.addEventListener("load", () => {
  // Scroll only inside the embedded page, leaving the coach screen in place.
  try {
    const view = mapFrame.contentWindow;
    const map = mapFrame.contentDocument?.getElementById("map");
    if (view && map && view.location.hash === "#map") {
      view.scrollTo(0, map.getBoundingClientRect().top + view.scrollY);
    }
  } catch {
    // A navigated cross-origin frame cannot be controlled by the parent.
  }
});
function setMapExpanded(expanded) {
  mapToggle.setAttribute("aria-expanded", String(expanded));
  mapContainer.hidden = !expanded;
  if (expanded && !mapFrame.getAttribute("src")) mapFrame.src = "/map.html#map";
}
mapToggle.addEventListener("click", () => {
  setMapExpanded(mapToggle.getAttribute("aria-expanded") !== "true");
});
window.addEventListener("fitness-conversation-text", (event) => {
  const text = event.detail?.text || "";
  const map = /地圖|地图|慢跑|跑步|走路|散步|步行|附近|天氣|天气|路線|路线|距離|距离|運動|运动/.test(text);
  const food = /食物|飲食|饮食|吃|餐|熱量|热量|卡路里|營養|营养|蛋白質|蛋白质/.test(text);
  panel.open = map || food;
  setMapExpanded(map);
});

// Ask once on page load; the browser controls permission and retains the choice.
const locationStatus = document.getElementById("fitness-location-status");
const locationRetry = document.getElementById("fitness-location-retry");
function requestLocation() {
  if (!window.isSecureContext || !navigator.geolocation) {
    locationStatus.textContent = "定位需使用 HTTPS";
    locationRetry.hidden = true;
    return;
  }
  locationStatus.textContent = "正在要求定位";
  locationRetry.hidden = true;
  navigator.geolocation.getCurrentPosition(
    () => { locationStatus.textContent = "定位成功"; },
    (error) => {
      locationStatus.textContent = error.code === 1 ? "定位未獲允許，請檢查瀏覽器設定" : "定位失敗，請重試";
      locationRetry.hidden = false;
    },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
  );
}
locationRetry.addEventListener("click", requestLocation);
requestLocation();
