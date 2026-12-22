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

test('bare distance, duration, and destination targets route immediately without prior context', () => {
  for (const text of ['五公里', '5 km', '30分鐘', '大約 30 分鐘', '目的地是：大安森林公園']) {
    assert.equal(isDirectRunPlanRequest(text), true, text);
  }
  assert.equal(isDirectRunPlanRequest('大安森林公園', true), true);
  for (const text of ['昨天跑了五公里', '五公里外的餐廳', '三公里或五公里', '6分鐘/公里']) {
    assert.equal(isDirectRunPlanRequest(text), false, text);
  }
});

test('shared route presentation retries until the map acknowledges the current route', async () => {
  const source = readFileSync(new URL('./runAssist.mjs', import.meta.url), 'utf8')
    .split('export function createRunTracker')[0].replaceAll('export function', 'function').replaceAll('export const', 'const');
  const events = [], messages = [], loads = [], timers = [], intervals = [], clearedIntervals = [];
  const windowListeners = new Map();
  const mapFrame = {addEventListener: (name, callback) => loads.push(callback),
    contentWindow: {postMessage: (payload, origin) => messages.push({payload, origin})}};
  const context = vm.createContext({
    window: {location: {origin: 'https://coach.example'}, dispatchEvent: event => events.push(event),
      addEventListener: (name, callback) => windowListeners.set(name, callback),
      removeEventListener: (name, callback) => { if (windowListeners.get(name) === callback) windowListeners.delete(name); }},
    document: {getElementById: () => mapFrame},
    CustomEvent: class {constructor(type, {detail}) {this.type = type; this.detail = detail;}},
    setTimeout: callback => {timers.push(callback); return timers.length;},
    clearTimeout: () => {},
    setInterval: callback => {intervals.push(callback); return intervals.length;},
    clearInterval: id => clearedIntervals.push(id),
  });
  vm.runInContext(`${source}
let current = true; showRunRoute({id: 1, facilities: {places: []}}, () => current);`, context);
  assert.equal(messages.length, 1);
  loads[0](); timers.slice(0, 2).forEach(callback => callback());
  assert.equal(messages.length, 4);
  assert.ok(messages.every(message => message.origin === 'https://coach.example'));
  const routeKey = messages[0].payload.routeKey;
  assert.equal(routeKey, 'route-1');
  const receive = windowListeners.get('message');
  receive({origin: 'https://other.example', source: mapFrame.contentWindow,
    data: {type: 'fitness-run-route-ack', routeKey}});
  receive({origin: 'https://coach.example', source: {},
    data: {type: 'fitness-run-route-ack', routeKey}});
  assert.equal(clearedIntervals.length, 0, 'ignore acknowledgements from other sources');
  receive({origin: 'https://coach.example', source: mapFrame.contentWindow,
    data: {type: 'fitness-run-route-ack', routeKey}});
  assert.deepEqual(clearedIntervals, [1]);
  intervals[0]();
  timers.slice(0, 2).forEach(callback => callback());
  assert.equal(messages.length, 4, 'stop retrying after a valid map acknowledgement');
  assert.deepEqual(events.map(event => event.detail.kind).filter(Boolean), ['plan_running_route', 'find_nearby_facilities']);
  vm.runInContext('current = false', context);
  loads[0](); timers.slice(0, 2).forEach(callback => callback());
  assert.equal(messages.length, 4);
  vm.runInContext('current = true; showRunRoute({id: 2})', context);
  loads[0](); timers.slice(0, 2).forEach(callback => callback());
  assert.equal(messages.length, 5, 'stale callbacks cannot overwrite a newer route');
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

test('route intent rejects history and negation and accepts corrected duration', () => {
  assert.equal(isRunRouteRequest('昨天跑步路線五公里'), false);
  assert.equal(isRunRouteRequest('昨天跑到臺中公園'), false);
  assert.equal(isRunRouteRequest('不要跑到臺中公園', true), false);
  assert.equal(isRunRouteRequest('跑五公里'), true);
  assert.equal(isRunRouteRequest('跑30分鐘'), true);
  assert.equal(isRunRouteRequest('我想跑步'), true);
  assert.equal(isRunRouteRequest('我想不跑了'), false);
  assert.equal(isRunRouteRequest('我平常跑五公里'), false);
  assert.equal(isRunRouteRequest('跑步機上跑五公里'), false);
  assert.equal(parseRunDuration('三十分鐘改成二十分鐘'), 20);
  assert.equal(parseRunDuration('半小時或三十分鐘'), null);
});

test('destination corrections, missing targets, and hour durations', async () => {
  const {parseRunDestination} = await import('./runAssist.mjs');
  assert.equal(parseRunDestination('跑到公園，改成臺中車站'), '臺中車站');
  assert.equal(parseRunDestination('跑到公園，改成臺中車站', true), '臺中車站');
  assert.equal(parseRunDestination('臺中公園'), '臺中公園');
  assert.equal(parseRunDestination('臺中公園', true), '臺中公園');
  assert.equal(parseRunDestination('公園或車站', true), null);
  assert.equal(isRunRouteRequest('跑到'), true);
  assert.equal(parseRunDuration('一小時'), 60);
  assert.equal(parseRunDuration('半小時'), 30);
  assert.equal(parseRunDuration('半小時三十分鐘'), null);
  assert.equal(isRunRouteRequest('半小時', true), true);
});


test('destination parsing handles route phrasing, labels, combined targets and guards', async () => {
  const {parseRunDestination} = await import('./runAssist.mjs');
  for (const text of ['規劃跑步路線到大安森林公園', '目的地是：大安森林公園', '跑到大安森林公園，5公里']) {
    assert.equal(parseRunDestination(text), '大安森林公園', text);
  }
  for (const text of ['昨天跑到公園，改成臺中車站', '不要跑到公園，改成臺中車站', '跑到公園，改成取消', '跑到公園或車站', '上次跑到公園']) {
    assert.equal(parseRunDestination(text, true), null, text);
    assert.equal(isDirectRunPlanRequest(text, true), false, text);
  }
});

test('bare destinations and assistant replies are direct, but quoted/negative/ambiguous targets never are', () => {
  for (const text of ['5公里', '30分鐘', '大安森林公園', '臺中車站']) {
    for (const context of [false, true]) assert.equal(isDirectRunPlanRequest(text, context), true, text);
  }
  for (const text of ['「跑5公里」', '他說跑30分鐘', '不要5公里', '不去大安森林公園', '昨天大安森林公園', '大安森林公園或臺中公園', '好', '謝謝', '6分鐘/公里', '跑5公里或30分鐘']) {
    for (const context of [false, true]) assert.equal(isDirectRunPlanRequest(text, context), false, text);
  }
});
