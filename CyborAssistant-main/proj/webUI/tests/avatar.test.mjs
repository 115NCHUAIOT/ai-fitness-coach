import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";
import test from "node:test";

import { AvatarView, avatarImageUrl } from "../src/features/avatar/avatar.js";
import { S2sRealtimeClient } from "../src/features/realtime/client.js";

class Element extends EventTarget {
  classList = { add() {}, remove() {}, toggle() {} };
  dataset = {};

  removeAttribute(name) { delete this[name]; }
  getAttribute(name) { return this[name]; }
  load() {}
  pause() {}
  async play() {}
}

function makeView(t, options = {}) {
  const elements = new Map();
  t.mock.method(globalThis, "fetch", async () => {
    assert.fail("Tests must supply a mock response");
  });
  const previous = globalThis.document;
  globalThis.document = {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, new Element());
      return elements.get(selector);
    },
  };
  t.after(() => {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  });
  return new AvatarView(options);
}

test("each preset selects its own existing portrait in the card and picker", async (t) => {
  const view = makeView(t);
  const presets = JSON.parse(await readFile(new URL("../public/characters.json", import.meta.url)));
  for (const [id, name] of Object.entries({ xiaoqing: "小晴", xiaoye: "小夜", xiaorou: "小柔" })) {
    view.setCharacter(id, presets[id]);
    const expected = new URL(`../public/assets/avatars/${id}.png`, import.meta.url);
    assert.equal(view.image.src, expected.href);
    assert.equal(avatarImageUrl(id, presets[id]), expected.href);
    assert.equal(avatarImageUrl(id), expected.href);
    assert.equal(view.image.alt, name);
    assert.equal(view.card.dataset.character, id);
    await access(expected);
  }
  view.image.dispatchEvent(new Event("error"));
  assert.equal(view.image.hidden, true);
  assert.match(view.status.textContent, /角色照片不可用/);
  view.setCharacter("xiaoqing", presets.xiaoqing);
  assert.equal(view.image.hidden, false);
  assert.doesNotMatch(view.status.textContent, /角色照片不可用/);
});

test("a configured but unreachable avatar keeps the portrait and uses direct audio", async (t) => {
  const view = makeView(t);
  view.setCharacter("xiaoye");
  const photo = view.image.src;
  const available = await view.checkBackend(true, async (path) => {
    assert.equal(path, "api/avatar/health");
    return { ok: false, status: 503 };
  });
  assert.equal(available, false);
  assert.equal(view.enabled, false);
  assert.equal(view.image.src, photo);
  assert.equal(view.idleVideo.src, undefined);
  assert.match(view.status.textContent, /数字人服务不可用/);

  const pcm = new ArrayBuffer(48);
  const played = [];
  view.renderChunk({ pcm, audio: new Blob(), responseId: "response" }, (chunk) => played.push(chunk));
  assert.deepEqual(played, [pcm]);
});

test("a failed lip-sync request plays every deferred chunk once", async (t) => {
  const view = makeView(t);
  await view.checkBackend(true, async () => ({ ok: true, json: async () => ({ status: "ready" }) }));
  const fetchMock = t.mock.method(globalThis, "fetch", async () => ({ ok: false, text: async () => "Unavailable" }));
  t.mock.method(console, "warn", () => {});
  const chunks = [new ArrayBuffer(48), new ArrayBuffer(96)];
  const played = [];
  await new Promise((resolve) => {
    for (const pcm of chunks) {
      view.renderChunk({ pcm, audio: new Blob(), responseId: "response" }, (chunk) => {
        played.push(chunk);
        if (played.length === chunks.length) resolve();
      });
    }
    view.finishResponse("response");
  });
  assert.deepEqual(played, chunks);
  assert.equal(fetchMock.mock.callCount(), 1);
  assert.match(view.status.textContent, /继续播放语音/);
  view.cancel();
});

