// A Leaflet map instance owned by the caller's container. No PACE page selectors.
const copyright = '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>';
const svgNS = "http://www.w3.org/2000/svg";

const facilityPaths = {
  wc: [
    ["circle", {cx:5.5, cy:4, r:2.3}], ["circle", {cx:18.5, cy:4, r:2.3}],
    ["path", {d:"M1.5 14V9a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v5H8v8H6v-7H5v7H3v-8zM16.5 7h4l3 10H21v5h-2v-5h-1v5h-2v-5h-2.5zM11.3 2h1.4v20h-1.4z"}],
  ],
  shop: [["path", {d:"M4 11v10h16V11M2 8l2-5h16l2 5a3.33 3.33 0 0 1-6.67 0 3.33 3.33 0 0 1-6.66 0A3.33 3.33 0 0 1 2 8ZM9 21v-7h6v7M8.67 8l.66-5m6 5-.66-5"}]],
};

export function facilityIcon(doc, kind) {
  const svg = doc.createElementNS(svgNS, "svg");
  const attributes = {class:kind, viewBox:"0 0 24 24", "aria-hidden":"true", width:"20", height:"20"};
  if (kind === "wc") attributes.fill = "currentColor";
  else Object.assign(attributes, {fill:"none", stroke:"currentColor", "stroke-width":"2", "stroke-linejoin":"round"});
  for (const [key, value] of Object.entries(attributes)) svg.setAttribute(key, value);
  for (const [tag, attrs] of facilityPaths[kind]) {
    const el = doc.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    svg.append(el);
  }
  return svg;
}

export function facilityTitle({kind, name}) {
  const label = kind === "wc" ? "公廁" : "便利商店";
  return name && name !== label ? label + " · " + name : label;
}

