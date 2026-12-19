// In-memory running/walking distance using the same sampling limits as PACE GPS records.
import { validFix } from "../api/location.js";

const MAX_ACCURACY_M = 35;
const MAX_GAP_MS = 30_000;
const MAX_SPEED_MPS = 8;
const MAX_POINTS = 12_000;
const MAX_DISTANCE_M = 100_000;
const EARTH_RADIUS_M = 6_371_008.8;

export function gpsDistanceMeters(a, b) {
  const radians = value => value * Math.PI / 180;
  const lat1 = radians(a[0]), lat2 = radians(b[0]);
  const latDelta = lat2 - lat1;
  const lonDelta = radians(b[1] - a[1]);
  const h = Math.sin(latDelta / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(lonDelta / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(Math.min(1, Math.max(0, h))));
}

export function createGpsDistanceTracker() {
  let active = false;
  let distance = 0;
  let segments = [];
  let points = 0;
  let previous = null;
  let lastReliableTime = null;
  let lastTimestamp = null;
  let startedAt = null;
  let accuracy = null;

  function snapshot() {
    return {active, distance_m: Math.round(distance * 10) / 10, accuracy_m: accuracy,
      points, segments: segments.map(segment => segment.map(point => point.slice()))};
  }

  function start() {
    if (active) return snapshot();
    active = true;
    startedAt = Date.now();
    previous = lastReliableTime = lastTimestamp = null;
    accuracy = null;
    return snapshot();
  }

  function stop() {
    active = false;
    previous = lastReliableTime = lastTimestamp = null;
    return snapshot();
  }

  function reset() {
    stop();
    distance = 0;
    segments = [];
    points = 0;
    accuracy = null;
    return snapshot();
  }

  function append(fix) {
    const result = (reason, accepted = false) => ({...snapshot(), reason, accepted});
    if (!active) return result("inactive");
    if (!fix?.coords || !validFix(fix) || fix.timestamp < startedAt - 2000 ||
        Date.now() - fix.timestamp > 120_000) return result("timestamp");
    const {latitude, longitude, accuracy: precision} = fix.coords;
    if (lastTimestamp !== null && fix.timestamp <= lastTimestamp) return result("duplicate");
    lastTimestamp = fix.timestamp;
    accuracy = precision;
    if (precision > MAX_ACCURACY_M) return result("accuracy");
    if (points >= MAX_POINTS) return result("limit");

    const point = [latitude, longitude];
    const split = previous === null || fix.timestamp - lastReliableTime > MAX_GAP_MS;
    let meters = 0;
    if (!split) {
      meters = gpsDistanceMeters(previous.point, point);
      const elapsedSeconds = (fix.timestamp - previous.timestamp) / 1000;
      // A moving person eventually clears this noise threshold. Holding the
      // anchor during small jitter prevents stationary drift from accumulating.
      if (meters < Math.max(3, Math.min(15, (previous.accuracy + precision) / 2))) {
        lastReliableTime = fix.timestamp;
        return result("stationary");
      }
      if (meters / elapsedSeconds > MAX_SPEED_MPS) return result("speed");
    }
    if (distance + meters > MAX_DISTANCE_M) return result("limit");

    if (split) segments.push([]);
    segments.at(-1).push(point);
    points++;
    distance += meters;
    previous = {point, timestamp: fix.timestamp, accuracy: precision};
    lastReliableTime = fix.timestamp;
    return result(split ? "anchor" : "moving", true);
  }

  return {start, stop, reset, append, snapshot, get active() { return active; }};
}
