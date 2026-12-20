import assert from 'node:assert/strict';
import test from 'node:test';
import { TextFallback } from '../src/features/text-fallback/text-fallback.js';

test('the default browser fetch keeps its global receiver', async t => {
  let receiver;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = function () {
    receiver = this;
    return Promise.resolve({ ok: true, json: async () => ({ text: 'reply', audio: 'YQ==' }) });
  };
  t.after(() => { globalThis.fetch = originalFetch; });
  const audio = new EventTarget();
  audio.play = async () => {};
  audio.pause = () => {};
  audio.removeAttribute = () => {};
  audio.load = () => {};
  const fallback = new TextFallback({ createAudio: () => audio, onState() {}, onReply() {} });
  await fallback.send('hello');
  assert.equal(receiver, globalThis);
  fallback.stop();
});

test('sends the selected character ID with the text request', async () => {
  let payload;
  const fallback = new TextFallback({
    fetch: async (_url, options) => {
      payload = JSON.parse(options.body);
      return { ok: false, json: async () => ({ detail: 'expected test error' }) };
    },
    onState() {}, onReply() {},
  });
  await fallback.send('hello', 'xiaoye');
  assert.deepEqual(payload, { text: 'hello', character: 'xiaoye' });
});

test('stop aborts a pending turn and discards its late response', async () => {
  let resolveFetch, signal;
  const states = [], replies = [];
  const fallback = new TextFallback({
    fetch: (_url, options) => { signal = options.signal; return new Promise(r => { resolveFetch = r; }); },
    onState: state => states.push(state), onReply: text => replies.push(text),
    createAudio: () => { throw new Error('late response must not play'); },
  });
  const turn = fallback.send('hello');
  fallback.stop();
  assert.equal(signal.aborted, true);
  resolveFetch({ ok: true, json: async () => ({ text: 'late', audio: 'YQ==' }) });
  await turn;
  assert.deepEqual(replies, []);
  assert.equal(states.at(-1), 'idle');
});

test('stop clears playing audio and ignores late playback events', async () => {
  const audio = new EventTarget();
  audio.play = async () => {};
  audio.pause = () => { audio.pausedByStop = true; };
  audio.removeAttribute = () => { audio.src = ''; };
  audio.load = () => {};
  const states = [];
  const fallback = new TextFallback({
    fetch: async () => ({ ok: true, json: async () => ({ text: 'hi', audio: 'YQ==' }) }),
    createAudio: () => audio, onState: state => states.push(state), onReply() {},
  });
  await fallback.send('hello');
  audio.dispatchEvent(new Event('playing'));
  assert.equal(states.at(-1), 'playing');
  fallback.stop();
  assert.equal(audio.pausedByStop, true);
  assert.equal(audio.src, '');
  audio.dispatchEvent(new Event('playing'));
  assert.equal(states.at(-1), 'idle');
});

test('a newer turn wins even if the old fetch ignores abort', async () => {
  const pending = [];
  const replies = [];
  const audio = new EventTarget();
  audio.play = async () => {};
  audio.pause = () => {};
  audio.removeAttribute = () => {};
  audio.load = () => {};
  const fallback = new TextFallback({
    fetch: () => new Promise(resolve => pending.push(resolve)),
    createAudio: () => audio, onState() {}, onReply: text => replies.push(text),
  });
  const oldTurn = fallback.send('old');
  const newTurn = fallback.send('new');
  pending[1]({ ok: true, json: async () => ({ text: 'new reply', audio: 'YQ==' }) });
  await newTurn;
  pending[0]({ ok: true, json: async () => ({ text: 'old reply', audio: 'YQ==' }) });
  await oldTurn;
  assert.deepEqual(replies, ['new reply']);
  fallback.stop();
});

