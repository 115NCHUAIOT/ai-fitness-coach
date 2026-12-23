// Adapter for the current PACE page. New UIs can import createRunningMap directly.
import { outline } from "./outline.js";
import { setupFacilities } from "./facilities.js?v=run-gps1";
import { createRunningMap } from "../modules/runningMap.js?v=gps-follow2";

const canvas = document.querySelector("#map");
const fallback = document.querySelector("#outline");
const status = document.querySelector("#map-status");
const fit = document.querySelector("#fit");
const pick = document.querySelector("#pick");
const confirmPin = document.querySelector("#confirm-pin");
const pinStatus = document.querySelector("#pin-status");
let map, currentRoute, facilities, savedPin, picking = false;

function endPicking() {
  picking = false;
  canvas.classList.remove("picking");
  pick.textContent = "地圖選點";
  confirmPin.hidden = true;
}

export function clearPin() {
  endPicking();
  map?.clearPin();
  savedPin = null;
  pinStatus.textContent = "";
}

pick.onclick = () => {
  if (!map) return;
  if (picking) {
    endPicking();
    map.clearPin();
    if (savedPin) map.setPin(savedPin);
    pinStatus.textContent = savedPin ? "已保留自訂出發點。" : "";
    return;
  }
  picking = true;
  pick.textContent = "取消選點";
  canvas.classList.add("picking");
  map.setPin(savedPin || map.getCenter(), {draggable:true});
  confirmPin.hidden = false;
  pinStatus.textContent = "點選地圖或拖曳橘點，再按「設為出發點」。";
};

confirmPin.onclick = () => {
  savedPin = map?.getPin();
  if (!savedPin) return;
  endPicking();
  map.setPin(savedPin);
  document.dispatchEvent(new CustomEvent("pace:pin-confirmed", {detail:savedPin}));
};

export function showDevice(point, accuracy, center) {
  if (!map || !fallback.hidden) return;
  map.updatePosition(point ? {coords:{latitude:point[0], longitude:point[1], accuracy}} : null,
    {center:picking ? false : center});
}

function showOutline() {
  facilities?.clear();
  document.getElementById("facilities").hidden = true;
  pick.disabled = true;
  endPicking();
  fallback.replaceChildren(...(currentRoute ? [outline(currentRoute)] : []));
  fallback.hidden = false;
  canvas.hidden = fit.hidden = true;
  status.textContent = currentRoute ? "底圖無法載入，僅顯示路線輪廓。圓點為起點。" : "底圖無法載入，請重新載入頁面後選取出發點。";
}

export function initializeMap(center, url, zoom = 16) {
  if (!window.L || !url || !fallback.hidden) return showOutline();
  if (!map) {
    map = createRunningMap({container:canvas, leaflet:window.L, tileUrl:url, center, zoom,
      onTileStatus(state) {
        if (state === "unavailable") showOutline();
        else status.textContent = state === "partial" ? "部分圖磚無法載入" : "";
      }});
    map.onClick(point => { if (picking) map.setPin(point, {draggable:true}); });
    pick.disabled = false;
    facilities = setupFacilities(map, canvas);
    fit.onclick = () => map.fitRoute();
  }
  facilities.clear();
  currentRoute = null;
  map.clearRoute();
  fit.hidden = true;
  map.setView(center, zoom);
}

export function showRouteFacilities(places, source) {
  if (map && fallback.hidden && places) facilities?.loadRoutePlaces(places, source);
}

export function drawMap(route, url) {
  if (!map && fallback.hidden) initializeMap(route.geojson.coordinates[0].slice().reverse(), url);
  currentRoute = route;
  if (!map || !fallback.hidden) return showOutline();
  fit.hidden = false;
  map.drawRoute(route);
}

export function drawGpsTrack(segments, fit = false, gaps = []) {
  if (map && fallback.hidden) map.drawTrack(segments, {fit, gaps});
}

// Selected facilities are presentation-only destinations, not route starting pins.
export function showRunningDestination(place) {
  if (!map || !fallback.hidden || !place) return;
  map.showFacilities([place]);
  map.focusFacility(0);
}
