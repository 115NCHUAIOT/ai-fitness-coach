// In-memory running/walking distance using the same sampling limits as PACE GPS records.
import { validFix } from "../api/location.js";

const MAX_ACCURACY_M = 35;
const MAX_GAP_MS = 30_000;
const MAX_SPEED_MPS = 20;
const MAX_BRIDGE_MS = 120_000;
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

// Allow for the reported uncertainty of both GPS fixes when judging speed.
function plausibleMovement(meters, elapsedMs, previousAccuracy, accuracy) {
  const allowance = Math.min(15, Math.hypot(previousAccuracy, accuracy));
  return meters <= MAX_SPEED_MPS * elapsedMs / 1000 + allowance;
}

export function createGpsDistanceTracker() {
  let active = false;
  let distance = 0;
  let segments = [];
  let gaps = [];
  let points = 0;
  let previous = null;
  let lastReliableTime = null;
  let lastTimestamp = null;
  let startedAt = null;
  let accuracy = null;

  function snapshot() {
    return {active, distance_m: Math.round(distance * 10) / 10, accuracy_m: accuracy,
      points, segments: segments.map(segment => segment.map(point => point.slice())),
      gaps: gaps.map(gap => gap.map(point => point.slice()))};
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
    gaps = [];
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
    const elapsedMs = previous ? fix.timestamp - previous.timestamp : 0;
    const displacement = previous ? gpsDistanceMeters(previous.point, point) : 0;
    let meters = 0;
    if (!split) {
      meters = displacement;
      // A moving person eventually clears this noise threshold. Holding the
      // anchor during small jitter prevents stationary drift from accumulating.
      if (meters < Math.max(3, Math.min(15, (previous.accuracy + precision) / 2))) {
        lastReliableTime = fix.timestamp;
        return result("stationary");
      }
      if (!plausibleMovement(meters, elapsedMs, previous.accuracy, precision)) return result("speed");
    }
    if (distance + meters > MAX_DISTANCE_M) return result("limit");

    const recovered = split && previous !== null;
    if (recovered && elapsedMs <= MAX_BRIDGE_MS &&
        plausibleMovement(displacement, elapsedMs, previous.accuracy, precision)) {
      gaps.push([previous.point, point]);
    }
    if (split) segments.push([]);
    segments.at(-1).push(point);
    points++;
    distance += meters;
    previous = {point, timestamp: fix.timestamp, accuracy: precision};
    lastReliableTime = fix.timestamp;
    return result(recovered ? "gap" : split ? "anchor" : "moving", true);
  }

  return {start, stop, reset, append, snapshot, get active() { return active; }};
}