test('streamed text stays visible while audio chunks play once in order', async () => {
  const enc = new TextEncoder();
  const lines = [
    '{"type":"expression","value":"happy"}\n{"type":"text","value":"你好。"}\n',
    '{"type":"audio","value":"YQ=="}\n{"type":"text","value":"再見。"}\n{"type":"audio","value":"Yg=="}\n{"type":"done"}\n',
  ];
  const replies = [], expressions = [], played = [];
  const audio = new EventTarget();
  audio.play = async () => { played.push(audio.src); };
  audio.pause = () => {}; audio.removeAttribute = () => {}; audio.load = () => {};
  const fallback = new TextFallback({
    fetch: async () => ({ ok: true, body: new ReadableStream({ start(c) { for (const line of lines) c.enqueue(enc.encode(line)); c.close(); } }) }),
    createAudio: () => audio, onState() {}, onReply: text => replies.push(text), onExpression: value => expressions.push(value),
  });
  await fallback.send('hello');
  assert.equal(replies.at(-1), '你好。再見。');
  audio.dispatchEvent(new Event('playing'));
  assert.equal(expressions.at(-1), 'happy');
  assert.deepEqual(played, ['data:audio/mpeg;base64,YQ==']);
  audio.dispatchEvent(new Event('ended'));
  await Promise.resolve();
  assert.deepEqual(played, ['data:audio/mpeg;base64,YQ==', 'data:audio/mpeg;base64,Yg==']);
  audio.dispatchEvent(new Event('ended'));
});

test('stopping a stream discards late records and queued audio', async () => {
  let controller;
  const replies = [], played = [];
  const audio = new EventTarget();
  audio.play = async () => { played.push(audio.src); };
  audio.pause = () => {}; audio.removeAttribute = () => {}; audio.load = () => {};
  const fallback = new TextFallback({
    fetch: async () => ({ ok: true, body: new ReadableStream({ start(c) { controller = c; } }) }),
    createAudio: () => audio, onState() {}, onReply: value => replies.push(value),
  });
  const turn = fallback.send('hi');
  await Promise.resolve(); await Promise.resolve();
  const enc = new TextEncoder();
  controller.enqueue(enc.encode('{"type":"audio","value":"YQ=="}\n{"type":"audio","value":"Yg=="}\n'));
  await new Promise(resolve => setTimeout(resolve, 0));
  fallback.stop();
  audio.dispatchEvent(new Event('ended'));
  controller.enqueue(enc.encode('{"type":"text","value":"late"}\n'));
  await turn;
  assert.deepEqual(played, ['data:audio/mpeg;base64,YQ==']);
  assert.deepEqual(replies, []);
});

test('a stream without speech reports an error', async () => {
  const states = [];
  const audio = new EventTarget();
  audio.pause = () => {}; audio.removeAttribute = () => {}; audio.load = () => {};
  const fallback = new TextFallback({
    fetch: async () => ({ ok: true, body: new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode('{"type":"done"}\n')); c.close(); } }) }),
    createAudio: () => audio, onState: state => states.push(state), onReply() {},
  });
  await fallback.send('hi');
  assert.equal(states.at(-1), 'error');
});

test('queued expressions follow their audio and stop clears the expression', async () => {
  const expressions = [];
  const audio = new EventTarget();
  audio.play = async () => {};
  audio.pause = () => {}; audio.removeAttribute = () => {}; audio.load = () => {};
  const events = [
    { type: 'text', value: '你好。再見。' },
    { type: 'audio', value: 'YQ==', expression: 'happy', segment: 0 },
    { type: 'audio', value: 'Yg==', expression: 'sad', segment: 1 },
    { type: 'done' },
  ];
  const fallback = new TextFallback({
    fetch: async () => ({ ok: true, body: new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode(events.map(e => JSON.stringify(e)).join('\n') + '\n')); c.close(); } }) }),
    createAudio: () => audio, onState() {}, onReply() {}, onExpression: value => expressions.push(value),
  });
  await fallback.send('hello');
  audio.dispatchEvent(new Event('playing'));
  assert.equal(expressions.at(-1), 'happy');
  audio.dispatchEvent(new Event('ended'));
  assert.equal(expressions.at(-1), 'happy');
  audio.dispatchEvent(new Event('playing'));
  assert.equal(expressions.at(-1), 'sad');
  fallback.stop();
  assert.equal(expressions.at(-1), 'neutral');
  audio.dispatchEvent(new Event('ended'));
  assert.equal(expressions.at(-1), 'neutral');
});
