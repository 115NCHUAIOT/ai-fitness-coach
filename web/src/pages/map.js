const SVG = "http://www.w3.org/2000/svg";
const copyright = '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>';

// Render the planned route as a north-up fallback when tiles fail.
function outline(route) {
  const coords = route.geojson.coordinates;
  const scale = Math.cos(coords[0][1] * Math.PI / 180);
  const xs = coords.map(([x]) => x * scale);
  const ys = coords.map(([, y]) => -y);
  const left = Math.min(...xs), top = Math.min(...ys);
  const width = Math.max(...xs) - left, height = Math.max(...ys) - top;
  const factor = 90 / Math.max(width, height);
  const points = xs.map((x, i) => [50 + (x - left - width / 2) * factor,
                                  50 + (ys[i] - top - height / 2) * factor]);
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "polyline");
  path.setAttribute("points", points.join(" "));
  const start = document.createElementNS(SVG, "circle");
  start.setAttribute("cx", points[0][0]);
  start.setAttribute("cy", points[0][1]);
  start.setAttribute("r", "8");
  svg.append(path, start);
  return svg;
}

const canvas = document.querySelector("#map");
const fallback = document.querySelector("#outline");
const status = document.querySelector("#map-status");
const fit = document.querySelector("#fit");
let map, layer, bounds, currentRoute;

let pin, device, accuracyCircle, picking = false;
const pick = document.querySelector("#pick");
const confirmPin = document.querySelector("#confirm-pin");
const pinStatus = document.querySelector("#pin-status");

function endPicking() {
  picking = false;
  canvas.classList.remove("picking");
  pick.textContent = "地圖選點";
  confirmPin.hidden = true;
}

let savedPin;
export function clearPin() {
  endPicking();
  pin?.remove();
  pin = savedPin = null;
  pinStatus.textContent = "";
}

function placePin(point) {
  pin?.remove();
  const icon = window.L.divIcon({className: "pin-icon", iconSize: [18,18], iconAnchor: [9,9]});
  pin = window.L.marker(point, {icon, draggable: picking, title: "自訂出發點"}).addTo(map);
  pin.bindTooltip(picking ? "拖曳調整位置" : "自訂出發點");
}

pick.onclick = () => {
  if (picking) {
    endPicking();
    pin?.remove();
    if (savedPin) placePin(savedPin);
    pinStatus.textContent = savedPin ? "已保留自訂出發點。" : "";
    return;
  }
  picking = true;
  pick.textContent = "取消選點";
  canvas.classList.add("picking");
  placePin(savedPin || map.getCenter());
  confirmPin.hidden = false;
  pinStatus.textContent = "點選地圖或拖曳橘點，再按「設為出發點」。";
};

confirmPin.onclick = () => {
  savedPin = pin.getLatLng();
  endPicking();
  placePin(savedPin);
  document.dispatchEvent(new CustomEvent("pace:pin-confirmed", {detail: savedPin}));
};

export function showDevice(point, accuracy, center) {
  device?.remove();
  accuracyCircle?.remove();
  if (!point || !map || !fallback.hidden) return;
  const L = window.L;
  accuracyCircle = L.circle(point, {radius: accuracy, color:"#3174be", weight:1, interactive:false}).addTo(map);
  device = L.circleMarker(point, {radius:7, fillOpacity:1, color:"white", fillColor:"#1266be"})
    .addTo(map).bindTooltip("裝置位置");
  if (center && !picking) map.panTo(point, {animate:false});
}

function showOutline() {
  pick.disabled = true;
  endPicking();
  fallback.replaceChildren(...(currentRoute ? [outline(currentRoute)] : []));
  fallback.hidden = false;
  canvas.hidden = fit.hidden = true;
  status.textContent = currentRoute ? "底圖無法載入，僅顯示路線輪廓。圓點為起點。" : "底圖無法載入，請重新載入頁面後選取出發點。";
}

function resetView() {
  map.invalidateSize();
  map.fitBounds(bounds, {padding: [40, 48], maxZoom: 18, animate: false});
}

export function initializeMap(center, url) {
  const L = window.L;
  if (!L || !url || !fallback.hidden) return showOutline();
  if (!map) {
    map = L.map(canvas, {scrollWheelZoom: false, zoomSnap: 0.25, zoomControl: false});
    L.control.zoom({position: "bottomright"}).addTo(map);
    L.control.scale({imperial: false, maxWidth: 80}).addTo(map);
    const geoapify = url.startsWith("https://maps.geoapify.com/");
    const attribution = geoapify ? '<a href="https://www.geoapify.com/">© Geoapify</a> | ' + copyright : copyright;
    const tiles = L.tileLayer(url, {attribution, maxZoom: 19});
    let good = 0, bad = 0;
    tiles.on("loading", () => { good = bad = 0; });
    tiles.on("tileload", () => good++);
    tiles.on("tileerror", () => bad++);
    tiles.on("load", () => {
      if (bad && !good) showOutline();
      else status.textContent = bad ? "部分圖磚無法載入" : "";
    });
    tiles.addTo(map);
    map.on("click", event => { if (picking) placePin(event.latlng); });
    pick.disabled = false;
    layer = L.layerGroup().addTo(map);
    fit.onclick = resetView;
    new ResizeObserver(() => { if (!canvas.hidden) map.invalidateSize(); }).observe(canvas);
  }
  currentRoute = null;
  bounds = null;
  layer.clearLayers();
  fit.hidden = true;
  map.setView(center, 16, {animate: false});
}

export function drawMap(route, url) {
  if (!map && fallback.hidden) initializeMap(route.geojson.coordinates[0].slice().reverse(), url);
  currentRoute = route;
  if (!map || !fallback.hidden) return showOutline();
  const L = window.L;
  layer.clearLayers();
  fit.hidden = false;
  const points = route.geojson.coordinates.map(([lon, lat]) => [lat, lon]);
  bounds = L.latLngBounds(points);
  resetView();
  if (savedPin || (device && map.hasLayer(device))) {
    const origin = savedPin || device.getLatLng();
    if (!map.getBounds().contains(origin)) map.panTo(origin, {animate:false});
  }
  L.polyline(points, {color: "#fff", weight: 10, interactive: false}).addTo(layer);
  L.polyline(points, {color: "#007650", weight: 6, interactive: false}).addTo(layer);
  L.circleMarker(points[0], {radius: 8, color: "#fff", weight: 3, fillColor: "#174736", fillOpacity: 1})
    .addTo(layer).bindTooltip("起終點", {permanent: true, direction: "top", offset: [0, -8]});
  if (route.kind === "out_and_back") {
    L.circleMarker(points[Math.floor(points.length / 2)], {radius: 6, color: "#fff", weight: 2,
      fillColor: "#d15a24", fillOpacity: 1}).addTo(layer).bindTooltip("折返點");
  }
}