test("a lip-sync response can wrap the next frame back to zero", async (t) => {
  const view = makeView(t);
  view.mp4Available = true;
  view.nextFrame = 42;
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    requests.push(url);
    return new Response(new Blob(["video"]), {
      headers: { "x-avatar-next-frame": requests.length === 1 ? "0" : "1" },
    });
  });
  t.mock.method(view, "_pumpPlayback", async () => {});
  const detail = { audio: new Blob(), pcm: new ArrayBuffer(48) };
  await view._renderOne(detail, () => {}, view.sequence);
  assert.equal(view.nextFrame, 0);
  await view._renderOne(detail, () => {}, view.sequence);
  assert.match(requests[1], /start_frame=0$/);
  view.cancel();
});

test("a blocked video uses PCM once and the next clip can play with sound", async (t) => {
  const view = makeView(t);
  const pcm = new ArrayBuffer(48);
  let fallbackCalls = 0;
  const attempts = [];
  view.speechVideo.play = async function () {
    attempts.push(this.muted);
    if (attempts.length <= 2) throw new Error("playback blocked");
    queueMicrotask(() => this.dispatchEvent(new Event("ended")));
  };
  const fallback = () => { fallbackCalls += 1; };
  await view._playSpeechClip("blob:first", view.sequence, fallback, pcm);
  await view._playSpeechClip("blob:second", view.sequence, fallback, pcm);
  assert.deepEqual(attempts, [false, true, false]);
  assert.equal(fallbackCalls, 1);
});

test("a video error after playback starts falls back to PCM once", async (t) => {
  const view = makeView(t);
  let calls = 0;
  view.speechVideo.play = async function () {
    setTimeout(() => this.dispatchEvent(new Event("error")), 0);
  };
  await view._playSpeechClip("blob:broken", view.sequence, () => { calls += 1; }, new ArrayBuffer(48));
  assert.equal(calls, 1);
  assert.match(view.status.textContent, /继续播放语音/);
});

test("a video error after autoplay fallback does not play PCM twice", async (t) => {
  const view = makeView(t);
  let calls = 0;
  let attempts = 0;
  view.speechVideo.play = async function () {
    if (++attempts === 1) throw new Error("autoplay blocked");
    setTimeout(() => this.dispatchEvent(new Event("error")), 0);
  };
  await view._playSpeechClip("blob:broken", view.sequence, () => { calls += 1; }, new ArrayBuffer(48));
  assert.equal(calls, 1);
});

test("LiveTalking sends chunks in order without PCM and interrupts on cancel", async (t) => {
  const calls = [];
  const client = new S2sRealtimeClient({ transport: "websocket" });
  const destination = {};
  client._ctx = { state: "running", destination, createMediaStreamSource(stream) {
    assert.equal(stream.getAudioTracks().length, 1);
    return { connect(target) { assert.equal(target, destination); calls.push("attach"); }, disconnect() { calls.push("detach"); } };
  } };
  const view = makeView(t, { attachAudio: (stream) => client.attachAvatarAudio(stream), detachAudio: () => client.detachAvatarAudio() });
  view.speechVideo.play = async function () { assert.equal(this.muted, true); };
  const previousPC = globalThis.RTCPeerConnection;
  const previousStream = globalThis.MediaStream;
  globalThis.MediaStream = class {
    tracks = [];
    addTrack(track) { this.tracks.push(track); }
    getAudioTracks() { return this.tracks.filter((t) => t.kind === "audio"); }
    getVideoTracks() { return this.tracks.filter((t) => t.kind === "video"); }
  };
  globalThis.RTCPeerConnection = class {
    iceGatheringState = "complete";
    constructor(config) { assert.deepEqual(config.iceServers, []); }
    addTransceiver(kind, options) { assert.equal(options.direction, "recvonly"); }
    async createOffer() { return { type: "offer", sdp: "offer" }; }
    async setLocalDescription(value) { this.localDescription = value; }
    async setRemoteDescription() { this.ontrack({ track: { kind: "audio" } }); this.ontrack({ track: { kind: "video" } }); }
    close() { calls.push("close"); }
  };
  t.after(() => { globalThis.RTCPeerConnection = previousPC; globalThis.MediaStream = previousStream; });
  t.mock.method(globalThis, "fetch", async (url, options) => {
    calls.push(url);
    if (url.endsWith("offer")) return new Response(JSON.stringify({ type: "answer", sdp: "answer", sessionid: "abc" }));
    return new Response('{}');
  });
  await view.checkBackend(false, globalThis.fetch, true);
  let fallback = 0;
  view.renderChunk({ audio: new Blob(["1"]), pcm: new ArrayBuffer(48), responseId: "r" }, () => fallback++);
  view.renderChunk({ audio: new Blob(["2"]), pcm: new ArrayBuffer(48), responseId: "r" }, () => fallback++);
  await view.renderTail;
  assert.deepEqual(calls.slice(0, 4), ["api/livetalking/offer", "attach", "api/livetalking/audio?sessionid=abc", "api/livetalking/audio?sessionid=abc"]);
  assert.equal(fallback, 0);
  view.cancel();
  assert.ok(calls.includes("api/livetalking/interrupt"));
  assert.ok(calls.includes("close"));
  assert.equal(calls.filter((call) => call === "detach").length, 1);
  assert.equal(view.speechVideo.srcObject, null);
});

