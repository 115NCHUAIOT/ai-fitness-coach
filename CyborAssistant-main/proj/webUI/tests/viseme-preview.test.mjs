import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createVisemePreview } from '../src/features/avatar/viseme-preview.js';

class Audio extends EventTarget {
  paused = true; ended = false; currentTime = 0;
  play() { this.paused = false; this.dispatchEvent(new Event('play')); }
  pause() { this.paused = true; this.dispatchEvent(new Event('pause')); }
}
test('uses audio time and resets on pause, stop and disposal', () => {
  const audio = new Audio();
  let next = 0; const pending = new Map(); const shapes = [];
  const frames = { requestAnimationFrame(fn) { pending.set(++next, fn); return next; }, cancelAnimationFrame(id) { pending.delete(id); } };
  const preview = createVisemePreview(audio, [{start: 0.1, end: 0.5, shape: 'open'}], shape => shapes.push(shape), frames);
  audio.currentTime = 0.2; audio.play();
  assert.equal(shapes.at(-1), 'open');
  audio.dispatchEvent(new Event('waiting'));
  assert.equal(shapes.at(-1), 'closed'); assert.equal(pending.size, 0);
  audio.dispatchEvent(new Event('playing'));
  assert.equal(shapes.at(-1), 'open'); assert.equal(pending.size, 1);
  audio.currentTime = 0.7; const tick = pending.values().next().value; pending.clear(); tick();
  assert.equal(shapes.at(-1), 'closed');
  audio.pause(); assert.equal(pending.size, 0);
  audio.play(); preview.stop(); assert.equal(audio.currentTime, 0); assert.equal(shapes.at(-1), 'closed');
  audio.play(); preview.dispose(); assert.equal(pending.size, 0);
  audio.dispatchEvent(new Event('play')); assert.equal(pending.size, 0);
});
