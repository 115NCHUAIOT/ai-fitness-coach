// @ts-check

import { $ } from "../../shared/dom.js";

const AVATAR_FPS = 25;
const PCM_BYTES_PER_MS = 48;

/** @param {string} character @param {{avatar?: string}} [preset] */
export function avatarImageUrl(character, preset = {}) {
  const fallback = `assets/avatars/${encodeURIComponent(character)}.png`;
  const base = globalThis.location?.origin
    ? `${globalThis.location.origin}/`
    : new URL("../../../public/", import.meta.url);
  return new URL(preset.avatar || fallback, base).href;
}

/**
 * Keeps the character alive continuously and queues short lip-sync clips over
 * the idle stream. Rendering and playback run independently, so the next clip
 * can be prepared while the current one is playing.
 */
export class AvatarView {
  /** @param {{onState?: (state: "preparing" | "playing" | "idle") => void, attachAudio?: (stream: MediaStream) => void, detachAudio?: () => void}} [options] */
  constructor(options = {}) {
    /** @type {HTMLElement} */
    this.card = $("#avatar-card");
    /** @type {HTMLImageElement} */
    this.image = $("#avatar-image");
    /** @type {HTMLVideoElement} */
    this.idleVideo = $("#avatar-idle-video");
    /** @type {HTMLVideoElement} */
    this.speechVideo = $("#avatar-speech-video");
    /** @type {HTMLElement} */
    this.name = $("#avatar-name");
    /** @type {HTMLElement} */
    this.status = $("#avatar-status");
    this.enabled = false;
    this.liveConfigured = false;
    this.liveSession = null;
    this.liveFailed = false;
    this.mp4Available = false;
    this.idleStatus = "数字人服务不可用，显示角色照片";
    this.imageUnavailable = this.image.complete && !this.image.naturalWidth;
    this.image.addEventListener("load", () => this._setImageUnavailable(false));
    this.image.addEventListener("error", () => this._setImageUnavailable(true));
    this._setImageUnavailable(this.imageUnavailable);
    this.renderUnavailable = false;
    this.endClip = null;
    this.character = "xiaoqing";
    this.audioOutputId = "";
    this.sequence = 0;
    this.responseId = "";
    this.nextFrame = 0;
    this.pendingRenders = 0;
    this.streamEnded = true;
    this.playing = false;
    this.renderTail = Promise.resolve();
    /** @type {{url?: string, pcm: ArrayBuffer, fallback: (pcm: ArrayBuffer) => void}[]} */
    this.playbackQueue = [];
    /** @type {Set<AbortController>} */
    this.requests = new Set();
    this.onState = options.onState || (() => {});
    this.attachAudio = options.attachAudio || (() => { throw new Error("Avatar audio output unavailable"); });
    this.detachAudio = options.detachAudio || (() => {});

    this.idleVideo.addEventListener("loadeddata", () => {
      this.idleVideo.classList.add("ready");
      if (!this.renderUnavailable) this._setIdleStatus("本地数字人在线");
    });
    this.idleVideo.addEventListener("error", () => {
      this.idleVideo.classList.remove("ready");
      if (this.enabled) this._setIdleStatus("待机视频不可用，显示角色照片");
    });
  }

  /** Check the same-origin proxy before deferring WebSocket audio. */
  async checkBackend(configured, fetchImpl = globalThis.fetch, liveConfigured = false) {
    let available = false;
    if (configured) {
      try {
        const response = await fetchImpl("api/avatar/health", { cache: "no-store", signal: AbortSignal.timeout(6000) });
        if (response.ok) {
          const health = await response.json();
          available = health.status === "ready" && health.lipsyncModulePresent !== false;
        }
      } catch {
        // Static hosting and an unreachable proxy both use direct audio.
      }
    }
    this.mp4Available = available;
    this.liveConfigured = liveConfigured && typeof RTCPeerConnection !== "undefined";
    this.setEnabled(available || this.liveConfigured);
    return this.enabled;
  }

  _setImageUnavailable(unavailable) {
    this.imageUnavailable = unavailable;
    this.image.hidden = unavailable;
    this._showStatus(this.activityStatus || this.idleStatus);
  }

  _showStatus(message) {
    this.activityStatus = message;
    this.status.textContent = this.imageUnavailable ? `角色照片不可用 · ${message}` : message;
  }

  _setIdleStatus(message) {
    this.idleStatus = message;
    if (!this.playing && !this.pendingRenders) this._showStatus(message);
  }

