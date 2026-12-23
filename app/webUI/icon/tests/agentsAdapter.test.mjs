import assert from "node:assert/strict";
import test from "node:test";

import * as realtime from "@openai/agents/realtime";

import { S2sRealtimeClient } from "../src/features/realtime/client.js";
import { waitFor } from "./helpers.mjs";

test("avatar output guards mic feedback and delayed VAD until idle", async (t) => {
  const previousSdk = globalThis.OpenAIAgentsRealtime;
  globalThis.OpenAIAgentsRealtime = realtime;
  t.after(() => { globalThis.OpenAIAgentsRealtime = previousSdk; });
  t.mock.method(realtime.RealtimeSession.prototype, "connect", async () => {});
  const client = new S2sRealtimeClient({
    transport: "websocket", deferOutputAudio: true, directUrl: "ws://unused",
    micStream: { getAudioTracks: () => [{}] },
  });
  t.mock.method(client, "_setupAudio", async () => {});
  await client.connect();
  const sent = [];
  const recorded = [];
  const playback = [];
  const interruptions = [];
  const turns = [];
  const chunks = [];
  t.mock.method(client._session, "sendAudio", (pcm) => sent.push(pcm));
  client._userAudioRecorder.append = (pcm) => recorded.push(pcm);
  client._playbackNode = { port: { postMessage: (message) => playback.push(message) } };
  client._status = "connected";
  client.addEventListener("audio-interrupted", () => interruptions.push(true));
  client.addEventListener("user-turn-started", (event) => turns.push(event.detail.itemId));
  client.addEventListener("output-audio-chunk", (event) => chunks.push(event.detail));
  const pcm = new Int16Array([100, -100, 200, -200]).buffer;
  client._onMicChunk(pcm);
  assert.deepEqual(sent, [pcm]);

  client._onAudio({ data: pcm, responseId: "answer" });
  client._deferredChunkIndex.set("answer", 2);
  const pending = client._deferredAudioByResponse.get("answer");
  const status = client.status;
  for (const state of ["preparing", "playing"]) {
    client.setAvatarOutputActive(state === "preparing" || state === "playing");
    client._onMicChunk(pcm);
    client._onTransportEvent({ type: "input_audio_buffer.speech_started", item_id: "echo", audio_start_ms: 0 });
    client._session.emit("audio_interrupted");
    assert.deepEqual(sent, [pcm]);
    assert.deepEqual(recorded, [pcm]);
    assert.equal(client._deferredAudioByResponse.get("answer"), pending);
    assert.equal(client._deferredChunkIndex.get("answer"), 2);
    assert.equal(client._currentUserItemId, "");
    assert.equal(client.status, status);
    assert.deepEqual(playback, []);
    assert.deepEqual(interruptions, []);
    assert.deepEqual(turns, []);
  }
  client._onTransportEvent({ type: "response.done", response: { id: "answer", status: "completed" } });
  assert.equal(chunks.length, 1);
  assert.deepEqual(chunks[0].pcm, pcm);
  assert.equal(chunks[0].chunkIndex, 2);
  assert.equal(chunks[0].final, true);

  client.setAvatarOutputActive(false);
  client._onMicChunk(pcm);
  assert.deepEqual(sent, [pcm, pcm]);
  assert.deepEqual(recorded, [pcm, pcm]);
  client._onAudio({ data: pcm, responseId: "next-answer" });
  client._onTransportEvent({ type: "input_audio_buffer.speech_started", item_id: "user", audio_start_ms: 0 });
  assert.equal(client._deferredAudioByResponse.size, 0);
  assert.equal(client._deferredChunkIndex.size, 0);
  assert.deepEqual(playback, [{ kind: "clear" }]);
  assert.deepEqual(interruptions, [true]);
  assert.deepEqual(turns, ["user"]);
  assert.equal(client.status, "user-speaking");
  client._session.emit("audio_interrupted");
  assert.deepEqual(interruptions, [true, true]);
});

test("avatar guard does not affect input or barge-in outside deferred WebSocket mode", () => {
  for (const options of [
    { transport: "websocket", deferOutputAudio: false },
    { transport: "webrtc", deferOutputAudio: true },
  ]) {
    const client = new S2sRealtimeClient(options);
    const sent = [];
    const events = [];
    client._session = { sendAudio: (pcm) => sent.push(pcm) };
    client._status = "connected";
    client.addEventListener("audio-interrupted", () => events.push("interrupted"));
    client.addEventListener("user-turn-started", () => events.push("user-turn"));
    client.setAvatarOutputActive(true);
    const pcm = new ArrayBuffer(8);
    client._onMicChunk(pcm);
    client._onTransportEvent({ type: "input_audio_buffer.speech_started", item_id: "user", audio_start_ms: 0 });
    assert.deepEqual(sent, [pcm]);
    assert.deepEqual(events, ["interrupted", "user-turn"]);
    assert.equal(client.status, "user-speaking");
  }
});

test("text-only audio setup plays responses without acquiring microphone input", async () => {
  const previous = { AudioWorkletNode: globalThis.AudioWorkletNode, document: globalThis.document, requestAnimationFrame: globalThis.requestAnimationFrame };
  const modules = [];
  const context = {
    state: "running", destination: {},
    audioWorklet: { addModule: async (url) => modules.push(url) },
    createAnalyser: () => ({ frequencyBinCount: 128, connect() {} }),
    createMediaStreamSource: () => { throw new Error("microphone should not be used"); },
  };
  globalThis.AudioWorkletNode = class { constructor() { this.port = { postMessage() {} }; } connect() {} };
  globalThis.document = { documentElement: {} };
  globalThis.requestAnimationFrame = () => 1;
  try {
    const client = new S2sRealtimeClient({ transport: "websocket", textOnly: true, audioContext: context });
    await client._setupAudio();
    assert.equal(modules.length, 1);
    assert.match(modules[0], /audioPlayback\.js/);
    assert.ok(client._playbackNode);
  } finally {
    Object.assign(globalThis, previous);
  }
});

