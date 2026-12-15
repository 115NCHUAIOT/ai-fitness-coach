const SVG = "http://www.w3.org/2000/svg";
const copyright = '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>';

// Render the actual seed as a thumbnail or a north-up fallback when tiles fail.
export function outline(route) {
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

function showOutline() {
  fallback.replaceChildren(outline(currentRoute));
  fallback.hidden = false;
  canvas.hidden = fit.hidden = true;
  status.textContent = "底圖無法載入，僅顯示路線輪廓。圓點為起點。";
}

function resetView() {
  map.invalidateSize();
  map.fitBounds(bounds, {padding: [40, 48], maxZoom: 18, animate: false});
}

export function drawMap(route, url) {
  currentRoute = route;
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
    layer = L.layerGroup().addTo(map);
    fit.onclick = resetView;
    new ResizeObserver(() => { if (bounds && !canvas.hidden) resetView(); }).observe(canvas);
  }
  layer.clearLayers();
  const points = route.geojson.coordinates.map(([lon, lat]) => [lat, lon]);
  bounds = L.latLngBounds(points);
  resetView();
  L.polyline(points, {color: "#fff", weight: 10, interactive: false}).addTo(layer);
  L.polyline(points, {color: "#007650", weight: 6, interactive: false}).addTo(layer);
  L.circleMarker(points[0], {radius: 8, color: "#fff", weight: 3, fillColor: "#174736", fillOpacity: 1})
    .addTo(layer).bindTooltip("起終點", {permanent: true, direction: "top", offset: [0, -8]});
  if (route.kind === "out_and_back") {
    L.circleMarker(points[Math.floor(points.length / 2)], {radius: 6, color: "#fff", weight: 2,
      fillColor: "#d15a24", fillOpacity: 1}).addTo(layer).bindTooltip("折返點");
  }
}