  /** @param {boolean} enabled */
  setEnabled(enabled) {
    this.enabled = enabled;
    this.card.classList.toggle("avatar-enabled", enabled);
    if (enabled && this.mp4Available) this._loadIdleVideo();
    else {
      this._unloadIdleVideo();
      this._setIdleStatus("数字人服务不可用，显示角色照片");
    }
  }

  /** @param {string} character @param {{label?: string, avatar?: string}} [preset] */
  setCharacter(character, preset = {}) {
    this.cancel();
    this.character = character || "xiaoqing";
    this.card.dataset.character = this.character;
    const source = avatarImageUrl(this.character, preset);
    if (this.image.src !== source) {
      this._setImageUnavailable(false);
      this.image.src = source;
    }
    this.image.alt = (preset.label || this.character).split("·")[0].trim();
    this.name.textContent = this.image.alt;
    if (this.enabled && this.mp4Available) this._loadIdleVideo();
  }

  /** @param {string} deviceId */
  setAudioOutput(deviceId) {
    this.audioOutputId = deviceId || "";
  }

  /**
   * Queue one short TTS audio chunk. The render requests stay ordered because
   * each chunk continues from the frame where the preceding one ended.
   * @param {{audio: Blob, pcm: ArrayBuffer, responseId: string, chunkIndex?: number}} detail
   * @param {(pcm: ArrayBuffer) => void} fallback
   */
  renderChunk(detail, fallback) {
    if (!this.enabled) {
      fallback(detail.pcm);
      return;
    }

    if (detail.responseId !== this.responseId) {
      this.cancel();
      this.responseId = detail.responseId;
      this.streamEnded = false;
      this.nextFrame = Math.max(0, Math.floor((this.idleVideo.currentTime || 0) * AVATAR_FPS));
    }

    const sequence = this.sequence;
    this.pendingRenders += 1;
    this.card.classList.add("preparing-speech");
    this._showStatus(this.renderUnavailable ? this.idleStatus : this.playing ? "正在说话" : "正在准备第一段口型");
    if (!this.playing && !this.renderUnavailable) this.onState("preparing");

    this.renderTail = this.renderTail
      .catch(() => {})
      .then(() => this._renderOne(detail, fallback, sequence))
      .finally(() => {
        if (sequence !== this.sequence) return;
        this.pendingRenders = Math.max(0, this.pendingRenders - 1);
        if (this.pendingRenders === 0) this.card.classList.remove("preparing-speech");
        this._settleIfIdle();
      });
  }

  /** @param {string} responseId */
  finishResponse(responseId) {
    if (responseId !== this.responseId) return;
    this.streamEnded = true;
    this._settleIfIdle();
  }

  /** @param {{audio: Blob, pcm: ArrayBuffer}} detail @param {(pcm: ArrayBuffer) => void} fallback @param {number} sequence */
  async _renderOne(detail, fallback, sequence) {
    if (sequence !== this.sequence) return;
    if (this.liveConfigured && !this.liveFailed) {
      try {
        await this._sendLiveAudio(detail.audio, sequence);
        return;
      } catch (error) {
        if (sequence !== this.sequence) return;
        console.warn("[avatar] LiveTalking failed, falling back:", error);
        this.liveFailed = true;
        this._closeLive();
      }
    }
    if (!this.mp4Available || this.renderUnavailable) {
      this.playbackQueue.push({ pcm: detail.pcm, fallback });
      void this._pumpPlayback(sequence);
      return;
    }

    const request = new AbortController();
    this.requests.add(request);
    try {
      const response = await fetch(
        `api/avatar/lipsync?character=${encodeURIComponent(this.character)}&start_frame=${this.nextFrame}`,
        {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: detail.audio,
          signal: request.signal,
        },
      );
      if (!response.ok) throw new Error((await response.text()) || `HTTP ${response.status}`);
      const videoBlob = await response.blob();
      if (sequence !== this.sequence) return;
      const nextFrame = response.headers.get("x-avatar-next-frame");
      if (nextFrame !== null && /^\d+$/.test(nextFrame)) {
        const frame = Number(nextFrame);
        if (Number.isSafeInteger(frame)) this.nextFrame = frame;
      }
      this.playbackQueue.push({ url: URL.createObjectURL(videoBlob), pcm: detail.pcm, fallback });
    } catch (error) {
      if (request.signal.aborted || sequence !== this.sequence) return;
      console.warn("[avatar] chunk render failed, falling back to audio:", error);
      this.renderUnavailable = true;
      this.idleStatus = "口型服务不可用，继续播放语音";
      this._showStatus(this.idleStatus);
      this.playbackQueue.push({ pcm: detail.pcm, fallback });
    } finally {
      this.requests.delete(request);
    }
    void this._pumpPlayback(sequence);
  }

