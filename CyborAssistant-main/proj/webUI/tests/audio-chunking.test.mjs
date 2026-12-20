import assert from "node:assert/strict";
import test from "node:test";

import { splitPcmAtLowEnergy } from "../src/features/realtime/audio/audio-chunking.js";

const SAMPLE_RATE = 24_000;
const BYTES_PER_MS = SAMPLE_RATE * 2 / 1000;

function pcmWithQuietWindows(durationMs, quietRanges) {
  const bytes = new Uint8Array(Math.round(durationMs * BYTES_PER_MS));
  const view = new DataView(bytes.buffer);
  for (let offset = 0; offset < bytes.byteLength; offset += 2) {
    view.setInt16(offset, 12_000, true);
  }
  for (const [startMs, endMs] of quietRanges) {
    bytes.fill(0, Math.round(startMs * BYTES_PER_MS), Math.round(endMs * BYTES_PER_MS));
  }
  return bytes;
}

test("places the first lip-sync chunk boundary in a nearby quiet window", async () => {
  const pcm = pcmWithQuietWindows(1_300, [[950, 990]]);

  const { chunks, remainder } = splitPcmAtLowEnergy(pcm);
  const boundaryMs = chunks[0].byteLength / BYTES_PER_MS;

  assert.equal(chunks.length, 1);
  assert.ok(boundaryMs >= 940 && boundaryMs <= 1_000, `boundary=${boundaryMs}ms`);
  assert.equal(chunks[0].byteLength + remainder.byteLength, pcm.byteLength);
});

test("waits for lookahead before choosing a boundary", async () => {
  const pcm = pcmWithQuietWindows(1_100, []);

  const { chunks, remainder } = splitPcmAtLowEnergy(pcm);

  assert.deepEqual(chunks, []);
  assert.equal(remainder.byteLength, pcm.byteLength);
});

test("keeps boundaries near target and preserves all samples across several chunks", async () => {
  const pcm = pcmWithQuietWindows(2_500, [[950, 990], [1_930, 1_970]]);

  const { chunks, remainder } = splitPcmAtLowEnergy(pcm);
  const durationsMs = chunks.map((chunk) => chunk.byteLength / BYTES_PER_MS);

  assert.equal(chunks.length, 2);
  assert.ok(durationsMs.every((duration) => duration >= 850 && duration <= 1_150), JSON.stringify(durationsMs));
  assert.ok(durationsMs[0] >= 940 && durationsMs[0] <= 1_000, `first=${durationsMs[0]}ms`);
  assert.ok(durationsMs[1] >= 940 && durationsMs[1] <= 1_000, `second=${durationsMs[1]}ms`);
  assert.equal(chunks.reduce((total, chunk) => total + chunk.byteLength, remainder.byteLength), pcm.byteLength);
});

test("falls back to a near-target boundary when speech has no pause", async () => {
  const pcm = pcmWithQuietWindows(1_300, []);

  const { chunks } = splitPcmAtLowEnergy(pcm);
  const boundaryMs = chunks[0].byteLength / BYTES_PER_MS;

  assert.ok(Math.abs(boundaryMs - 1_000) <= 10, `boundary=${boundaryMs}ms`);
});