test("LiveTalking audio routing failure closes the peer and falls back", async (t) => {
  let detached = 0;
  const view = makeView(t, { attachAudio: () => { throw new Error("audio unavailable"); }, detachAudio: () => detached++ });
  const previousPC = globalThis.RTCPeerConnection;
  const previousStream = globalThis.MediaStream;
  globalThis.MediaStream = class {
    tracks = [];
    addTrack(track) { this.tracks.push(track); }
    getAudioTracks() { return this.tracks.filter((track) => track.kind === "audio"); }
    getVideoTracks() { return this.tracks.filter((track) => track.kind === "video"); }
  };
  let closed = false;
  globalThis.RTCPeerConnection = class {
    iceGatheringState = "complete";
    addTransceiver() {}
    async createOffer() { return {}; }
    async setLocalDescription(value) { this.localDescription = value; }
    async setRemoteDescription() { this.ontrack({ track: { kind: "audio" } }); this.ontrack({ track: { kind: "video" } }); }
    close() { closed = true; }
  };
  t.after(() => { globalThis.RTCPeerConnection = previousPC; globalThis.MediaStream = previousStream; });
  t.mock.method(globalThis, "fetch", async (url) => {
    if (url.endsWith("offer")) return new Response(JSON.stringify({ type: "answer", sdp: "answer", sessionid: "abc" }));
    assert.equal(url, "api/livetalking/interrupt");
    return new Response('{}');
  });
  t.mock.method(console, "warn", () => {});
  await view.checkBackend(false, globalThis.fetch, true);
  let played = 0;
  view.renderChunk({ audio: new Blob(), pcm: new ArrayBuffer(48), responseId: "r" }, () => played++);
  await view.renderTail;
  assert.equal(played, 1);
  assert.equal(detached, 1);
  assert.equal(closed, true);
  assert.equal(view.speechVideo.srcObject, null);
  view.cancel();
});

test("LiveTalking setup failure falls back to PCM once per chunk", async (t) => {
  const view = makeView(t);
  const previous = globalThis.RTCPeerConnection;
  globalThis.RTCPeerConnection = class {};
  t.after(() => { globalThis.RTCPeerConnection = previous; });
  t.mock.method(view, "_openLive", async () => { throw new Error("offline"); });
  t.mock.method(console, "warn", () => {});
  await view.checkBackend(false, globalThis.fetch, true);
  const played = [];
  for (const pcm of [new ArrayBuffer(48), new ArrayBuffer(48)]) view.renderChunk({ audio: new Blob(), pcm, responseId: "r" }, (p) => played.push(p));
  await view.renderTail;
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(played.length, 2);
  view.cancel();
});
