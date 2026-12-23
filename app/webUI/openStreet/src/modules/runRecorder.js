// Reusable recording controller. Browser fixes are sent only to the authenticated PACE backend.
import {createLocationTracker, validFix} from "../api/location.js";

export function createRunRecorder({api, onUpdate, onPosition, onStatus, tracker = createLocationTracker()}) {
  let generation = 0;
  let tail = Promise.resolve();
  let enabled = false;
  let segments = [];
  let gaps = [];
  let metrics = {distance_m:0, points:0};
  let segment = null;
  let pending = 0;

  function setSnapshot(data) {
    metrics = data;
    segments = (data.segments || []).map(points => points.slice());
    gaps = (data.gaps || []).map(points => points.slice());
    segment = null;
    onUpdate({...metrics, segments, gaps});
  }

  async function stop() {
    generation++;
    enabled = false;
    tracker.stopTracking();
    await tail;
  }

  async function start(runId) {
    const stopping = stop();
    const attempt = generation;
    await stopping;
    if (attempt !== generation) return;
    if (!tracker.supported()) throw new Error("需要 HTTPS 與瀏覽器定位支援。");
    const result = await api("run/" + runId + "/gps/start", {});
    if (attempt !== generation) return;
    metrics = result;
    segment = null;
    enabled = true;
    onUpdate({...metrics,segments,gaps});
    onStatus("GPS 定位中…");
    tracker.startTracking(position => {
      if (attempt !== generation || !validFix(position)) return;
      onPosition(position);
      if (pending >= 8) return;
      const {latitude,longitude,accuracy} = position.coords;
      const fix = {session:result.session,latitude,longitude,accuracy,timestamp:Math.round(position.timestamp)};
      pending++;
      tail = tail.then(async () => {
        // Flush accepted in-flight samples before a pause or finish. The server
        // verifies session ownership, run state, timestamp, speed and accuracy.
        try {
          const data = await api("run/" + runId + "/gps", fix);
          metrics = data;
          if (data.accepted) {
            if (segment !== data.point.segment) {
              segments.push([]);
              segment = data.point.segment;
            }
            segments.at(-1).push(data.point.position);
            if (data.gap) gaps.push(data.gap);
          }
          onUpdate({...metrics,segments,gaps});
          if (attempt === generation) {
            onStatus(data.reason === "accuracy" ? "定位誤差過大，等待更準確的位置。"
              : data.reason === "speed" ? "定位瞬間跳動，等待下一次可靠位置。"
              : data.gap ? "GPS 定位已恢復，虛線區間未計入距離。"
              : data.reason === "limit" ? "GPS 已達紀錄上限。"
              : "GPS 紀錄中 · 誤差約 " + Math.round(accuracy) + " 公尺");
          }
        } catch (error) {
          if (attempt === generation) {
            tracker.stopTracking();
            generation++;
            enabled = false;
            onStatus("GPS 紀錄已停止：" + error.message);
          }
        } finally {
          pending--;
        }
      });
    }, error => {
      if (attempt !== generation) return;
      if (error.code === 1) {
        tracker.stopTracking();
        generation++;
        enabled = false;
      }
      onStatus(error.code === 1 ? "未授權 GPS 定位。"
        : "暫時無法取得位置，等待更新。");
    });
  }

  return {start, stop, setSnapshot, get enabled() {return enabled;},
    get snapshot() {return {...metrics,segments,gaps};}};
}