test("text messages enter processing and request exactly one response", () => {
  const client = new S2sRealtimeClient({ transport: "websocket", directUrl: "ws://unused" });
  const sent = [];
  client._transport = {
    sendEvent: (event) => sent.push(event),
    requestResponse: () => sent.push({ type: "response.create" }),
  };
  client._status = "connected";

  assert.throws(() => client.sendText("   ", "item-1"), /required/);
  client.sendText("你好", "item-1");
  assert.equal(client.status, "processing");
  assert.throws(() => client.sendText("again", "item-2"), /not ready/);
  assert.deepEqual(sent, [
    { type: "conversation.item.create", item: { id: "item-1", type: "message", role: "user", content: [{ type: "input_text", text: "你好" }] } },
    { type: "response.create" },
  ]);
});

test("a failed text response request restores the ready state", () => {
  const client = new S2sRealtimeClient({ transport: "websocket", directUrl: "ws://unused" });
  client._transport = { sendEvent() {}, requestResponse() { throw new Error("send failed"); } };
  client._status = "connected";
  assert.throws(() => client.sendText("hello", "item-1"), /send failed/);
  assert.equal(client.status, "connected");
});

test("the pinned SDK changes the live voice and explicitly clears all tools", async () => {
  globalThis.localStorage = { getItem() { return null; } };
  globalThis.OpenAIAgentsRealtime = realtime;

  const client = new S2sRealtimeClient({
    transport: "websocket",
    directUrl: "ws://unused",
    voice: "Aiden",
    instructions: "Initial instructions.",
    tools: [{
      type: "function",
      name: "lookup",
      description: "Look up a value.",
      parameters: { type: "object", properties: { query: { type: "string" } } },
    }],
    async executeTool() { return { output: "found" }; },
  });
  const sent = [];
  const transport = new realtime.OpenAIRealtimeWebSocket({ useInsecureApiKey: true });
  transport.sendEvent = (event) => sent.push(event);
  client._transport = transport;
  client._agent = client._buildAgent();
  client._session = new realtime.RealtimeSession(client._agent, {
    transport,
    model: "s2s-local",
    config: client._sessionConfig(),
    tracingDisabled: true,
  });
  transport.updateSessionConfig(await client._session.getInitialSessionConfig());

  client.updateSession({ voice: "Coral", instructions: "Updated instructions." });
  await waitFor(() => sent.length >= 2);
  const voiceUpdate = sent.at(-1)?.session;
  assert.equal(voiceUpdate?.audio?.output?.voice, "Coral");
  assert.equal(voiceUpdate?.instructions, "Updated instructions.");

  const beforeClear = sent.length;
  client.setTools([]);
  await waitFor(() => sent.length >= beforeClear + 2);
  assert.deepEqual(sent.at(-1), {
    type: "session.update",
    session: { type: "realtime", tools: [], tool_choice: "none" },
  });
});

test("a current transcription failure clears its item and resumes listening", () => {
  globalThis.localStorage = { getItem() { return null; } };
  globalThis.OpenAIAgentsRealtime = realtime;

  const client = new S2sRealtimeClient({
    transport: "websocket",
    directUrl: "ws://unused",
  });
  client._status = "processing";
  client._currentUserItemId = "item-current";
  client._userTranscriptByItem.set("item-current", "partial words");
  const statuses = [];
  const errors = [];
  client.addEventListener("status", (event) => statuses.push(event.detail.status));
  client.addEventListener("server-error", (event) => errors.push(event.detail.error.message));

  client._onTransportEvent({
    type: "conversation.item.input_audio_transcription.failed",
    item_id: "item-current",
    content_index: 0,
    error: { message: "transcription request timed out" },
  });

  assert.equal(client.status, "connected");
  assert.equal(client._currentUserItemId, "");
  assert.equal(client._userTranscriptByItem.has("item-current"), false);
  assert.deepEqual(statuses, ["connected"]);
  assert.deepEqual(errors, ["transcription request timed out"]);
});

test("an older transcription failure does not reset the current item", () => {
  globalThis.localStorage = { getItem() { return null; } };
  globalThis.OpenAIAgentsRealtime = realtime;

  const client = new S2sRealtimeClient({
    transport: "websocket",
    directUrl: "ws://unused",
  });
  client._status = "processing";
  client._currentUserItemId = "item-current";
  client._userTranscriptByItem.set("item-old", "old partial");
  client._userTranscriptByItem.set("item-current", "current partial");
  const errors = [];
  client.addEventListener("server-error", (event) => errors.push(event.detail.error.message));

  client._onTransportEvent({
    type: "conversation.item.input_audio_transcription.failed",
    item_id: "item-old",
    content_index: 0,
    error: { message: "old transcription failed" },
  });

  assert.equal(client.status, "processing");
  assert.equal(client._currentUserItemId, "item-current");
  assert.equal(client._userTranscriptByItem.has("item-old"), false);
  assert.equal(client._userTranscriptByItem.get("item-current"), "current partial");
  assert.deepEqual(errors, ["old transcription failed"]);
});
