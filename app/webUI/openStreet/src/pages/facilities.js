import { inCampusArea, searchNearby, facilityIcon, facilityTitle } from "../modules/outdoors.js?v=run-gps1";

export function setupFacilities(map, canvas) {
  const controls = document.getElementById("facilities");
  const filters = [...controls.querySelectorAll("input")];
  const iconFor = kind => facilityIcon(document, kind);
  for (const filter of filters) filter.after(iconFor(filter.value));
  const find = document.getElementById("find-facilities");
  const reset = document.getElementById("clear-facilities");
  const status = document.getElementById("facility-status");
  const list = document.getElementById("facility-list");
  let result, pending;
  controls.hidden = false;
  map.onMove(() => {
    find.textContent = inCampusArea(map.getCenter()) ? "搜尋此區" : "線上搜尋此區";
  });

  function clear() {
    pending?.abort();
    pending = result = null;
    map.clearFacilities();
    list.replaceChildren();
    list.hidden = reset.hidden = true;
    status.textContent = "";
    find.disabled = !filters.some(input => input.checked);
  }

  function display() {
    const selected = filters.filter(input => input.checked).map(input => input.value);
    find.disabled = !!pending || !selected.length;
    if (!result) return;
    list.replaceChildren();
    const places = result.places.filter(place => selected.includes(place.kind));
    list.hidden = !places.length;
    const message = places.length ? `找到 ${places.length} 處，依距${result.alongRoute ? "路線" : "搜尋中心"}的直線距離排序。` : "此區查無符合的設施，試試移動地圖再搜尋。";
    status.textContent = selected.length ? message + (result.source || "") : "請選擇設施類別。";
    map.showFacilities(places, {alongRoute:result.alongRoute, source:result.source});
    for (const [index, place] of places.entries()) {
      const {kind, distance} = place;
      const title = facilityTitle(place);
      const meters = Math.round(distance) + " 公尺";
      const row = document.createElement("button");
      const range = document.createElement("span");
      range.textContent = meters;
      row.append(iconFor(kind), title, range);
      row.onclick = () => {
        map.focusFacility(index);
        canvas.scrollIntoView({block:"nearest"});
      };
      list.append(row);
    }
  }

  find.onclick = async () => {
    clear();
    reset.hidden = false;
    find.disabled = true;
    status.textContent = "搜尋附近設施中…";
    const request = pending = new AbortController();
    const timer = setTimeout(() => request.abort(), 30000);
    try {
      const {lat, lng} = map.getCenter();
      const data = await searchNearby(lat, lng, {signal:request.signal});
      if (request !== pending) return;
      result = data;
      display();
    } catch {
      if (request === pending) status.textContent = "設施查詢暫時無法使用，請稍後重試。";
    } finally {
      clearTimeout(timer);
      if (request === pending) {
        pending = null;
        find.disabled = !filters.some(input => input.checked);
      }
    }
  };
  reset.onclick = clear;
  filters.forEach(input => input.onchange = display);
  return {
    clear,
    loadRoutePlaces(places, source) {
      clear();
      result = {places, alongRoute:true, source: " 距規劃路線 150 公尺內。" + (source || "")};
      reset.hidden = false;
      display();
    },
    searchCampus() {
      if (inCampusArea(map.getCenter()) && !find.disabled) find.click();
    },
  };
}
