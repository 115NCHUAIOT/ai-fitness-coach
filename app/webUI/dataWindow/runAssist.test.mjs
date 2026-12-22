import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {createRunTracker, distanceMeters, parseRunDistance, parseRunDuration, parseRunPace, runDistanceForDuration, resolveRunDistance, isRunRouteRequest, isDirectRunPlanRequest} from './runAssist.mjs';

test('recognizes explicit distances without inventing a distance', () => {
  assert.equal(parseRunDistance('跑兩公里'), 2);
  assert.equal(parseRunDistance('跑 2.5 km'), 2.5);
  assert.equal(parseRunDistance('十公里'), 10);
  assert.equal(parseRunDistance('半公里'), 0.5);
  assert.equal(parseRunDistance('天氣好想跑步'), null);
});

test('samples every five seconds, waits for 8 m accuracy, then stops on arrival', () => {
  let tick, success, stopped = 0, clock = 100000;
  const updates = [];
  const tracker = createRunTracker({
    geolocation: {getCurrentPosition(ok) { success = ok; }},
    setIntervalFn(fn, ms) { assert.equal(ms, 5000); tick = fn; return 42; },
    clearIntervalFn(id) { assert.equal(id, 42); stopped++; },
    now: () => clock,
    onUpdate: (value) => updates.push(value),
  });
  tracker.start([0, 0.001]);
  success({coords: {latitude: 0, longitude: 0, accuracy: 9}, timestamp: clock});
  assert.equal(updates.at(-1).state, 'accuracy');
  clock += 5000; tick(); success({coords: {latitude: 0, longitude: 0, accuracy: 8}, timestamp: clock});
  assert.equal(updates.at(-1).state, 'waiting');
  clock += 5000; tick(); success({coords: {latitude: 0, longitude: 0.0003, accuracy: 8}, timestamp: clock});
  assert.equal(updates.at(-1).state, 'moving');
  assert.ok(distanceMeters([0, 0.0003], [0, 0.001]) > 20);
  clock += 5000; tick(); success({coords: {latitude: 0, longitude: 0.00095, accuracy: 8}, timestamp: clock});
  assert.equal(updates.at(-1).state, 'arrived');
  assert.equal(stopped, 1);
  assert.equal(tracker.active, false);
});

test('a late location callback cannot restart a stopped run', () => {
  let success;
  const updates = [];
  const tracker = createRunTracker({geolocation: {getCurrentPosition(ok) { success = ok; }},
    setIntervalFn() { return 1; }, clearIntervalFn() {}, onUpdate: (v) => updates.push(v)});
  tracker.start([1, 1]);
  tracker.stop();
  const count = updates.length;
  success({coords: {latitude: 1, longitude: 1, accuracy: 5}, timestamp: Date.now()});
  assert.equal(updates.length, count);
});


test('distance parsing rejects ambiguity and invalid targets and honors corrections', () => {
  for (const [text, expected] of [
    ['跑到附近公園，2公里', 2], ['跑到公園五公里，沿路要有公廁或便利商店', 5], ['三、五公里', null], ['3 or 5 km', null], ['五公里', 5], ['五点五公里', 5.5], ['二十一點一公里', 21.1],
    ['3 km 改成 5 km', 5], ['3 公里改成五公里', 5], ['3 km changed to 5 km', 5],
    ['1e3 km', null], ['1,005 km', null], ['0 km', null], ['-3 km', null], ['200公里', null], ['一百五公里', null],
    ['3 或 5 km', null], ['3公里或5公里', null], ['3-5 km', null],
    ['3 km and 5 km', null], ['3..5 km', null], ['三五公里', null],
    ['3 km 改成 200 km', null], ['3 km 改成', null],
  ]) assert.equal(parseRunDistance(text), expected, text);
});

test('route context accepts focused follow-ups and ends for unrelated or cancelled requests', () => {
  for (const text of ['跑步路線', 'plan a running route', '我想跑五公里，沿路要有公廁']) {
    assert.equal(isRunRouteRequest(text), true, text);
  }
  for (const text of ['五公里', '改成五公里', '200 km']) {
    assert.equal(isRunRouteRequest(text), false, text);
    assert.equal(isRunRouteRequest(text, true), true, text);
  }
  for (const text of ['不要規劃跑步路線', 'cancel running route', '昨天跑了五公里', '五公里外的餐廳']) {
    assert.equal(isRunRouteRequest(text, true), false, text);
  }
});