  async _sendLiveAudio(audio, sequence) {
    if (this.liveSession && ["failed", "closed", "disconnected"].includes(this.liveSession.pc.connectionState)) throw new Error("WebRTC disconnected");
    if (!this.liveSession) await this._openLive(sequence);
    if (sequence !== this.sequence || !this.liveSession) return;
    const response = await fetch(`api/livetalking/audio?sessionid=${encodeURIComponent(this.liveSession.id)}`, {
      method: "POST", headers: { "Content-Type": "audio/wav" }, body: audio,
      signal: this.liveSession.abort.signal,
    });
    if (!response.ok) throw new Error("LiveTalking audio failed");
    this.onState("playing");
  }

  async _openLive(sequence) {
    const pc = new RTCPeerConnection({ iceServers: [] });
    const abort = new AbortController();
    const session = { pc, abort, id: null };
    this.liveSession = session;
    pc.addTransceiver("audio", { direction: "recvonly" });
    pc.addTransceiver("video", { direction: "recvonly" });
    const stream = new MediaStream();
    let readyResolve, readyReject;
    const ready = new Promise((resolve, reject) => { readyResolve = resolve; readyReject = reject; });
    pc.ontrack = (event) => {
      stream.addTrack(event.track);
      if (stream.getAudioTracks().length && stream.getVideoTracks().length) readyResolve();
    };
    pc.onconnectionstatechange = () => {
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) readyReject(new Error("WebRTC disconnected"));
    };
    ready.catch(() => {});
    const timeout = setTimeout(() => readyReject(new Error("WebRTC timed out")), 10000);
    try {
      await pc.setLocalDescription(await pc.createOffer());
      if (pc.iceGatheringState !== "complete") await new Promise((resolve, reject) => {
        const done = () => { if (pc.iceGatheringState === "complete") { pc.removeEventListener("icegatheringstatechange", done); resolve(); } };
        pc.addEventListener("icegatheringstatechange", done);
        abort.signal.addEventListener("abort", () => reject(new Error("cancelled")), { once: true });
        setTimeout(() => reject(new Error("ICE gathering timed out")), 10000);
        done();
      });
      const response = await fetch("api/livetalking/offer", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(pc.localDescription), signal: abort.signal,
      });
      if (!response.ok) throw new Error("LiveTalking offer failed");
      const answer = await response.json();
      session.id = answer.sessionid;
      if (sequence !== this.sequence) { this._interruptLive(session.id); throw new Error("cancelled"); }
      if (session.id == null || answer.type !== "answer" || !answer.sdp) throw new Error("Invalid answer");
      await pc.setRemoteDescription({ type: answer.type, sdp: answer.sdp });
      await ready;
      if (sequence !== this.sequence) throw new Error("cancelled");
      this.speechVideo.srcObject = stream;
      this.speechVideo.muted = true;
      this.attachAudio(stream);
      await this.speechVideo.play();
      if (sequence !== this.sequence) throw new Error("cancelled");
      this.speechVideo.classList.add("playing");
    } finally { clearTimeout(timeout); }
  }

  _interruptLive(id) {
    if (id == null) return;
    void fetch("api/livetalking/interrupt", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sessionid: id }), keepalive: true }).catch(() => {});
  }

  _closeLive() {
    const session = this.liveSession;
    this.liveSession = null;
    if (!session) return;
    session.abort.abort();
    this.detachAudio();
    this._interruptLive(session.id);
    session.pc.close();
    this.speechVideo.srcObject = null;
    this.speechVideo.classList.remove("playing");
  }

  /** @param {number} sequence */
  async _pumpPlayback(sequence) {
    if (this.playing || sequence !== this.sequence) return;
    this.playing = true;
    try {
      while (this.playbackQueue.length && sequence === this.sequence) {
        const clip = this.playbackQueue.shift();
        if (!clip) continue;
        if (clip.url) {
          try {
            await this._playSpeechClip(clip.url, sequence, clip.fallback, clip.pcm);
          } finally {
            URL.revokeObjectURL(clip.url);
          }
        } else {
          this.speechVideo.classList.remove("playing");
          this.onState("playing");
          clip.fallback(clip.pcm);
          await new Promise((resolve) => setTimeout(resolve, clip.pcm.byteLength / PCM_BYTES_PER_MS));
        }
      }
    } finally {
      if (sequence === this.sequence) {
        this.playing = false;
        this.speechVideo.classList.remove("playing");
        this._settleIfIdle();
      }
    }
  }

  /**
   * 播放口型短片（影片自帶聲音）。
   * iOS Safari 會擋掉「非使用者手勢觸發的帶音訊播放」→ 這裡若 play() 被拒，
   * 就退回用 AudioContext 播同一段 PCM 音訊，至少讓使用者聽得到回覆。
   * @param {string} url @param {number} sequence
   * @param {((pcm: ArrayBuffer) => void) | null} fallback @param {ArrayBuffer | null} pcm
   */
  async _playSpeechClip(url, sequence, fallback = null, pcm = null) {
    const video = this.speechVideo;
    video.src = url;
    video.currentTime = 0;
    video.muted = false;
    let fallbackPlayed = false;
    const ended = new Promise((resolve) => {
      this.endClip = (event) => {
        video.removeEventListener("ended", this.endClip);
        video.removeEventListener("error", this.endClip);
        this.endClip = null;
        resolve(event?.type);
      };
      video.addEventListener("ended", this.endClip);
      video.addEventListener("error", this.endClip);
    });
    try {
      if (typeof video.setSinkId === "function") await video.setSinkId(this.audioOutputId);
      if (sequence !== this.sequence) return;
      await video.play();
    } catch {
      if (sequence !== this.sequence) return;
      video.muted = true;
      if (fallback && pcm) {
        this.onState("playing");
        fallback(pcm);
        fallbackPlayed = true;
      }
      try {
        await video.play();
      } catch {
        if (sequence !== this.sequence) return;
        video.classList.remove("playing");
        this._showStatus("口型画面不可用，继续播放语音");
        this.endClip?.();
        if (pcm) await new Promise((resolve) => setTimeout(resolve, pcm.byteLength / PCM_BYTES_PER_MS));
        return;
      }
    }
    if (sequence !== this.sequence) return;
    video.classList.add("playing");
    this._showStatus("正在说话");
    this.onState("playing");
    const result = await ended;
    if (result === "error" && sequence === this.sequence && !fallbackPlayed && fallback && pcm) {
      video.classList.remove("playing");
      this._showStatus("口型画面不可用，继续播放语音");
      fallback(pcm);
      await new Promise((resolve) => setTimeout(resolve, pcm.byteLength / PCM_BYTES_PER_MS));
    }
  }

  cancel() {
    this.sequence += 1;
    this._closeLive();
    this.liveFailed = false;
    this.endClip?.();
    this.renderUnavailable = false;
    for (const request of this.requests) request.abort();
    this.requests.clear();
    for (const clip of this.playbackQueue) if (clip.url) URL.revokeObjectURL(clip.url);
    this.playbackQueue = [];
    this.renderTail = Promise.resolve();
    this.pendingRenders = 0;
    this.streamEnded = true;
    this.responseId = "";
    this.playing = false;
    this.card.classList.remove("preparing-speech");
    this.speechVideo.pause();
    this.speechVideo.classList.remove("playing");
    this.speechVideo.removeAttribute("src");
    this.speechVideo.load();
    this._showStatus(this.idleStatus);
    this.onState("idle");
  }

  _loadIdleVideo() {
    const url = `api/avatar/idle/${encodeURIComponent(this.character)}?v=idle-stream-v8`;
    if (this.idleVideo.getAttribute("src") === url) return;
    this.idleVideo.classList.remove("ready");
    this._setIdleStatus("正在加载待机画面");
    this.idleVideo.src = url;
    this.idleVideo.load();
    void this.idleVideo.play().catch(() => {
      // The video is muted, so modern browsers normally allow autoplay. A
      // user gesture from starting the call gives us another chance later.
    });
  }

  _unloadIdleVideo() {
    this.idleVideo.pause();
    this.idleVideo.classList.remove("ready");
    this.idleVideo.removeAttribute("src");
    this.idleVideo.load();
  }

  _settleIfIdle() {
    if (this.pendingRenders || this.playing || this.playbackQueue.length || !this.streamEnded) return;
    this.card.classList.remove("preparing-speech");
    this._showStatus(this.idleStatus);
    this.onState("idle");
  }
}
