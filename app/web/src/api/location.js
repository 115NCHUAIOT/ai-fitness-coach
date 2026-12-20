// Only offer the Windows alternative on a local PACE session on the same PC.
export async function supportsLocalPosition() {
  if (!["localhost", "127.0.0.1"].includes(location.hostname)) return false;
  try {
    const response = await fetch("/api/device/location", { cache: "no-store" });
    return response.ok && (await response.json()).windows === true;
  } catch {
    return false;
  }
}

export async function windowsPosition(signal) {
  const response = await fetch("/api/device/location", {
    method: "POST",
    headers: { "X-PACE-Location": "once" },
    cache: "no-store",
    signal,
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.detail || "無法取得 Windows 定位。");
  const { latitude, longitude, accuracy, timestamp } = result;
  return { coords: { latitude, longitude, accuracy }, timestamp };
}

export function validFix({ coords, timestamp }) {
  const age = Date.now() - timestamp;
  return age >= -30000 && age <= 300000 &&
    Number.isFinite(coords.latitude) && Math.abs(coords.latitude) <= 85 &&
    Number.isFinite(coords.longitude) && Math.abs(coords.longitude) <= 180 &&
    Number.isFinite(coords.accuracy) && coords.accuracy > 0;
}

// Independent instance per consumer. A stopped/replaced request cannot deliver a late fix.
export function createLocationTracker({
  geolocation = globalThis.navigator?.geolocation,
  secure = globalThis.isSecureContext,
  windowsLookup = windowsPosition,
} = {}) {
  let generation = 0;
  let watch = null;
  let pending = null;

  function stopTracking() {
    generation++;
    pending?.abort();
    pending = null;
    if (watch !== null) geolocation.clearWatch(watch);
    watch = null;
  }

  function supported() {
    return Boolean(secure && geolocation);
  }

  function begin(onPosition, onError) {
    stopTracking();
    const id = generation;
    return {
      success: position => { if (id === generation) onPosition(position); },
      failure: error => { if (id === generation) onError(error); },
    };
  }

  function getOnce(onPosition, onError, {windows = false} = {}) {
    const {success, failure} = begin(onPosition, onError);
    if (windows) {
      const request = pending = new AbortController();
      return windowsLookup(request.signal).then(success, failure).finally(() => {
        if (pending === request) pending = null;
      });
    }
    if (!supported()) {
      failure(new Error("此瀏覽器環境無法定位。請使用 HTTPS 或地圖選點。"));
      return;
    }
    geolocation.getCurrentPosition(success, failure, {
      maximumAge:0, timeout:15000, enableHighAccuracy:true,
    });
  }

  function startTracking(onPosition, onError) {
    const {success, failure} = begin(onPosition, onError);
    if (!supported()) {
      failure(new Error("此瀏覽器環境無法定位。請使用 HTTPS 或地圖選點。"));
      return;
    }
    const id = generation;
    const handle = geolocation.watchPosition(success, failure, {
      maximumAge:0, timeout:15000, enableHighAccuracy:true,
    });
    if (id === generation) watch = handle;
    else geolocation.clearWatch(handle);
  }

  return {
    supported, getOnce, startTracking, stopTracking,
    get tracking() { return watch !== null; },
  };
}
