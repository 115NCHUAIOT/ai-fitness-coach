import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import vm from 'node:vm';

async function makeProcessor() {
  const source = await readFile(new URL('../src/features/realtime/worklets/audio-playback.js', import.meta.url), 'utf8');
  let Processor;
  class Base { constructor() { this.port = { onmessage: null, postMessage() {} }; } }
  vm.runInNewContext(source, {
    AudioWorkletProcessor: Base, sampleRate: 24000, Float32Array,
    registerProcessor(_name, constructor) { Processor = constructor; },
  });
  return new Processor();
}

function output(processor, size) {
  const samples = new Float32Array(size);
  processor.process([], [[samples]]);
  return samples;
}

test('clear discards old audio and immediately accepts new audio', async () => {
  const player = await makeProcessor();
  const send = (data) => player.port.onmessage({ data });
  send({ kind: 'audio', samples: new Float32Array(256).fill(0.5) });
  assert.ok(output(player, 64).some((value) => value > 0));
  send({ kind: 'clear' });
  assert.ok(output(player, 64).every((value) => value === 0));
  send({ kind: 'audio', samples: new Float32Array(128).fill(-0.5) });
  assert.ok(output(player, 64).some((value) => value < 0));
  assert.ok(output(player, 64).some((value) => value < 0));
  assert.ok(output(player, 64).every((value) => value <= 0));
});

test('audio queued immediately after clear plays without another message', async () => {
  const player = await makeProcessor();
  const send = (data) => player.port.onmessage({ data });
  send({ kind: 'audio', samples: new Float32Array(256).fill(0.5) });
  output(player, 64);
  send({ kind: 'clear' });
  send({ kind: 'audio', samples: new Float32Array(128).fill(-0.5) });
  const samples = output(player, 128);
  assert.ok(samples.slice(64).every((value) => value < 0));
});
