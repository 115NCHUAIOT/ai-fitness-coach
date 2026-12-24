import { createRunningMap, facilityIcon, query, searchNearby } from "./outdoors.js?v=gps-follow2";
import { outline } from "../pages/outline.js";

// A lazy, independent map for a saved plan. It never calls the route planner.
class RoutePreview extends HTMLElement {
  connectedCallback() {
    if (this.observer) return;
    this.innerHTML = `
      <div class="route-preview-tools">
        <button type="button" data-fit>顯示完整路線</button>
        <button type="button" data-along>沿途設施</button>
        <button type="button" data-nearby>搜尋附近設施</button>
      </div>
      <div class="route-preview-map" role="region" aria-label="互動式慢跑路線地圖" hidden></div>
      <div class="route-preview-outline"></div>
      <small class="route-preview-status" role="status"></small>
      <div class="route-preview-legend"></div>
      <small class="route-preview-facilities" role="status"></small>`;
    this.canvas = this.querySelector(".route-preview-map");
    this.fallback = this.querySelector(".route-preview-outline");
    const svg = outline(this.plan);
    svg.classList.add("trace");
    this.fallback.append(svg);
    this.status = this.querySelector(".route-preview-status");
    this.facilities = this.querySelector(".route-preview-facilities");
    this.fit = this.querySelector("[data-fit]");
    this.along = this.querySelector("[data-along]");
    this.nearby = this.querySelector("[data-nearby]");
    const legend = this.querySelector(".route-preview-legend");
    for (const [kind, label] of [["wc", "公廁"], ["shop", "便利商店"]]) {
      const item = document.createElement("span");
      item.className = kind;
      item.append(facilityIcon(document, kind), label);
      legend.append(item);
    }
    this.fit.onclick = () => this.map?.fitRoute();
    this.along.onclick = () => {
      this.search?.abort();
      this.nearby.disabled = false;
      this.showAlongRoute();
    };
    this.nearby.onclick = () => this.findNearby();
    this.release();
    this.details = [];
    for (let ancestor = this.parentElement; ancestor; ancestor = ancestor.parentElement) {
      if (ancestor instanceof HTMLDetailsElement) this.details.push(ancestor);
    }
    this.updateVisibility = () => {
      if (this.details.some(detail => !detail.open) || this.closest("[hidden]") || !this.clientWidth) {
        this.release();
      } else {
        this.mount();
      }
    };
    for (const detail of this.details) detail.addEventListener("toggle", this.updateVisibility);
    this.observer = new ResizeObserver(this.updateVisibility);
    this.observer.observe(this);
  }

  async mount() {
    if (this.controller) return;
    const controller = this.controller = new AbortController();
    this.status.textContent = "正在載入詳細地圖…";
    try {
      if (!window.L) throw new Error("Leaflet unavailable");
      const {tile_url} = await query("areas", {}, controller.signal);
      if (controller.signal.aborted) return;
      this.canvas.hidden = false;
      this.fallback.hidden = true;
      this.map = createRunningMap({
        container:this.canvas, leaflet:window.L, tileUrl:tile_url,
        center:this.plan.geojson.coordinates[0].slice().reverse(),
        onTileStatus: state => {
          if (controller.signal.aborted) return;
          this.status.textContent = state === "unavailable"
            ? "底圖暫時無法載入，仍顯示路線及設施標記。"
            : state === "partial" ? "部分底圖無法載入。" : "";
        },
      });
      this.map.drawRoute(this.plan);
      this.fit.disabled = this.along.disabled = this.nearby.disabled = false;
      this.showAlongRoute();
    } catch {
      if (controller.signal.aborted) return;
      this.map?.destroy();
      this.map = null;
      this.canvas.hidden = true;
      this.fallback.hidden = false;
      this.status.textContent = "詳細地圖無法載入，已顯示路線輪廓。";
    }
  }

  showAlongRoute() {
    if (!this.map) return;
    const data = this.plan.facilities;
    this.map.showFacilities(data?.places || [], {alongRoute:true, source:data?.source || ""});
    this.facilities.textContent = data
      ? `沿途 ${data.corridor_m} 公尺內 · 公廁 ${data.toilets} 處、${data.shops === null ? "便利商店資料不足" : `便利商店 ${data.shops} 處`}${data.source ? " · " + data.source : ""}`
      : "沿途設施資料未取得，可搜尋目前地圖附近。";
  }

  async findNearby() {
    if (!this.map || this.nearby.disabled) return;
    this.search?.abort();
    const controller = this.search = new AbortController();
    this.nearby.disabled = true;
    this.facilities.textContent = "正在搜尋附近設施…";
    const {lat,lng} = this.map.getCenter();
    try {
      const {places,source} = await searchNearby(lat, lng, {signal:controller.signal});
      if (controller.signal.aborted) return;
      this.map.showFacilities(places, {source});
      this.facilities.textContent = `地圖中心 1 公里內共 ${places.length} 處設施 · ${source || "OpenStreetMap / Overpass"}`;
    } catch {
      if (!controller.signal.aborted) this.facilities.textContent = "設施搜尋失敗，請稍後再試。";
    } finally {
      if (!controller.signal.aborted) this.nearby.disabled = false;
    }
  }

  release() {
    this.controller?.abort();
    this.controller = null;
    this.search?.abort();
    this.search = null;
    this.map?.destroy();
    this.map = null;
    this.canvas.hidden = true;
    this.fallback.hidden = false;
    this.fit.disabled = this.along.disabled = this.nearby.disabled = true;
    this.status.textContent = this.facilities.textContent = "";
  }

  disconnectedCallback() {
    this.observer?.disconnect();
    this.observer = null;
    for (const detail of this.details) detail.removeEventListener("toggle", this.updateVisibility);
    this.release();
  }
}

customElements.define("pace-route-preview", RoutePreview);

export function createRoutePreview(plan) {
  const preview = document.createElement("pace-route-preview");
  preview.plan = plan;
  return preview;
}
