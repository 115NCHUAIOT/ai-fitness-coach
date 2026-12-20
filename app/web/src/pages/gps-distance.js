// Page adapter; measuring and filtering GPS fixes is handled in the reusable module.
import { createGpsDistanceTracker } from "../modules/gps-distance.js?v=gps-follow2";
import { validFix } from "../api/location.js?v=modules1";

export function setupGpsDistance({tracker, beforeStart, onPosition, onTrack, onActive}) {
  const measurement = createGpsDistanceTracker();
  const start = document.getElementById("gps-distance-start");
  const stop = document.getElementById("gps-distance-stop");
  const reset = document.getElementById("gps-distance-reset");
  const distance = document.getElementById("gps-distance-meters");
  const accuracy = document.getElementById("gps-distance-accuracy");
  const status = document.getElementById("gps-distance-status");
  let firstFix = true;

  function render(data, refreshTrack = false) {
    distance.textContent = Math.round(data.distance_m).toLocaleString("zh-TW");
    accuracy.textContent = data.accuracy_m === null ? "—" : Math.round(data.accuracy_m) + " m";
    start.disabled = data.active;
    start.textContent = data.points ? "繼續測距" : "開始測距";
    stop.disabled = !data.active;
    reset.disabled = data.active || !data.points;
    if (refreshTrack) onTrack(data.segments, false, data.gaps);
    onActive(data.active);
  }

  function stopMeasurement(message = "測距已停止，結果保留。") {
    if (!measurement.active) return;
    tracker.stopTracking();
    render(measurement.stop());
    status.textContent = message;
  }

  function startMeasurement() {
    if (!tracker.supported()) {
      status.textContent = "需要 HTTPS 與瀏覽器 GPS 定位權限。";
      return;
    }
    beforeStart();
    firstFix = true;
    render(measurement.start());
    status.textContent = "正在取得精準定位，請稍候再開始移動。";
    tracker.startTracking(fix => {
      if (!measurement.active) return;
      const update = measurement.append(fix);
      if (validFix(fix)) {
        onPosition(fix, firstFix ? true : "follow");
        firstFix = false;
      }
      render(update, update.accepted);
      const messages = {
        anchor: "定位已就緒，開始走動後會累計公尺數。",
        gap: "GPS 定位已恢復，訊號中斷期間未計入距離。",
        moving: "GPS 測距中，紫色線為實際移動軌跡。",
        accuracy: "定位誤差大於 35 m，等待較精準的位置。",
        stationary: "等待足夠實際位移，以避免靜止時的 GPS 抖動。",
        speed: "定位瞬間跳動，等待下一次可靠位置。",
        timestamp: "定位資料無效或已過期，正在等待更新。",
      };
      if (update.reason === "limit") return stopMeasurement("已達本次測距上限。");
      if (messages[update.reason]) status.textContent = messages[update.reason];
    }, error => {
      if (!measurement.active) return;
      if (error.code === 1) {
        stopMeasurement("未授權 GPS 定位，請在瀏覽器設定中允許位置。");
        return;
      }
      status.textContent = "暫時無法取得位置，正在等待更新。";
    });
  }

  start.onclick = startMeasurement;
  stop.onclick = () => stopMeasurement();
  reset.onclick = () => {
    render(measurement.reset(), true);
    status.textContent = "距離與軌跡已歸零。";
  };
  return {stop: stopMeasurement, get active() { return measurement.active; }};
}