test('parses timed runs, per-kilometer pace, and only derives a supported route distance', () => {
  for (const [text, expected] of [
    ['我想跑30分鐘，規劃路線', 30], ['三十分鐘', 30], ['半小時', 30], ['run for 30 minutes', 30],
    ['30分鐘，配速6分/km', 30], ['6分鐘/公里', null], ['跑30或45分鐘', null],
  ]) assert.equal(parseRunDuration(text), expected, text);
  for (const [text, expected] of [
    ['配速6分鐘/公里', 6], ['每公里六分鐘', 6], ['6:30/km', 6.5], ['6分鐘', null], ['6分鐘', 6, true],
  ]) assert.equal(parseRunPace(text, expected === 6 && text === '6分鐘'), expected, text);
  assert.equal(runDistanceForDuration(30, 6), 5);
  assert.equal(resolveRunDistance('跑30分鐘', 6), 5);
  assert.equal(resolveRunDistance('跑30分鐘'), 5);
  assert.equal(runDistanceForDuration(30, 1), null);
});

test('route context accepts natural distance and duration answers but rejects unrelated history', () => {
  for (const text of ['我想跑2公里', '跑三公里', '我想跑30分鐘']) {
    assert.equal(isRunRouteRequest(text, true), true, text);
  }
  for (const text of ['昨天跑了五公里', '五公里外的餐廳', '我平常跑五公里']) {
    assert.equal(isRunRouteRequest(text, true), false, text);
  }
});

test('explicit distance or duration route requests can be handled locally', () => {
  assert.equal(isDirectRunPlanRequest('幫我規劃附近公園的2公里慢跑路線'), true);
  assert.equal(isDirectRunPlanRequest('跑到附近公園，2公里'), true);
  assert.equal(isDirectRunPlanRequest('我想跑30分鐘'), true);
  assert.equal(isDirectRunPlanRequest('我想跑30分鐘', true), true);
  assert.equal(isDirectRunPlanRequest('我想跑步'), false);
  assert.equal(isDirectRunPlanRequest('規劃跑步 3 公里或 5 公里路線'), false);
});

test('shared route presentation posts immediately, on load and retries, suppressing stale results', () => {
  const source = readFileSync(new URL('./runAssist.mjs', import.meta.url), 'utf8')
    .split('export function createRunTracker')[0].replaceAll('export function', 'function').replaceAll('export const', 'const');
  const events = [], messages = [], loads = [], timers = [];
  const context = vm.createContext({
    window: {location: {origin: 'https://coach.example'}, dispatchEvent: event => events.push(event)},
    document: {getElementById: () => ({addEventListener: (name, callback) => loads.push(callback),
      contentWindow: {postMessage: (payload, origin) => messages.push({payload, origin})}})},
    CustomEvent: class {constructor(type, {detail}) {this.type = type; this.detail = detail;}},
    setTimeout: callback => timers.push(callback),
  });
  vm.runInContext(source + '\nlet current = true; showRunRoute({id: 1, facilities: {places: []}}, () => current);', context);
  assert.equal(messages.length, 1);
  loads[0](); timers.forEach(callback => callback());
  assert.equal(messages.length, 4);
  assert.ok(messages.every(message => message.origin === 'https://coach.example'));
  assert.deepEqual(events.map(event => event.detail.kind).filter(Boolean), ['plan_running_route', 'find_nearby_facilities']);
  vm.runInContext('current = false', context);
  loads[0](); timers.forEach(callback => callback());
  assert.equal(messages.length, 4);
  vm.runInContext('current = true; showRunRoute({id: 2})', context);
  loads[0](); timers[0]();
  assert.equal(messages.length, 5, 'old callbacks cannot overwrite a newer route');
});

test('pace seconds are exact and cannot be read as distance or duration', () => {
  for (const text of ['每公里6分30秒', '每公里6分鐘30秒', '6分30秒/公里', '6:30/km', '每公里六分三十秒']) {
    assert.equal(parseRunPace(text), 6.5, text);
    assert.equal(parseRunDuration(text), null, text);
    assert.equal(parseRunDistance(text), null, text);
    assert.equal(resolveRunDistance(`我想跑30分鐘，規劃路線，${text}`), 4.62, text);
  }
  assert.equal(parseRunDistance('6:05/km'), null);
  assert.equal(parseRunPace('每公里6分75秒'), null);
  assert.equal(parseRunPace('6:75/km'), null);
});

test('last pace correction wins across formats; ambiguous paces are rejected', () => {
  for (const text of [
    '每公里6分鐘，改成每公里6分30秒',
    '6分鐘/公里，改成6:30/km',
    '7:00/km，改成每公里6分30秒',
    '每公里7分鐘，改成6分鐘/公里，改成6:30/km',
  ]) assert.equal(parseRunPace(text), 6.5, text);
  for (const text of ['每公里6分鐘或每公里7分鐘', '每公里6分鐘，改成', '每公里6分鐘，改成6:75/km']) {
    assert.equal(parseRunPace(text), null, text);
  }
});

test('invalid current pace uses the default instead of a supplied prior pace', () => {
  for (const pace of ['每公里6分75秒', '6:75/km', '每公里6分鐘或每公里7分鐘', '每公里6分鐘，改成']) {
    assert.equal(resolveRunDistance(`跑30分鐘，${pace}`, 7), 5, pace);
  }
});