export function createRunningMap({container, leaflet: L, tileUrl, center, zoom = 16, onTileStatus = () => {}}) {
  if (!L || !tileUrl) throw new Error("無法建立地圖");
  const doc = container.ownerDocument;
  const map = L.map(container, {scrollWheelZoom:false, zoomSnap:0.25, zoomControl:false});
  L.control.zoom({position:"bottomright"}).addTo(map);
  L.control.scale({imperial:false, maxWidth:80}).addTo(map);
  const attribution = tileUrl.startsWith("https://maps.geoapify.com/")
    ? '<a href="https://www.geoapify.com/">© Geoapify</a> | ' + copyright : copyright;
  const tiles = L.tileLayer(tileUrl, {attribution, maxZoom:19});
  let good = 0, bad = 0, destroyed = false;
  tiles.on("loading", () => { good = bad = 0; });
  tiles.on("tileload", () => good++);
  tiles.on("tileerror", () => bad++);
  tiles.on("load", () => onTileStatus(bad && !good ? "unavailable" : bad ? "partial" : "ready"));
  tiles.addTo(map);
  const routeLayer = L.layerGroup().addTo(map);
  const facilityLayer = L.layerGroup().addTo(map);
  const gapLayer = L.layerGroup().addTo(map);
  const trackLayer = L.layerGroup().addTo(map);
  let bounds, pin, device, accuracyCircle;
  let trackPaths = [];
  let facilityMarkers = [];
  let facilityAttributions = [];
  const observer = new ResizeObserver(() => {
    if (!destroyed && !container.hidden) map.invalidateSize();
  });
  observer.observe(container);
  map.setView(center, zoom, {animate:false});

  function fitRoute() {
    if (!bounds) return;
    map.invalidateSize();
    map.fitBounds(bounds, {padding:[40,48], maxZoom:18, animate:false});
  }

  function clearRoute() {
    bounds = null;
    routeLayer.clearLayers();
  }

  function drawTrack(segments, {fit = false, gaps = []} = {}) {
    // Keep existing Leaflet paths instead of recreating every segment per GPS fix.
    const previous = trackPaths;
    trackPaths = [];
    const nonempty = segments.filter(segment => segment.length);
    nonempty.forEach((segment, index) => {
      const line = segment.length > 1;
      const layer = previous[index];
      if (line && layer instanceof L.Polyline) {
        layer.setLatLngs(segment);
        trackPaths.push(layer);
      } else if (!line && layer instanceof L.CircleMarker) {
        layer.setLatLng(segment[0]);
        trackPaths.push(layer);
      } else {
        if (layer) trackLayer.removeLayer(layer);
        const replacement = line
          ? L.polyline(segment, {className:"gps-track", color:"#773bcc", weight:5, opacity:0.9, interactive:false})
          : L.circleMarker(segment[0], {className:"gps-track", radius:4, color:"#773bcc", fillOpacity:1, interactive:false});
        trackPaths.push(replacement.addTo(trackLayer));
      }
    });
    for (const layer of previous.slice(nonempty.length)) trackLayer.removeLayer(layer);
    gapLayer.clearLayers();
    for (const gap of gaps) {
      if (gap.length === 2) L.polyline(gap, {className:"gps-gap", color:"#773bcc",
        weight:4, opacity:0.65, dashArray:"6 7", interactive:false}).addTo(gapLayer);
    }
    if (fit && nonempty.length) map.fitBounds(L.latLngBounds(segments.flat()), {padding:[30,30],maxZoom:18,animate:false});
  }

  function drawRoute(route) {
    clearRoute();
    const points = route.geojson.coordinates.map(([longitude, latitude]) => [latitude, longitude]);
    bounds = L.latLngBounds(points);
    fitRoute();
    const origin = pin?.getLatLng() || device?.getLatLng();
    if (origin && !map.getBounds().contains(origin)) map.panTo(origin, {animate:false});
    L.polyline(points, {color:"#fff", weight:10, interactive:false}).addTo(routeLayer);
    L.polyline(points, {className:"running-route", color:"#007650", weight:6, interactive:false}).addTo(routeLayer);
    L.circleMarker(points[0], {radius:8, color:"#fff", weight:3, fillColor:"#174736", fillOpacity:1})
      .addTo(routeLayer).bindTooltip("起終點", {permanent:true, direction:"top", offset:[0,-8]});
    if (route.kind === "out_and_back") {
      L.circleMarker(points[Math.floor(points.length / 2)], {radius:6, color:"#fff", weight:2,
        fillColor:"#d15a24", fillOpacity:1}).addTo(routeLayer).bindTooltip("折返點");
    }
  }

  function clearPosition() {
    device?.remove();
    accuracyCircle?.remove();
    device = accuracyCircle = null;
  }

  function updatePosition(position, {center = false} = {}) {
    if (!position) return clearPosition();
    const {latitude, longitude, accuracy} = position.coords;
    const point = [latitude, longitude];
    if (device) {
      device.setLatLng(point);
      accuracyCircle.setLatLng(point).setRadius(accuracy);
    } else {
      accuracyCircle = L.circle(point, {radius:accuracy, color:"#3174be", weight:1, interactive:false}).addTo(map);
      device = L.circleMarker(point, {className:"device-position", radius:7, fillOpacity:1, color:"white", fillColor:"#1266be"})
        .addTo(map).bindTooltip("裝置位置");
    }
    if (center === "follow") {
      const offset = map.latLngToContainerPoint(point).distanceTo(map.getSize().divideBy(2));
      if (offset > 8) map.panTo(point, {animate:false});
    } else if (center) {
      if (accuracy > 150) map.fitBounds(accuracyCircle.getBounds(), {padding:[14,14], maxZoom:16, animate:false});
      else map.setView(point, Math.max(16,map.getZoom()), {animate:false});
    }
  }

  function clearPin() {
    pin?.remove();
    pin = null;
  }

  function setPin(point, {draggable = false} = {}) {
    clearPin();
    const icon = L.divIcon({className:"pin-icon", iconSize:[18,18], iconAnchor:[9,9]});
    pin = L.marker(point, {icon, draggable, title:"自訂出發點"}).addTo(map);
    pin.bindTooltip(draggable ? "拖曳調整位置" : "自訂出發點");
  }

  function clearFacilities() {
    facilityLayer.clearLayers();
    facilityMarkers = [];
    for (const credit of facilityAttributions) map.attributionControl.removeAttribution(credit);
    facilityAttributions = [];
  }

  function showFacilities(places, {alongRoute = false, source = ""} = {}) {
    clearFacilities();
    for (const [name, credit] of [
      ["Geoapify", '<a href="https://www.geoapify.com/">© Geoapify</a>'],
      ["環境部環境管理署", '<a href="https://data.gov.tw/dataset/30794">環境部環境管理署</a>'],
      ["臺中市政府環境保護局", '<a href="https://data.gov.tw/dataset/84010">臺中市政府環境保護局</a>'],
    ]) {
      if (source.includes(name)) {
        map.attributionControl.addAttribution(credit);
        facilityAttributions.push(credit);
      }
    }
    for (const place of places) {
      const {point, kind, distance, hours, fee} = place;
      const title = facilityTitle(place);
      const icon = L.divIcon({className:"facility-marker " + kind, iconSize:[30,30], html:facilityIcon(doc, kind)});
      const marker = L.marker(point, {icon, title, zIndexOffset:-500}).addTo(facilityLayer);
      marker.getElement().setAttribute("aria-label", title);
      const popup = doc.createElement("div");
      popup.textContent = title + "｜距" + (alongRoute ? "路線 " : "搜尋中心 ") + Math.round(distance) + " 公尺";
      for (const text of [hours && "開放時間 " + hours, fee === "yes" && "需付費", "開放狀況以現場為準"]) {
        if (text) popup.append(doc.createElement("br"), text);
      }
      marker.bindPopup(popup);
      facilityMarkers.push(marker);
    }
  }

  function focusFacility(index) {
    const marker = facilityMarkers[index];
    if (!marker) return;
    map.setView(marker.getLatLng(), Math.max(17,map.getZoom()), {animate:false});
    marker.openPopup();
  }

  function subscribe(event, handler) {
    map.on(event, handler);
    return () => map.off(event, handler);
  }

  return {
    setView: (point, zoom = 16) => map.setView(point, zoom, {animate:false}),
    getCenter: () => map.getCenter().wrap(),
    getPin: () => pin?.getLatLng(),
    onClick: callback => subscribe("click", event => callback(event.latlng)),
    onMove: callback => subscribe("moveend", callback),
    clearRoute, drawRoute, fitRoute, drawTrack, updatePosition, clearPin, setPin,
    clearFacilities, showFacilities, focusFacility,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      observer.disconnect();
      map.remove();
    },
  };
}
