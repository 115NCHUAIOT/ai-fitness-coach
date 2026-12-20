import test from 'node:test';
import assert from 'node:assert/strict';
import {createRunTracker, distanceMeters, parseRunDistance} from './runAssist.mjs';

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
