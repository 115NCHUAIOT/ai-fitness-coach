import test from 'node:test';
import assert from 'node:assert/strict';
import { PortraitReaction, bindPortraitPointer } from '../src/features/avatar/portrait-reaction.js';

test('analyser samples drive mouth and pause resets expression', () => {
  const states = []; let tick; let sample = 0;
  const analyser = { fftSize: 4, getFloatTimeDomainData(data) { data.fill(sample); } };
  const reaction = new PortraitReaction({ render: s => states.push(s), schedule: f => { tick = f; return 1; }, cancel() {}, analyserFor: () => analyser });
  const audio = { paused: false, ended: false };
  reaction.setExpression('happy'); reaction.play(audio);
  assert.equal(states.at(-1).mouth, 0);
  sample = 0.1; tick(); assert.ok(Math.abs(states.at(-1).mouth - 0.4) < 0.001);
  sample = 0.2; tick(); assert.ok(Math.abs(states.at(-1).mouth - 0.8) < 0.001);
  audio.paused = true; tick(); assert.deepEqual(states.at(-1), { mouth: 0, expression: 'neutral' });
  reaction.setExpression('sad'); reaction.stop(); assert.equal(states.at(-1).expression, 'neutral');
});

test('default animation frame scheduling preserves the browser global receiver', () => {
  let cancelled;
  const previousRequest = globalThis.requestAnimationFrame;
  const previousCancel = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = function () { assert.equal(this, globalThis); return 7; };
  globalThis.cancelAnimationFrame = function (id) { assert.equal(this, globalThis); cancelled = id; };
  try {
    const reaction = new PortraitReaction({ render() {}, analyserFor: () => ({ fftSize: 1, getFloatTimeDomainData() {} }) });
    reaction.play({ paused: false, ended: false });
    assert.equal(reaction.frame, 7);
    reaction.stop();
    assert.equal(cancelled, 7);
  } finally {
    if (previousRequest === undefined) delete globalThis.requestAnimationFrame;
    else globalThis.requestAnimationFrame = previousRequest;
    if (previousCancel === undefined) delete globalThis.cancelAnimationFrame;
    else globalThis.cancelAnimationFrame = previousCancel;
  }
});


test('unavailable analyser remains neutral and closed', () => {
  const states = []; const r = new PortraitReaction({ render: s => states.push(s), schedule() {}, cancel() {}, analyserFor: () => null });
  r.setExpression('surprised'); r.play({ paused: false, ended: false });
  assert.deepEqual(states.at(-1), { mouth: 0, expression: 'neutral' });
});

test('pointer capture, drag and tap reset on release and cancellation', () => {
  const handlers = {}, states = [], captures = [], releases = [];
  const el = { addEventListener: (name, fn) => { handlers[name] = fn; }, setPointerCapture: id => captures.push(id), releasePointerCapture: id => releases.push(id), hasPointerCapture: () => true, getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }) };
  bindPortraitPointer(el, s => states.push(s));
  handlers.pointerdown({ pointerId: 1, clientX: 50, clientY: 40, button: 0 });
  assert.deepEqual(captures, [1]); assert.equal(states.at(-1).zone, 'face');
  handlers.pointermove({ pointerId: 1, clientX: 70, clientY: 55 }); assert.equal(states.at(-1).dragging, true);
  handlers.pointerup({ pointerId: 1 }); assert.deepEqual(releases, [1]); assert.equal(states.at(-1).zone, '');
  handlers.pointerdown({ pointerId: 2, clientX: 50, clientY: 85, button: 0 }); assert.equal(states.at(-1).zone, 'body');
  handlers.pointercancel({ pointerId: 2 }); assert.equal(states.at(-1).zone, '');
});


test('analyser uses RMS over all samples and reuses the media graph', () => {
  const states = []; let tick, sources = 0, connections = 0;
  const analyser = { fftSize: 0, connect() { connections++; }, getFloatTimeDomainData(data) { data.fill(0); data[0] = 0.5; } };
  class Context { state = 'running'; destination = {}; createAnalyser() { return analyser; } createMediaElementSource() { sources++; return { connect() { connections++; } }; } }
  const previous = globalThis.AudioContext; globalThis.AudioContext = Context;
  try {
    const reaction = new PortraitReaction({ render: s => states.push(s), schedule: f => { tick = f; return 1; }, cancel() {} });
    reaction.prepare(); const audio = { paused: false, ended: false };
    reaction.play(audio); assert.equal(states.at(-1).mouth, 0.0625);
    reaction.play(audio); assert.equal(sources, 1); assert.equal(connections, 2);
    audio.ended = true; tick(); assert.deepEqual(states.at(-1), { mouth: 0, expression: 'neutral' });
  } finally { globalThis.AudioContext = previous; }
});

test('explicit pointer reset releases capture', () => {
  const handlers = {}, states = [], released = [];
  const el = { addEventListener: (name, fn) => { handlers[name] = fn; }, setPointerCapture() {}, releasePointerCapture: id => released.push(id), hasPointerCapture: () => true, getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }) };
  const reset = bindPortraitPointer(el, s => states.push(s));
  handlers.pointerdown({ pointerId: 3, clientX: 50, clientY: 40, button: 0 });
  reset(); assert.deepEqual(released, [3]); assert.equal(states.at(-1).zone, '');
});
