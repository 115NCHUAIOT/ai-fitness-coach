// @ts-check
/**
 * Minimal voice conversation app, talking to a Hugging Face speech-to-speech
 * backend over **WebSocket** or **WebRTC**.
 *
 * Click the orb -> we ask for the mic, connect (WS dial, or SDP handshake via
 * the /api/calls proxy), push session.update + mic audio, play back the TTS
 * audio. The orb visually reflects the live state (idle, connecting,
 * listening, user-speaking, processing, ai-speaking).
 *
 * One adapter drives the official Agents SDK RealtimeSession over either stock
 * transport. WebRTC is offered only in env-pinned direct mode (the /api/calls
 * proxy forwards exclusively to SPEECH_TO_SPEECH_URL); LB mode and user-typed
 * URLs stay on WebSocket.
 *
 * @typedef {"idle" | "connecting" | "queued" | "your-turn" | "listening" | "user-speaking" | "processing" | "ai-speaking" | "error"} AppState
 * @typedef {S2sRealtimeClient} RealtimeClient
 */

// @ts-expect-error Browser module URLs include a cache key; the static server resolves the file path.
import { S2sRealtimeClient } from "./features/realtime/client.js?v=avatar-output-guard-v1";
import { $, truncateError, DEBUG } from "./shared/dom.js";
import { ChatView } from "./features/chat/chat.js";
import { Account } from "./features/account/account.js";
import { AvatarView, avatarImageUrl } from "./features/avatar/avatar.js?v=livetalking-audio-v2";
import { fetchBlockchainPublicSummary } from "./features/blockchain/publicSummary.mjs";
import { TextFallback } from "./features/textFallback/textFallback.js";
import { PortraitReaction, bindPortraitPointer } from "./features/avatar/portraitReaction.js";
// @ts-expect-error Version query keeps the route policy update fresh in the browser cache.
import { sessionInstructions, textPrompt } from "./features/conversation/prompts.js?v=route-direct-v4";

const DEFAULT_VOICE = "Serena";
const DEFAULT_INSTRUCTIONS = "你正在进行简短自然的中文语音对话。";
const STORAGE_KEYS = {
  // Direct s2s server URL, used only when the deploy has no LOAD_BALANCER_URL
  // (in LB mode the browser never learns the LB address — it POSTs /api/session).
  directUrl: "s2s.ws.directUrl",
  character: "s2s.character",
  voice: "s2s.ws.voice",
  instructions: "s2s.ws.instructions",
  // v2：本地 gemma-3-12b 的工具呼叫不穩（只發出 function_call、回覆文字是空的 →
  // 使用者只會聽到一句無關的罐頭語音），所以重置成預設關閉。
  tools: "s2s.ws.tools.v2",
  searchKey: "s2s.ws.searchKey",
  // v2 resets the old enabled-by-default gate. Voice capture must work before
  // users opt into room-noise filtering.
  // v3 clears an overly aggressive value saved by the earlier radial control.
  // A stored -3 dB threshold makes an apparently live microphone transmit
  // near-silence, so upgrades start once from the safe Off position.
  noiseGate: "s2s.ws.noiseGate.v3",
  // "ws" | "webrtc". Not under the historical "s2s.ws." prefix — it selects
  // between the transports rather than configuring the WS one.
  transport: "s2s.transport",
  audioInputId: "s2s.audio.inputId",
  audioOutputId: "s2s.audio.outputId",
};

// ── Noise gate ──────────────────────────────────────────────────────────────
// The Settings cursor sets the gate's open threshold in dBFS. Its leftmost
// position is an OFF detent (gate disabled, pure passthrough); the rest of the
// travel is the active threshold. The cursor shares the meter's dB axis, so the
// handle sits on the level bar — raise it until room noise stops lighting it up.
// The slider range IS the shared axis: the live meter fill and the threshold
// thumb both map across [GATE_OFF_DB, GATE_MAX_DB], so the thumb sits exactly
// where the gate cuts on the same scale as the level bar.
const GATE_OFF_DB = -66; // slider minimum = off / bottom of the meter axis
const GATE_MAX_DB = -3; // slider maximum = most aggressive / top of the meter axis
const GATE_DEFAULT_DB = GATE_OFF_DB; // first-run default: pure mic passthrough

/** @param {number} thresholdDb @returns {import("./features/realtime/client.js").NoiseGate} */
function gateParams(thresholdDb) {
  return { enabled: thresholdDb > GATE_OFF_DB, thresholdDb };
}

// ── Tools ─────────────────────────────────────────────────────────────────
// Function tools we declare to the backend. The model decides when to call
// one; the executor below runs it and returns the result (see runTool).
/** @type {Record<string, import("./features/realtime/client.js").ToolDef>} */
const TOOL_DEFS = {
  web_search: {
    type: "function",
    name: "web_search",
    description:
      "Search the web for current or factual information you don't already know " +
      "(news, prices, facts, documentation). Returns the top results with titles, " +
      "snippets and URLs.",
    parameters: {
      type: "object",
      properties: { query: { type: "string", description: "The search query." } },
      required: ["query"],
    },
  },
  camera_snapshot: {
    type: "function",
    name: "camera_snapshot",
    description:
      "Capture the current frame from the user's webcam so you can see what they " +
      "are showing you. Use it whenever the user refers to something visual or " +
      "asks you to look.",
    parameters: { type: "object", properties: {}, required: [] },
  },
  get_current_weather: {
    type: "function",
    name: "get_current_weather",
    description: "取得使用者目前實際位置的天氣。只有在使用者明確詢問當地天氣時呼叫；座標由瀏覽器定位取得，不要猜座標。",
    parameters: { type: "object", properties: {}, required: [] },
  },
  find_nearby_facilities: {
    type: "function",
    name: "find_nearby_facilities",
    description: "查詢使用者目前實際位置附近的公廁與便利商店。只有使用者明確詢問附近設施時呼叫；不要猜座標。",
    parameters: { type: "object", properties: {}, required: [] },
  },
  plan_running_route: {
    type: "function",
    name: "plan_running_route",
    description: "使用者一提到跑步距離、時間或目的地就立即規劃慢跑路線並取得沿路天氣。至少採用已提供的一項目標；不可詢問是否要跑，也不可重問已提供的距離、時間或目的地。只提供時間且沒有配速時，以預設每公里6分鐘換算並告知；不要猜座標。departure_at 可省略表示現在出發。",
    parameters: {
      type: "object",
      properties: {
        distance_km: { type: "number", description: "使用者明確要求的目標公里數，0.5 到 21.1。" },
        destination: { type: "string", minLength: 1, maxLength: 160, description: "使用者指定的目的地名稱或地址。" },
        duration_minutes: { type: "number", exclusiveMinimum: 0, maximum: 720, description: "跑步時間（分鐘），未提供配速時以每公里 6 分鐘換算。" },
        departure_at: { type: "string", description: "可選 ISO-8601 出發時間（含時區）。" },
      },
      required: [],
      anyOf: [{required: ["distance_km"]}, {required: ["duration_minutes"]}, {required: ["destination"]}],
      additionalProperties: false,
    },
  },
};

/** Longest edge of the snapshot sent to the VLM, in px (keeps payload sane). */
const SNAPSHOT_MAX_EDGE = 768;
const SNAPSHOT_QUALITY = 0.7;
// Over WebRTC the snapshot travels inside ONE data-channel message, and SCTP
// messages above the negotiated max (64 KiB on the aiortc side) fail to send.
// Budget for the data-URL portion, leaving headroom for the JSON envelope.
const SNAPSHOT_DC_BUDGET_CHARS = 60_000;
// Re-encode ladder walked until the frame fits the budget: quality first
// (cheap wins), then resolution. The last rung is ~15–25 KB for any content,
// so a frame that "fits" is deterministic, not content-dependent luck.
const SNAPSHOT_LADDER = /** @type {[number, number][]} */ ([
  [SNAPSHOT_MAX_EDGE, SNAPSHOT_QUALITY],
  [SNAPSHOT_MAX_EDGE, 0.5],
  [640, 0.45],
  [512, 0.4],
  [448, 0.35],
  [384, 0.3],
]);

function loadSettings() {
  return {
    directUrl: localStorage.getItem(STORAGE_KEYS.directUrl) || "",
    character: localStorage.getItem(STORAGE_KEYS.character) || "xiaoqing",
    voice: localStorage.getItem(STORAGE_KEYS.voice) || DEFAULT_VOICE,
    instructions: localStorage.getItem(STORAGE_KEYS.instructions) || DEFAULT_INSTRUCTIONS,
    noiseGate: loadGateThreshold(),
    // Default WebSocket: the proven path stays the first-run experience.
    transport: localStorage.getItem(STORAGE_KEYS.transport) === "webrtc" ? "webrtc" : "ws",
    audioInputId: localStorage.getItem(STORAGE_KEYS.audioInputId) || "",
    audioOutputId: localStorage.getItem(STORAGE_KEYS.audioOutputId) || "",
  };
}

/** Stored gate threshold (dBFS), clamped to the slider range. Defaults to a
 * disabled gate (GATE_DEFAULT_DB) when the user hasn't set one yet. */
function loadGateThreshold() {
  const stored = localStorage.getItem(STORAGE_KEYS.noiseGate);
  // getItem returns null when unset, and Number(null) === 0 (finite!), so guard
  // the missing/empty case explicitly before coercing — otherwise the default
  // never fires and 0 clamps to the slider max.
  if (stored === null || stored === "") return GATE_DEFAULT_DB;
  const raw = Number(stored);
  if (!Number.isFinite(raw)) return GATE_DEFAULT_DB;
  return Math.min(GATE_MAX_DB, Math.max(GATE_OFF_DB, Math.round(raw)));
}

/** @param {ReturnType<typeof loadSettings>} s */
function saveSettings(s) {
  localStorage.setItem(STORAGE_KEYS.directUrl, s.directUrl);
  localStorage.setItem(STORAGE_KEYS.character, s.character || "");
  localStorage.setItem(STORAGE_KEYS.voice, s.voice);
  localStorage.setItem(STORAGE_KEYS.instructions, s.instructions);
  localStorage.setItem(STORAGE_KEYS.noiseGate, String(s.noiseGate));
  localStorage.setItem(STORAGE_KEYS.transport, s.transport);
  localStorage.setItem(STORAGE_KEYS.audioInputId, s.audioInputId || "");
  localStorage.setItem(STORAGE_KEYS.audioOutputId, s.audioOutputId || "");
}

/** @returns {{ web_search: boolean, camera_snapshot: boolean }} */
function loadTools() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEYS.tools) || "{}");
    // Companion tools are opt-in. The local voice path works without external
    // search credentials or webcam permission.
    return {
      web_search: raw.web_search ?? false,
      camera_snapshot: raw.camera_snapshot ?? false,
    };
  } catch {
    return { web_search: false, camera_snapshot: false };
  }
}

function saveTools() {
  localStorage.setItem(STORAGE_KEYS.tools, JSON.stringify(toolsEnabled));
}

/** @type {Record<AppState, { caption: string; disabled: boolean }>} */
const STATE_VIEWS = {
  idle:            { caption: "Tap to start",  disabled: false },
  connecting:      { caption: "Connecting",    disabled: true  },
  queued:          { caption: "Finding you a spot…", disabled: true },
  "your-turn":     { caption: "You're up! 🎉", disabled: true  },
  listening:       { caption: "",              disabled: false },
  "user-speaking": { caption: "",              disabled: false },
  processing:      { caption: "",              disabled: false },
  "ai-speaking":   { caption: "",              disabled: false },
  error:           { caption: "Tap to retry",  disabled: false },
};

/** @type {Record<AppState, string>} */
const STATE_CLASS = {
  idle: "state-idle",
  connecting: "state-connecting",
  queued: "state-queued",
  "your-turn": "state-your-turn",
  listening: "state-listening",
  "user-speaking": "state-user-speaking",
  processing: "state-processing",
  "ai-speaking": "state-ai-speaking",
  error: "state-error",
};

/** @type {ReadonlySet<AppState>} */
const LIVE_STATES = new Set(["listening", "user-speaking", "processing", "ai-speaking"]);

/** @type {HTMLButtonElement} */
const circleBtn = $("#main-circle");
/** @type {HTMLParagraphElement} */
const circleCaption = $("#circle-caption");
/** @type {HTMLParagraphElement} */
const circleSubcaption = $("#circle-subcaption");
/** @type {HTMLElement} */
const orbWrap = $(".orb-wrap");
/** @type {HTMLButtonElement} */
const micBtn = $("#mic-btn");
/** @type {HTMLButtonElement} */
const stopBtn = $("#stop-btn");
/** @type {HTMLElement} */
const queueActions = $("#queue-actions");
/** @type {HTMLButtonElement} */
const joinQueueBtn = $("#join-queue-btn");
/** @type {HTMLButtonElement} */
const leaveQueueBtn = $("#leave-queue-btn");

/** @type {HTMLButtonElement} */
const settingsBtn = $("#settings-btn");
/** @type {HTMLDialogElement} */
const settingsModal = $("#settings-modal");

/** @type {HTMLButtonElement} */
const aboutBtn = $("#about-btn");
/** @type {HTMLDialogElement} */
const aboutModal = $("#about-modal");
/** @type {HTMLButtonElement} */
const aboutClose = $("#about-close");

/** @type {HTMLButtonElement} */
const toolsBtn = $("#tools-btn");
/** @type {HTMLDialogElement} */
const toolsModal = $("#tools-modal");
/** @type {HTMLButtonElement} */
const toolsClose = $("#tools-close");
/** @type {HTMLInputElement} */
const toolWebSwitch = $("#tool-web");
/** @type {HTMLInputElement} */
const toolCamSwitch = $("#tool-cam");
/** @type {HTMLElement} */
const toolWebRow = $("#tool-web-row");
/** @type {HTMLElement} */
const toolWebHint = $("#tool-web-hint");
/** @type {HTMLElement} */
const toolCamHint = $("#tool-cam-hint");
/** @type {HTMLInputElement} */
const searchKeyInput = $("#search-key");
/** @type {HTMLInputElement} */
const deepSeekKeyInput = $("#deepseek-key-input");
/** @type {HTMLElement} */
const deepSeekKeyStatus = $("#deepseek-key-status");
/** @type {HTMLButtonElement} */
const deepSeekKeyEnable = $("#deepseek-key-enable");
/** @type {HTMLButtonElement} */
const deepSeekKeyClear = $("#deepseek-key-clear");
/** @type {HTMLElement} */
const camPip = $("#cam-pip");
/** @type {HTMLVideoElement} */
const camVideo = $("#cam-video");

/** @type {HTMLInputElement} */
const inputLbUrl = $("#lb-url");
/** @type {HTMLElement} */
const connField = $("#conn-field");
/** @type {HTMLElement} */
const connHint = $("#conn-hint");
/** @type {HTMLElement} */
const transportField = $("#transport-field");
/** @type {HTMLSelectElement} */
const inputTransport = $("#transport");
/** @type {HTMLElement} */
const transportHint = $("#transport-hint");
/** @type {HTMLElement} */
const gateField = $("#gate-field");
/** @type {HTMLSelectElement} */
const inputVoice = $("#voice");
/** @type {HTMLSelectElement} */
const inputCharacter = $("#character");
/** @type {HTMLSelectElement} */
const inputAudioInput = $("#audio-input");
/** @type {HTMLSelectElement} */
const inputAudioOutput = $("#audio-output");
/** @type {HTMLElement} */
const audioOutputHint = $("#audio-output-hint");
/** @type {HTMLButtonElement} */
const testSpeakerBtn = $("#test-speaker");
/** @type {HTMLTextAreaElement} */
const inputInstructions = $("#instructions");
/** @type {HTMLInputElement} */
const inputNoiseGate = $("#noise-gate");
/** @type {HTMLElement} */
const gateValue = $("#gate-value");
/** @type {HTMLElement} */
const gateMeterFill = $("#gate-meter-fill");
/** @type {HTMLElement} */
const micGate = $("#mic-gate");
const mgaArc = /** @type {SVGSVGElement} */ (document.querySelector("#mic-gate-arc"));
const mgaTrack = /** @type {SVGPathElement} */ (document.querySelector("#mga-track"));
const mgaFill = /** @type {SVGPathElement} */ (document.querySelector("#mga-fill"));
const mgaHit = /** @type {SVGPathElement} */ (document.querySelector("#mga-hit"));
const mgaHandle = /** @type {SVGCircleElement} */ (document.querySelector("#mga-handle"));
/** @type {HTMLButtonElement} */
const restartBtn = $("#restart-conversation");
/** @type {HTMLElement} */
const restartHint = $("#restart-hint");
const settingsForm = /** @type {HTMLFormElement} */ (settingsModal.querySelector("form"));

/** @type {AppState} */
let currentState = "idle";
let settings = loadSettings();
let characterPresets = {};
const avatar = new AvatarView({
  attachAudio(stream) {
    if (!client) throw new Error("Call audio is unavailable");
    client.attachAvatarAudio(stream);
  },
  detachAudio() { client?.detachAvatarAudio(); },
  onState(state) {
    if (!client) return;
    client.setAvatarOutputActive(state === "preparing" || state === "playing");
    if (state === "preparing") {
      setState("processing");
      setCaption("正在準備人像回答，請稍候。", "muted");
    } else if (state === "playing") {
      setState("ai-speaking");
      setCaption("人像回答中；播完後恢復聆聽，可按停止中斷。", "muted");
    } else if (currentState === "processing" || currentState === "ai-speaking") {
      setState("listening");
      setCaption("");
    }
  },
});
avatar.setAudioOutput(settings.audioOutputId);

async function loadCharacterPresets() {
  try {
    const response = await fetch("characters.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    characterPresets = await response.json();
    inputCharacter.replaceChildren();
    for (const [id, preset] of Object.entries(characterPresets)) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = preset.label || id;
      inputCharacter.append(option);
      if (preset.voice && !Array.from(inputVoice.options).some((voice) => voice.value === preset.voice)) {
        const voiceOption = document.createElement("option");
        voiceOption.value = preset.voice;
        voiceOption.textContent = preset.voice;
        inputVoice.append(voiceOption);
      }
    }
    if (!characterPresets[settings.character]) settings.character = Object.keys(characterPresets)[0] || "";
    inputCharacter.value = settings.character;
    // 角色預設的聲線／人設要蓋掉舊的殘留值（例如預設的 "Serena"），否則會用到別的角色聲音
    const preset = characterPresets[settings.character];
    if (preset) {
      settings.voice = preset.voice || DEFAULT_VOICE;
      settings.instructions = preset.instructions || DEFAULT_INSTRUCTIONS;
      saveSettings(settings);
    }
    inputVoice.value = settings.voice;
    inputInstructions.value = settings.instructions;
    avatar.setCharacter(settings.character, characterPresets[settings.character]);
    renderAvatarStrip();
  } catch (error) {
    console.warn("[main] character presets unavailable:", error);
  }
}

inputCharacter.addEventListener("change", () => selectCharacter(inputCharacter.value));

// ── 人像選擇列（左右拖曳／滑動，置中者即為選取）─────────────────────────────
const avatarStrip = /** @type {HTMLElement | null} */ ($("#avatar-strip"));

/** 切換角色：同步設定、下拉選單、人設與人像，並更新選擇列外觀。 */
function selectCharacter(id, { scroll = false } = {}) {
  const preset = characterPresets[id];
  if (!preset) return;
  if (id !== settings.character) textFallback.stop();
  settings.character = id;
  inputCharacter.value = id;
  // 角色的聲線與人設要一起套用（只改 UI 欄位不夠：連線時用的是 settings）
  if (preset.voice) {
    settings.voice = preset.voice;
    inputVoice.value = preset.voice;
  }
  settings.instructions = preset.instructions || DEFAULT_INSTRUCTIONS;
  inputInstructions.value = settings.instructions;
  saveSettings(settings);
  avatar.setCharacter(id, preset);
  syncAvatarStrip(scroll);
  if (client) client.updateSession({ voice: settings.voice, instructions: sessionInstructions(settings.instructions) });
}

function syncAvatarStrip(scroll = false) {
  if (!avatarStrip) return;
  for (const chip of avatarStrip.querySelectorAll(".avatar-chip")) {
    const active = chip.dataset.character === settings.character;
    chip.classList.toggle("active", active);
    chip.setAttribute("aria-selected", String(active));
  }
  if (!scroll) return;
  const active = avatarStrip.querySelector(".avatar-chip.active");
  if (active) active.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
}

function renderAvatarStrip() {
  if (!avatarStrip) return;
  avatarStrip.replaceChildren();
  for (const [id, preset] of Object.entries(characterPresets)) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "avatar-chip";
    chip.dataset.character = id;
    chip.setAttribute("role", "tab");
    const img = document.createElement("img");
    img.addEventListener("error", () => { img.hidden = true; });
    img.src = avatarImageUrl(id, preset);
    img.alt = "";
    img.decoding = "async";
    const name = document.createElement("span");
    name.textContent = (preset.label || id).split("·")[0].trim();
    chip.append(img, name);
    chip.addEventListener("click", () => selectCharacter(id, { scroll: true }));
    avatarStrip.append(chip);
  }
  syncAvatarStrip(true);
}

// 滑動停止後，把最靠近中央的人像設為選取 → 左右拖曳即可換人
let stripSettle = 0;
avatarStrip?.addEventListener("scroll", () => {
  clearTimeout(stripSettle);
  stripSettle = window.setTimeout(() => {
    if (!avatarStrip) return;
    const stripBounds = avatarStrip.getBoundingClientRect();
    const center = stripBounds.left + stripBounds.width / 2;
    let best = null;
    let bestDistance = Infinity;
    for (const chip of avatarStrip.querySelectorAll(".avatar-chip")) {
      const bounds = chip.getBoundingClientRect();
      const distance = Math.abs(bounds.left + bounds.width / 2 - center);
      if (distance < bestDistance) {
        bestDistance = distance;
        best = chip;
      }
    }
    const id = best?.dataset.character;
    if (id && id !== settings.character) selectCharacter(id);
  }, 150);
}, { passive: true });

// ── Connection target ────────────────────────────────────────────────────────
// Direct browser-supplied S2S URLs are disabled. Realtime uses the authenticated
// same-origin proxy, or the server-side session proxy when a load balancer is set.
let lbMode = false;
let allowDirect = false;
// Compatibility hint for a server-pinned authenticated proxy path.
let pinnedUrl = "";
// Whether the deploy offers the WebRTC transport (/api/config `rtc`; true
// exactly when the URL is env-pinned, since /api/calls only forwards there).
let rtcAvailable = false;
/** @type {RTCIceServer[]} STUN/TURN servers for the browser peer connection
 * (deploy-provided via RTC_ICE_SERVERS; empty -> host candidates only). */
let iceServers = [];
// Optional hidden user prompt supplied by the deployment. When non-empty, the
// client asks the model to greet once after the initial session configuration.
let startupGreeting = "";
// The server only advertises this when it can proxy to the host-side MLX
// portrait service. WebSocket transport exposes the raw TTS PCM we need.
let avatarConfigured = false;
let fallbackReady = false;
let fallbackConfigLoaded = false;
// Transport of the LIVE (or starting) conversation — as opposed to
// `settings.transport`, which is what the NEXT one will use. Drives the
// camera-snapshot size budget while a call is running.
/** @type {"ws" | "webrtc"} */
let activeTransport = "ws";

// ── Tool state ──────────────────────────────────────────────────────────────
let toolsEnabled = loadTools();
let blockchainSummaryUrl = "";
// Whether the server holds a Serper key (learned from /api/config on load).
let serverSearchKey = false;
// A user-supplied key (fallback when the deploy has none). localStorage only.
let userSearchKey = localStorage.getItem(STORAGE_KEYS.searchKey) || "";
/** @type {MediaStream | null} */
let cameraStream = null;

/** Search is usable if the server has a key or the user supplied one. */
function searchAvailable() {
  return serverSearchKey || !!userSearchKey;
}

deepSeekKeyEnable.addEventListener("click", () => {
  const key = deepSeekKeyInput.value.trim();
  if (!key) {
    deepSeekKeyStatus.textContent = "請輸入 DeepSeek API key。";
    deepSeekKeyInput.focus();
    return;
  }
  const setter = /** @type {any} */ (window).setDataAgentApiKey;
  if (typeof setter !== "function") {
    deepSeekKeyStatus.textContent = "資料助理目前不可用，請重新載入頁面。";
    return;
  }
  setter(key);
  deepSeekKeyInput.value = "";
  deepSeekKeyStatus.textContent = "已啟用；key 僅保存在目前頁面記憶體，key 與資料助理所需文字／上下文直接送到 DeepSeek，不經本機後端。重新載入後需重新輸入。";
});

deepSeekKeyInput.addEventListener("keydown", event => {
  if (event.key === "Enter") {
    event.preventDefault();
    deepSeekKeyEnable.click();
  }
});

deepSeekKeyClear.addEventListener("click", () => {
  const setter = /** @type {any} */ (window).setDataAgentApiKey;
  if (typeof setter === "function") setter("");
  deepSeekKeyInput.value = "";
  deepSeekKeyStatus.textContent = "資料助理已停用。";
});

settingsModal.addEventListener("close", () => { deepSeekKeyInput.value = ""; });

/** Tool definitions for the currently-enabled (and usable) tools. */
function activeToolDefs() {
  const defs = [TOOL_DEFS.get_current_weather, TOOL_DEFS.find_nearby_facilities, TOOL_DEFS.plan_running_route];
  if (toolsEnabled.web_search && searchAvailable()) defs.push(TOOL_DEFS.web_search);
  if (toolsEnabled.camera_snapshot) defs.push(TOOL_DEFS.camera_snapshot);
  return defs;
}

/** Push the active tool set to a live session so toggles apply mid-call. */
function pushToolsToSession() {
  if (!client || !LIVE_STATES.has(currentState)) return;
  client.setTools(activeToolDefs());
}

// ── Chat view ───────────────────────────────────────────────────────────────
// Owns the history panel, the ephemeral bubbles, and all transcript/tool
// streaming state. The client's events are forwarded to its on* methods.
let userAudioReplaying = false;
const chat = new ChatView({
  onUserAudioPlaybackChange(playing) {
    userAudioReplaying = playing;
    syncMicMuteState();
  },
});

// ── Account / limiter ─────────────────────────────────────────────────────
// Login chip + daily-limit modal (inert unless the deploy is in LB mode). The
// server meters conversation time; the client just heartbeats a live session
// and tears down when the server reports the budget is spent.
const account = new Account();
let limiterOn = false;
let heartbeatTimer = 0;
let trackedSessionId = "";
let trackedTier = "";
// The waiting-queue ticket id while we're in line (else ""). Used to leave the
// queue on teardown / tab-close so we don't hold a phantom place.
let queuedTicketId = "";

/** @type {RealtimeClient | null} */
let client = null;
/** @type {MediaStream | null} */
let micStream = null;
let micMuted = false;
let textOnlySession = false;

const textForm = /** @type {HTMLFormElement} */ ($("#text-compose"));
const textMessage = /** @type {HTMLInputElement} */ ($("#text-message"));
const textSend = /** @type {HTMLButtonElement} */ ($("#text-send"));
const textHint = /** @type {HTMLElement} */ ($("#text-compose-hint"));
const textStop = /** @type {HTMLButtonElement} */ ($("#text-stop"));
let fallbackActive = false;
let fallbackReplyId = "";
let dataGuidanceToken = 0;
let dataGuidanceQueue = /** @type {string[]} */ ([]);
let dataGuidanceTimer = 0;

window.addEventListener("fitness-conversation-text", () => {
  dataGuidanceToken++;
  dataGuidanceQueue = [];
  if (dataGuidanceTimer) clearTimeout(dataGuidanceTimer);
  dataGuidanceTimer = 0;
});
window.addEventListener("fitness-data-guidance", (event) => {
  const text = String(/** @type {CustomEvent} */ (event).detail?.text || "").trim();
  if (!text) return;
  dataGuidanceQueue.push(text);
  if (dataGuidanceTimer) return;
  const token = dataGuidanceToken;
  const expires = Date.now() + 45000;
  const deliver = () => {
    dataGuidanceTimer = 0;
    if (token !== dataGuidanceToken || !dataGuidanceQueue.length || Date.now() > expires) return;
    if (client && currentState === "listening" && !avatar.playing && !avatar.pendingRenders && avatar.streamEnded) {
      const facts = dataGuidanceQueue.join("\n");
      dataGuidanceQueue = [];
      try {
        client.sendText(`系統剛完成使用者要求的資料查詢。請用繁體中文簡短口述以下實際結果並引導查看資料窗；不得補造數字或來源：\n${facts}`, `data_${crypto.randomUUID()}`);
      } catch { /* The visual result remains available if the voice session ended. */ }
      return;
    }
    dataGuidanceTimer = window.setTimeout(deliver, 500);
  };
  dataGuidanceTimer = window.setTimeout(deliver, 1200);
});
const portraitReaction = new PortraitReaction({
  render({ mouth, expression }) {
    avatar.card.style.setProperty("--mouth-open", String(mouth));
    avatar.card.dataset.expression = expression;
  },
});
const resetPortraitPointer = bindPortraitPointer(avatar.card, ({ zone, dragging, x, y }) => {
  avatar.card.dataset.hitZone = zone;
  avatar.card.dataset.dragging = String(dragging);
  avatar.card.style.setProperty('--drag-x', `${x}px`);
  avatar.card.style.setProperty('--drag-y', `${y}px`);
});
const textFallback = new TextFallback({
  onState(state, detail) {
    if (state !== "playing") portraitReaction.stop();
    if (state === "idle" || state === "error") resetPortraitPointer();
    avatar.card.classList.remove("approximate-speaking");
    fallbackActive = state === "thinking" || state === "playing" || state === "waiting";
    textStop.hidden = !fallbackActive;
    if (state === "playing") {
      avatar.card.classList.add("approximate-speaking");
      avatar._showStatus("說話中 · 音訊播放近似動畫，非精確口型");
      portraitReaction.play(detail);
    } else if (state === "thinking") { fallbackReplyId = `fallback_${crypto.randomUUID()}`; avatar._showStatus("思考中"); }
    else if (state === "waiting") avatar._showStatus("語音暫停或緩衝中");
    else avatar._showStatus(avatar.idleStatus);
    updateTextComposer();
    if (state === "error") textHint.textContent = String(detail);
  },
  /** @param {string} text @param {boolean} [partial] */
  onReply(text, partial = false) {
    chat.onTranscript({ role: "assistant", text, partial, responseId: fallbackReplyId });
    if (!partial && text) window.dispatchEvent(new CustomEvent("fitness-assistant-response", { detail: { text } }));
  },
  onExpression(expression) { portraitReaction.setExpression(expression); },
});
textStop.addEventListener("click", () => textFallback.stop());

function updateTextComposer() {
  const ready = !fallbackActive && ((currentState === "listening" && !!client) || currentState === "idle" || currentState === "error");
  textSend.disabled = !ready || !textMessage.value.trim();
  textHint.textContent = ready ? "輸入訊息後按 Enter 或點選送出；按語音按鈕可開始語音對話。" : "請等候連線或目前的回覆完成。";
}
textMessage.addEventListener("input", updateTextComposer);
textForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = textMessage.value.trim();
  if (!text || textSend.disabled) return;
  const itemId = `text_${crypto.randomUUID()}`;
  // @ts-expect-error Browser module URLs include a cache key; the static server resolves the file path.
  const {isDirectRunPlanRequest} = await import('/runAssist.mjs?v=route-direct-v4');
  const appWindow = /** @type {Window & { fitnessRunRouteContext?: boolean }} */ (window);
  const directRunPlan = isDirectRunPlanRequest(text, Boolean(appWindow.fitnessRunRouteContext));
  window.dispatchEvent(new CustomEvent("fitness-conversation-text", { detail: { text, itemId } }));
  if (directRunPlan) {
    chat.onTranscript({ role: "user", text, partial: false, itemId });
    textMessage.value = "";
    updateTextComposer();
    return;
  }
  if (fallbackConfigLoaded && !lbMode && !pinnedUrl && !settings.directUrl.trim() && !client) {
    if (!fallbackReady) { textHint.textContent = "文字語音服務尚未就緒；請檢查伺服器 LLM 設定與 Edge TTS 依賴。"; return; }
    chat.onTranscript({ role: "user", text, partial: false, itemId });
    textMessage.value = "";
    portraitReaction.prepare();
    const panelState = /** @type {Window & { fitnessCurrentIntentPanels?: string[] }} */ (window);
    const prompt = textPrompt(text, !!panelState.fitnessCurrentIntentPanels?.includes("math"));
    void textFallback.send(prompt, settings.character);
    return;
  }
  try {
    if (!client || currentState === "idle" || currentState === "error") {
      if (missingServerUrl()) { promptServerUrl(); return; }
      if (client) await teardown();
      await doStart(null, true);
    }
    if (!client) throw new Error("Conversation is not ready");
    const panelState = /** @type {Window & { fitnessCurrentIntentPanels?: string[] }} */ (window);
    client.sendText(textPrompt(text, !!panelState.fitnessCurrentIntentPanels?.includes("math")), itemId);
    chat.onTranscript({ role: "user", text, partial: false, itemId });
    textMessage.value = "";
  } catch (error) {
    if (currentState === "connecting") await handleStartError(error);
    textHint.textContent = "訊息無法送出，請稍後再試。";
  }
});

/** Apply both the user's mute choice and the temporary replay guard. */
function syncMicMuteState() {
  const muted = micMuted || userAudioReplaying;
  for (const track of micStream?.getAudioTracks() ?? []) {
    track.enabled = !muted;
  }
  client?.setMuted(muted);
}

/** @param {AppState} next */
function setState(next) {
  currentState = next;
  updateTextComposer();
  const view = STATE_VIEWS[next];
  circleBtn.disabled = view.disabled;
  circleBtn.className = `circle ${STATE_CLASS[next]}`;
  if (next !== "error") setCaption(view.caption);

  const live = LIVE_STATES.has(next);
  orbWrap.classList.toggle("live", live);
  micBtn.setAttribute("aria-hidden", live ? "false" : "true");
  stopBtn.setAttribute("aria-hidden", live ? "false" : "true");
  micBtn.tabIndex = live ? 0 : -1;
  stopBtn.tabIndex = live ? 0 : -1;

  // Queue affordances: "Leave queue" whenever we're in line; "Join now" only once
  // it's our turn (a slot is held for us). Both live under #queue-actions.
  const yourTurn = next === "your-turn";
  const inLine = next === "queued" || yourTurn;
  queueActions.hidden = !inLine;
  joinQueueBtn.hidden = !yourTurn;
  joinQueueBtn.tabIndex = yourTurn ? 0 : -1;
  leaveQueueBtn.hidden = !inLine;
  leaveQueueBtn.tabIndex = inLine ? 0 : -1;
  if (!yourTurn) stopJoinCountdown();

  // Warm reassurance under the terse position, only while waiting in line.
  if (next === "queued") {
    circleSubcaption.textContent =
      "Sorry, we overhugged! 🤗 Every slot is busy, so we saved you a spot. Hang tight, you're moving up.";
    circleSubcaption.hidden = false;
  } else {
    circleSubcaption.hidden = true;
  }

  updateRestartAvailability();
}

function updateRestartAvailability() {
  // Restart works from any settled state — it tears down a live call (if any)
  // and reconnects with the current settings. Only block while mid-connect or
  // while waiting in the queue (restarting from there would just re-queue).
  restartBtn.disabled =
    currentState === "connecting" || currentState === "queued" || currentState === "your-turn";
  restartHint.hidden = false;
  restartHint.textContent = LIVE_STATES.has(currentState)
    ? "Reconnects now with the settings above."
    : "Starts a conversation with the settings above.";
}

/**
 * @param {string} text
 * @param {"" | "error" | "muted"} [kind]
 */
function setCaption(text, kind = "") {
  const trimmed = text.trim();
  circleCaption.textContent = trimmed;
  circleCaption.className = `circle-caption${kind ? ` ${kind}` : ""}${trimmed ? "" : " empty"}`;
}

function openSettings() {
  syncConnectionUi();
  inputCharacter.value = settings.character;
  inputVoice.value = settings.voice;
  inputInstructions.value = settings.instructions;
  syncGateUi();
  updateRestartAvailability();
  void refreshAudioDeviceLists();
  settingsModal.showModal();
}

/** dB position (clamped to the slider axis) as a 0..1 fraction of the track.
 * @param {number} db */
function dbToFraction(db) {
  const clamped = Math.min(GATE_MAX_DB, Math.max(GATE_OFF_DB, db));
  return (clamped - GATE_OFF_DB) / (GATE_MAX_DB - GATE_OFF_DB);
}

/** @param {number} f @returns {number} dB at a 0..1 position on the gate axis. */
function fractionToDb(f) {
  const clamped = Math.min(1, Math.max(0, f));
  return Math.round(GATE_OFF_DB + clamped * (GATE_MAX_DB - GATE_OFF_DB));
}

// ── Radial gate arc (around the mic button, live during a call) ─────────────
// A 270° arc with the gap facing the orb (right). Fraction 0 (=Off) sits at the
// bottom-ish start; 1 (=max) at the top-ish end. The level fill and the
// threshold handle ride this same axis, mirroring the Settings widget.
const ARC_R = 40;
// A ~200° arc centred on the left (180°) so the wide gap faces the orb (right).
const ARC_SPAN_DEG = 200;
const ARC_START_DEG = 180 - ARC_SPAN_DEG / 2; // lower-left start; Off end

/** Point at fraction f (0..1) and radius r, in the 0..100 viewBox.
 * @param {number} f @param {number} [r] */
function arcPoint(f, r = ARC_R) {
  const deg = ARC_START_DEG + f * ARC_SPAN_DEG;
  const rad = (deg * Math.PI) / 180;
  return { x: 50 + r * Math.cos(rad), y: 50 + r * Math.sin(rad) };
}

/** SVG path `d` for the full 0..1 arc (clockwise). */
function fullArcD() {
  const a = arcPoint(0);
  const b = arcPoint(1);
  const largeArc = ARC_SPAN_DEG > 180 ? 1 : 0;
  return `M ${a.x} ${a.y} A ${ARC_R} ${ARC_R} 0 ${largeArc} 1 ${b.x} ${b.y}`;
}

/** One-time geometry: track, fill (dash-revealed) and the transparent hit band. */
function initGateArc() {
  const d = fullArcD();
  mgaTrack.setAttribute("d", d);
  mgaFill.setAttribute("d", d);
  mgaHit.setAttribute("d", d);
  // pathLength 100 lets us reveal the fill by fraction via dashoffset.
  mgaFill.setAttribute("pathLength", "100");
  mgaFill.style.strokeDasharray = "100 100";
  mgaFill.style.strokeDashoffset = "100"; // empty until levels arrive
  renderGateHandle();
}

/** Place the threshold bead on the arc at the stored threshold; flag off state. */
function renderGateHandle() {
  const off = settings.noiseGate <= GATE_OFF_DB;
  const p = arcPoint(dbToFraction(settings.noiseGate));
  mgaHandle.setAttribute("cx", String(p.x));
  mgaHandle.setAttribute("cy", String(p.y));
  micGate.classList.toggle("gate-off", off);
}

/** Paint a 0..1 live level onto the arc fill (and the Settings meter if open).
 * Brightens the tick when the level crosses the threshold — i.e. the gate is
 * actually open — but only when gating is enabled.
 * @param {number} rms */
function paintInputLevel(rms) {
  const db = rms > 0 ? 20 * Math.log10(rms) : GATE_OFF_DB;
  const f = dbToFraction(db);
  mgaFill.style.strokeDashoffset = String(100 * (1 - f));
  if (settingsModal.open) gateMeterFill.style.width = `${f * 100}%`;
  const enabled = settings.noiseGate > GATE_OFF_DB;
  micGate.classList.toggle("gate-open", enabled && f >= dbToFraction(settings.noiseGate));
}

/** The single place that commits a new gate threshold: updates both controls,
 * persists, and applies live to the running session.
 * @param {number} db */
function setGateThreshold(db) {
  settings.noiseGate = Math.min(GATE_MAX_DB, Math.max(GATE_OFF_DB, Math.round(db)));
  const off = settings.noiseGate <= GATE_OFF_DB;
  inputNoiseGate.value = String(settings.noiseGate);
  gateValue.textContent = off ? "Off" : `${settings.noiseGate} dB`;
  renderGateHandle();
  localStorage.setItem(STORAGE_KEYS.noiseGate, String(settings.noiseGate));
  if (client && LIVE_STATES.has(currentState)) {
    client.setNoiseGate(gateParams(settings.noiseGate));
  }
}

/** Reflect the stored gate threshold into the slider, label and arc handle. */
function syncGateUi() {
  inputNoiseGate.value = String(settings.noiseGate);
  const off = settings.noiseGate <= GATE_OFF_DB;
  gateValue.textContent = off ? "Off" : `${settings.noiseGate} dB`;
  renderGateHandle();
}

// Drag along the arc band to set the threshold (a tap on the glyph still mutes).
let gateDragging = false;
/** @param {PointerEvent} e */
function gatePointerToDb(e) {
  const rect = mgaArc.getBoundingClientRect();
  const cx = rect.left + rect.width / 2;
  const cy = rect.top + rect.height / 2;
  let deg = (Math.atan2(e.clientY - cy, e.clientX - cx) * 180) / Math.PI;
  if (deg < 0) deg += 360;
  // Map the on-arc angle to a fraction; angles in the right-side gap fall
  // outside [0,1] and fractionToDb clamps them to the nearest end (just-below
  // start -> Off, just-past end -> max).
  const f = (deg - ARC_START_DEG) / ARC_SPAN_DEG;
  return fractionToDb(f);
}
mgaHit.addEventListener("pointerdown", (e) => {
  gateDragging = true;
  mgaHit.setPointerCapture(e.pointerId);
  setGateThreshold(gatePointerToDb(e));
});
mgaHit.addEventListener("pointermove", (e) => {
  if (gateDragging) setGateThreshold(gatePointerToDb(e));
});
const endGateDrag = (/** @type {PointerEvent} */ e) => {
  if (!gateDragging) return;
  gateDragging = false;
  try { mgaHit.releasePointerCapture(e.pointerId); } catch {}
};
mgaHit.addEventListener("pointerup", endGateDrag);
mgaHit.addEventListener("pointercancel", endGateDrag);

settingsBtn.addEventListener("click", openSettings);

// About panel: native <dialog>, Esc closes for free; also close on the X and
// on a click in the backdrop (a click whose target is the dialog itself).
aboutBtn.addEventListener("click", () => aboutModal.showModal());
// Mobile twin of the (i), living in the right-hand control cluster.
$("#about-btn-m").addEventListener("click", () => aboutModal.showModal());
aboutClose.addEventListener("click", () => aboutModal.close());
aboutModal.addEventListener("click", (e) => {
  if (e.target === aboutModal) aboutModal.close();
});

// ── Tools panel ───────────────────────────────────────────────────────────

/** Reflect the current tool state into the panel controls. */
function syncToolsUi() {
  const avail = searchAvailable();
  toolWebSwitch.checked = toolsEnabled.web_search && avail;
  toolWebSwitch.disabled = !avail;
  toolWebRow.classList.toggle("disabled", !avail);
  toolCamSwitch.checked = toolsEnabled.camera_snapshot;

  if (serverSearchKey) {
    // Key lives server-side: show it as configured, never expose it.
    searchKeyInput.value = "";
    searchKeyInput.placeholder = "••••••••  · provided by the server";
    searchKeyInput.disabled = true;
    toolWebHint.textContent = "Ready. The search key is held server-side and never sent to your browser.";
  } else {
    searchKeyInput.disabled = false;
    searchKeyInput.value = userSearchKey;
    searchKeyInput.placeholder = "Paste a Serper key to enable web search";
    toolWebHint.textContent = userSearchKey
      ? "Using your key — stored in this browser only."
      : "No server key configured. Add your own Serper key to enable web search.";
  }
}

toolsBtn.addEventListener("click", () => { syncToolsUi(); toolsModal.showModal(); });
toolsClose.addEventListener("click", () => toolsModal.close());
toolsModal.addEventListener("click", (e) => {
  if (e.target === toolsModal) toolsModal.close();
});

toolWebSwitch.addEventListener("change", () => {
  if (toolWebSwitch.checked && !searchAvailable()) {
    toolWebSwitch.checked = false; // guard: can't enable without a key
    return;
  }
  toolsEnabled.web_search = toolWebSwitch.checked;
  saveTools();
  pushToolsToSession();
});

toolCamSwitch.addEventListener("change", async () => {
  if (toolCamSwitch.checked) {
    try {
      // Flipping the switch always re-requests the camera, so a permission that
      // was only dismissed earlier is asked again here.
      await enableCamera();
    } catch (err) {
      toolCamSwitch.checked = false;
      const denied = err instanceof Error && (err.name === "NotAllowedError" || err.name === "SecurityError");
      toolCamHint.textContent = denied
        ? "Camera blocked. Allow it from the camera icon in your browser's address bar — it switches on automatically."
        : `Camera unavailable${err instanceof Error ? `: ${err.message}` : ""}`;
      return;
    }
    toolsEnabled.camera_snapshot = true;
    toolCamHint.textContent = "Camera on. The assistant can take a snapshot when it needs to see.";
  } else {
    disableCamera();
    toolsEnabled.camera_snapshot = false;
    toolCamHint.textContent = "Let the assistant see through your webcam.";
  }
  saveTools();
  pushToolsToSession();
});

searchKeyInput.addEventListener("input", () => {
  if (serverSearchKey) return;
  userSearchKey = searchKeyInput.value.trim();
  if (userSearchKey) localStorage.setItem(STORAGE_KEYS.searchKey, userSearchKey);
  else localStorage.removeItem(STORAGE_KEYS.searchKey);

  const avail = searchAvailable();
  toolWebSwitch.disabled = !avail;
  toolWebRow.classList.toggle("disabled", !avail);
  // Losing the key disables a previously-enabled tool.
  if (!avail && toolsEnabled.web_search) {
    toolsEnabled.web_search = false;
    toolWebSwitch.checked = false;
    saveTools();
    pushToolsToSession();
  }
  toolWebHint.textContent = userSearchKey
    ? "Using your key — stored in this browser only."
    : "No server key configured. Add your own Serper key to enable web search.";
});

// ── Camera ──────────────────────────────────────────────────────────────────

async function enableCamera() {
  if (cameraStream) return;
  cameraStream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: "user" },
    audio: false,
  });
  camVideo.srcObject = cameraStream;
  try { await camVideo.play(); } catch { /* autoplay quirks; muted video is fine */ }
  camPip.classList.add("visible");
  camPip.setAttribute("aria-hidden", "false");
  // Lets the footer reflow to the bottom-right (and hide on mobile) while the
  // webcam preview occupies the bottom of the stage.
  document.body.classList.add("cam-on");
}

function disableCamera() {
  if (cameraStream) {
    for (const t of cameraStream.getTracks()) t.stop();
    cameraStream = null;
  }
  camVideo.srcObject = null;
  camPip.classList.remove("visible");
  camPip.setAttribute("aria-hidden", "true");
  document.body.classList.remove("cam-on");
}

/** Auto-start the webcam on arrival (the camera tool is on by default). If the
 *  user declines the permission, switch the tool off and reflect it in the UI
 *  rather than nagging. */
async function autoStartCamera() {
  if (!toolsEnabled.camera_snapshot || cameraStream) return;
  try {
    await enableCamera();
  } catch (err) {
    console.warn("[main] camera auto-start declined/failed:", err);
    toolsEnabled.camera_snapshot = false;
    saveTools();
    syncToolsUi();
  }
}

/** Track the browser's camera permission so a later re-grant (e.g. the user
 *  unblocks it from the address bar after a denial) turns the camera back on
 *  without another toggle, and a revoke turns it off. Best-effort: the
 *  Permissions API doesn't support "camera" everywhere (e.g. Safari). */
async function watchCameraPermission() {
  try {
    const status = await navigator.permissions?.query?.({ name: /** @type {any} */ ("camera") });
    if (!status) return;
    status.addEventListener("change", () => {
      if (status.state === "granted") {
        if (!toolsEnabled.camera_snapshot) { toolsEnabled.camera_snapshot = true; saveTools(); }
        void autoStartCamera();
        syncToolsUi();
      } else if (status.state === "denied") {
        disableCamera();
        if (toolsEnabled.camera_snapshot) { toolsEnabled.camera_snapshot = false; saveTools(); }
        syncToolsUi();
      }
    });
  } catch {
    // Permissions API unavailable for "camera" — the toggle still re-asks.
  }
}

/**
 * Grab the current webcam frame as a downscaled JPEG data URL. The preview is
 * mirrored in CSS for a natural self-view, but we draw the raw (un-mirrored)
 * video here so the model sees the scene in its true orientation.
 *
 * Over WebRTC the frame must fit one data-channel message, so it's re-encoded
 * down the SNAPSHOT_LADDER until it's under SNAPSHOT_DC_BUDGET_CHARS; over
 * WebSocket the first (full-quality) rung is used as before.
 * @returns {string | null}
 */
function captureSnapshot() {
  if (!cameraStream || !camVideo.videoWidth) return null;
  const vw = camVideo.videoWidth;
  const vh = camVideo.videoHeight;

  /** @param {number} maxEdge @param {number} quality @returns {string | null} */
  const encode = (maxEdge, quality) => {
    const scale = Math.min(1, maxEdge / Math.max(vw, vh));
    const w = Math.max(1, Math.round(vw * scale));
    const h = Math.max(1, Math.round(vh * scale));
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(camVideo, 0, 0, w, h);
    return canvas.toDataURL("image/jpeg", quality);
  };

  if (activeTransport !== "webrtc") {
    return encode(SNAPSHOT_MAX_EDGE, SNAPSHOT_QUALITY);
  }
  let dataUrl = null;
  for (const [edge, quality] of SNAPSHOT_LADDER) {
    dataUrl = encode(edge, quality);
    if (!dataUrl) return null;
    if (dataUrl.length <= SNAPSHOT_DC_BUDGET_CHARS) return dataUrl;
  }
  // Even the last rung overflowed (shouldn't happen in practice) — send it
  // anyway; the client logs the failed send rather than killing the session.
  console.warn(`[tool] snapshot exceeds the data-channel budget after the full ladder (${dataUrl?.length} chars)`);
  return dataUrl;
}

/** Brief shutter flash on the preview so the user sees a snapshot was taken. */
function flashPreview() {
  camPip.classList.remove("flash");
  void camPip.offsetWidth; // reflow so the animation restarts
  camPip.classList.add("flash");
}

// ── Tool executor ─────────────────────────────────────────────────────────
// Runs the function the model called and returns the result. RealtimeSession
// owns function output ordering and the follow-up response. Errors come back as
// tool output too, so the model can recover gracefully instead of stalling.

const OUTDOOR_TOOL_NAMES = new Set(["get_current_weather", "find_nearby_facilities", "plan_running_route"]);

function currentBrowserLocation() {
  const appWindow = /** @type {Window & { fitnessLocation?: { lat: number; lon: number } }} */ (window);
  const cached = appWindow.fitnessLocation;
  if (cached && Number.isFinite(cached.lat) && Number.isFinite(cached.lon)) return Promise.resolve(cached);
  if (!window.isSecureContext || !navigator.geolocation) {
    return Promise.reject(new Error("此瀏覽器無法取得定位；請使用 HTTPS 並允許定位。"));
  }
  return new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const location = { lat: position.coords.latitude, lon: position.coords.longitude };
        appWindow.fitnessLocation = location;
        resolve(location);
      },
      (error) => reject(new Error(error.code === 1 ? "定位未獲允許，請先允許定位或手動使用地圖。" : "目前無法取得定位，請稍後重試。")),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
    );
  });
}

/** @param {string} name @param {Record<string, unknown>} data */
function outdoorToolSummary(name, data) {
  if (name === "get_current_weather") return data;
  if (name === "find_nearby_facilities") {
    const places = Array.isArray(data.places) ? data.places.slice(0, 12) : [];
    return { source: data.source, radius_m: data.radius_m, places };
  }
  const { geojson, alternatives, ...route } = data;
  return {
    ...route,
    alternatives: (Array.isArray(alternatives) ? alternatives : []).map((candidate) => {
      const { geojson: _shape, ...safeCandidate } = /** @type {Record<string, unknown>} */ (candidate);
      return safeCandidate;
    }),
  };
}

/** @param {string} name @param {Record<string, unknown>} args */
async function runOutdoorTool(name, args) {
  const requestedTurn = window.fitnessRunTurn;
  // @ts-expect-error This versioned module is served from the browser's static root.
  const {resolveRunDistance, runDistanceForDuration, DEFAULT_RUN_PACE_MIN_PER_KM, parseRunDestination, isRunRouteRequest, isDirectRunPlanRequest, planRunOnce} = await import('/runAssist.mjs?v=route-direct-v4');
  const appWindow = /** @type {Window & { fitnessLastIntentText?: string; fitnessRunPaceMinPerKm?: number; fitnessRunRouteContext?: boolean; fitnessRunTurn?: {text: string; promise?: Promise<unknown>} }} */ (window);
  if (name === 'plan_running_route') {
    if (requestedTurn && requestedTurn !== appWindow.fitnessRunTurn) throw new Error('路線要求已更新。');
    const text = appWindow.fitnessLastIntentText || '';
    const continuing = Boolean(appWindow.fitnessRunRouteContext);
    const currentTurn = appWindow.fitnessRunTurn?.text === text ? appWindow.fitnessRunTurn : null;
    const explicitTarget = ['distance_km', 'duration_minutes', 'destination'].some(key => Object.hasOwn(args, key));
    let distance = null, destination = null;
    if (explicitTarget) {
      if (Object.hasOwn(args, 'distance_km')) {
        if (typeof args.distance_km !== 'number' || !Number.isFinite(args.distance_km) || args.distance_km < 0.5 || args.distance_km > 21.1) throw new Error('請提供有效公里數。');
        distance = args.distance_km;
      }
      if (Object.hasOwn(args, 'duration_minutes')) {
        if (typeof args.duration_minutes !== 'number' || !Number.isFinite(args.duration_minutes) || args.duration_minutes <= 0 || args.duration_minutes > 720) throw new Error('請提供有效跑步時間。');
        distance ??= runDistanceForDuration(args.duration_minutes, appWindow.fitnessRunPaceMinPerKm || DEFAULT_RUN_PACE_MIN_PER_KM);
      }
      if (Object.hasOwn(args, 'destination')) {
        if (typeof args.destination !== 'string' || !args.destination.trim() || args.destination.trim().length > 160) throw new Error('請提供有效目的地。');
        destination = args.destination.trim();
      }
      if (currentTurn && !currentTurn.promise) {
        const textDistance = resolveRunDistance(text, appWindow.fitnessRunPaceMinPerKm);
        const textDestination = parseRunDestination(text, continuing);
        if (textDistance !== null) distance = textDistance;
        if (textDestination !== null) destination = textDestination;
      }
    } else {
      distance = resolveRunDistance(text, appWindow.fitnessRunPaceMinPerKm);
      destination = parseRunDestination(text, continuing);
    }
    if ((isDirectRunPlanRequest(text, continuing) || (continuing && explicitTarget && !text.trim())) && (distance !== null || destination !== null)) {
      const turn = currentTurn || {text, awaitingTranscript: true};
      appWindow.fitnessRunTurn = turn;
      const target = /** @type {Record<string, unknown>} */ ({...(distance !== null ? {distance_km: distance} : {}), ...(destination !== null ? {destination} : {})});
      if (typeof args.departure_at === 'string') target.departure_at = args.departure_at;
      const data = await planRunOnce(turn, target, currentBrowserLocation, () => appWindow.fitnessRunTurn === turn);
      return JSON.stringify(outdoorToolSummary(name, data));
    }
    throw new Error("請提供明確公里數、跑步時間或目的地。");
  }
  const location = await currentBrowserLocation();
  const path = name === "get_current_weather" ? "/api/v1/weather/current" : "/api/v1/facilities/nearby";
  const body = {lat: location.lat, lon: location.lon};
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const envelope = await response.json().catch(() => null);
  if (!response.ok) throw new Error(envelope?.error?.message || envelope?.detail || `HTTP ${response.status}`);
  const data = envelope?.data ?? envelope;
  window.dispatchEvent(new CustomEvent("fitness-domain-result", {
    detail: { view: "outdoors", kind: name, data },
  }));
  return JSON.stringify(outdoorToolSummary(name, data));
}

/**
 * Run the function the model called. The Agents SDK preserves call order and
 * submits the returned value to the session.
 * @param {string} name @param {string} argsJson @param {string} callId
 * @returns {Promise<{ output: string, image?: string }>}
 */
async function runTool(name, argsJson, callId) {
  if (!client) return { output: "" };
  let args = /** @type {Record<string, unknown>} */ ({});
  try { args = JSON.parse(argsJson || "{}"); } catch { /* keep {} */ }

  if (DEBUG) console.debug(`[tool] run name=${name} callId=${JSON.stringify(callId)}`);
  if (!callId) console.warn("[tool] empty call_id — the backend didn't tag the call, can't return a function_call_output");

  /** @type {{ output: string, image?: string }} */
  let result = { output: "" };
  try {
    if (name === "web_search") {
      const query = typeof args.query === "string" ? args.query : "";
      result.output = await execWebSearch(query);
    } else if (OUTDOOR_TOOL_NAMES.has(name)) {
      result.output = await runOutdoorTool(name, args);
    } else if (name === "camera_snapshot") {
      const dataUrl = captureSnapshot();
      if (dataUrl) {
        if (DEBUG) console.debug(`[tool] camera_snapshot captured frame (${dataUrl.length} chars), sending image + output`);
        result = { output: "Snapshot captured from the webcam and attached as an image.", image: dataUrl };
        flashPreview();
      } else {
        console.warn("[tool] camera_snapshot: no frame — camera off or not ready");
        result.output = "The camera is not available right now.";
      }
    } else {
      result.output = `Unknown tool: ${name}`;
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    result.output = `Tool failed: ${msg}`;
    if (OUTDOOR_TOOL_NAMES.has(name)) {
      window.dispatchEvent(new CustomEvent("fitness-domain-result", {
        detail: { view: "outdoors", kind: name, error: msg },
      }));
    }
  }
  return result;
}

/** @param {string} query @returns {Promise<string>} */
async function execWebSearch(query) {
  if (!query) return "No query provided.";
  /** @type {Record<string, string>} */
  const body = { query };
  // Only send a user key when there's no server key (server prefers its own).
  if (!serverSearchKey && userSearchKey) body.key = userSearchKey;

  const res = await fetch("api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = String(res.status);
    try { const j = await res.json(); if (j.detail) detail = j.detail; } catch {}
    throw new Error(`search error (${detail})`);
  }
  const json = await res.json();
  // Date-stamp the header so the model treats these as fresh realtime facts
  // rather than its (older) training knowledge.
  const today = new Date().toISOString().slice(0, 10);
  /** @type {string[]} */
  const lines = [`Google search result from ${today}:`];
  if (json.answer) lines.push(`Answer: ${json.answer}`);
  for (const r of json.results || []) {
    lines.push(`- ${r.title}: ${r.snippet} (${r.url})`);
  }
  return lines.length > 1 ? lines.join("\n") : `${lines[0]}\nNo results found.`;
}

/** @param {string | undefined} url */
async function showBlockchainPublicSummary(url) {
  const status = $("#blockchain-summary-status");
  if (!status) return;
  if (!url) {
    status.textContent = "尚未設定公開摘要。";
    return;
  }

  status.textContent = "正在載入公開摘要…";
  const { summary } = await fetchBlockchainPublicSummary({ url });
  if (!summary) {
    status.textContent = "目前無法取得公開摘要。";
    return;
  }

  const { publicEvents, generatedAt, latestAnchor } = summary;
  const anchor = latestAnchor
    ? `最近一次錨定於 ${latestAnchor.anchoredAt}，鏈 ID 為 ${latestAnchor.chainId}，交易雜湊為 ${latestAnchor.txHash}。`
    : "目前沒有錨定紀錄。";
  status.textContent = `公開事件共 ${publicEvents} 筆。摘要產生時間為 ${generatedAt}。${anchor}`;
}

/** Learn server config (search key + connection target), then refresh the UI. */
async function fetchConfig() {
  try {
    const res = await fetch("api/config");
    if (res.ok) {
      const json = await res.json();
      blockchainSummaryUrl = json.blockchainPublicSummaryUrl || "";
      void showBlockchainPublicSummary(blockchainSummaryUrl);
      serverSearchKey = !!json.search;
      lbMode = !!json.lb;
      // Fail closed: never enable browser-direct S2S from client configuration.
      allowDirect = false;
      // This is the public, authenticated proxy URL, never the upstream address.
      const configuredRealtimeUrl = (json.realtimeUrl || "").trim();
      const configuredS2sUrl = (json.s2sUrl || "").trim();
      const proxyUrl = new URL("/v1/realtime", window.location.href);
      proxyUrl.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      pinnedUrl = configuredRealtimeUrl || (configuredS2sUrl ? proxyUrl.toString() : "");
      fallbackReady = !!json.textFallbackReady;
      fallbackConfigLoaded = true;
      // WebRTC transport: offered only when the deploy pins the URL (the
      // /api/calls proxy refuses to forward anywhere else).
      rtcAvailable = !!json.rtc;
      iceServers = Array.isArray(json.iceServers) ? json.iceServers : [];
      startupGreeting = typeof json.startupGreeting === "string"
        ? json.startupGreeting.trim()
        : "";
      const avatarAllowed = await (/** @type {any} */ (window).avatarAccessReady || Promise.resolve(false));
      avatarConfigured = await avatar.checkBackend(avatarAllowed && !!json.avatar, globalThis.fetch, avatarAllowed && !!json.liveTalking);
      // The conversation-time limiter rides on the LB being present.
      limiterOn = lbMode;
    }
    // Non-OK response: keep browser-direct connections disabled.
  } catch {
    // Config unavailable: do not fall back to a user-supplied S2S URL.
  }
  if (DEBUG) console.debug(`[ui] config: allowDirect=${allowDirect} lbMode=${lbMode}`);
  // Usage chip + remaining-budget (no-op / hidden when the limiter is off).
  void account.refresh();
  syncToolsUi();
  syncConnectionUi();
}

window.addEventListener("avatar-access-changed", () => { void fetchConfig(); });

/**
 * Resolve the same-origin server-side realtime path; never use a user URL.
 * @returns {{ sessionUrl: string } | { directUrl: string }}
 */
function connectionTarget() {
  if (lbMode) return { sessionUrl: "api/session" };
  const url = new URL(pinnedUrl || '/v1/realtime', window.location.href);
  if (url.protocol === 'https:') url.protocol = 'wss:';
  else if (url.protocol === 'http:') url.protocol = 'ws:';
  return { directUrl: url.toString() };
}

/**
 * Normalise a user-typed server address into a realtime WebSocket URL.
 * Accepts bare hosts (`localhost:8080`), http(s) URLs, or ws(s) URLs, and adds
 * the `/v1/realtime` path when none is given. A full connect URL (with path
 * and/or query) is preserved as-is.
 * @param {string} raw @returns {string}
 */
function buildDirectWsUrl(raw) {
  let s = (raw || "").trim();
  if (!s) return "";
  if (!/^wss?:\/\//i.test(s)) {
    if (/^https?:\/\//i.test(s)) {
      s = s.replace(/^http/i, "ws"); // http→ws, https→wss
    } else {
      const isLocal = /^(localhost|127\.0\.0\.1|\[::1\])(:|\/|$)/i.test(s);
      s = (isLocal ? "ws://" : "wss://") + s;
    }
  }
  try {
    const u = new URL(s);
    if (u.pathname === "" || u.pathname === "/") u.pathname = "/v1/realtime";
    return u.toString();
  } catch {
    return s;
  }
}

/** Create + resume an AudioContext synchronously (must run inside the user
 *  gesture so iOS lets it start). Returns null if construction fails. */
function createResumedAudioContext() {
  try {
    const Ctx = window.AudioContext || /** @type {any} */ (window).webkitAudioContext;
    const ctx = new Ctx({ latencyHint: "interactive" });
    // Start a one-sample silent source while the click is still active. This
    // survives the microphone permission dialog on browsers that otherwise
    // suspend Web Audio before the first TTS packet arrives.
    const source = ctx.createBufferSource();
    source.buffer = ctx.createBuffer(1, 1, ctx.sampleRate);
    source.connect(ctx.destination);
    source.start();
    if (ctx.state === "suspended") void ctx.resume().catch(() => {});
    return /** @type {AudioContext} */ (ctx);
  } catch (err) {
    console.warn("[main] AudioContext init failed:", err);
    return null;
  }
}

/** Read the editable settings out of the form. The URL field is only honoured
 *  in free direct mode — in LB mode it's hidden, and when the deploy pins a
 *  URL it's read-only, so the user's saved URL survives either way. The
 *  transport select is only honoured while selectable, so a saved "webrtc"
 *  survives a visit to a deploy that can't offer it. */
function readSettingsFromForm() {
  return {
    directUrl: allowDirect && !pinnedUrl ? inputLbUrl.value.trim() : settings.directUrl,
    character: inputCharacter.value || settings.character,
    voice: inputVoice.value || DEFAULT_VOICE,
    instructions: inputInstructions.value.trim() || DEFAULT_INSTRUCTIONS,
    noiseGate: readGateThreshold(),
    transport: /** @type {"ws" | "webrtc"} */ (
      transportSelectable()
        ? (inputTransport.value === "webrtc" ? "webrtc" : "ws")
        : settings.transport
    ),
    audioInputId: inputAudioInput.value || "",
    audioOutputId: inputAudioOutput.value || "",
  };
}

/** Gate threshold (dBFS) currently shown on the slider, clamped to range. */
function readGateThreshold() {
  const v = Math.round(Number(inputNoiseGate.value));
  if (!Number.isFinite(v)) return GATE_OFF_DB;
  return Math.min(GATE_MAX_DB, Math.max(GATE_OFF_DB, v));
}

/** Whether the transport picker is live: env-pinned direct mode only. The
 *  /api/calls proxy forwards exclusively to SPEECH_TO_SPEECH_URL, so without
 *  the pin there is nowhere safe to send a WebRTC offer. */
function transportSelectable() {
  return allowDirect && !!pinnedUrl && rtcAvailable;
}

/** The transport the next conversation will actually use. */
function effectiveTransport() {
  return transportSelectable() && settings.transport === "webrtc" ? "webrtc" : "ws";
}

/** Reflect transport availability + selection into Settings, and hide the
 *  noise gate when WebRTC is picked (the gate lives in the WS capture
 *  worklet; the WebRTC mic path sends the raw track). */
function syncTransportUi() {
  // Hidden in LB mode (nothing to choose); visible-but-locked in un-pinned
  // direct mode so the option is discoverable along with what unlocks it.
  transportField.hidden = !allowDirect;
  const selectable = transportSelectable();
  inputTransport.disabled = !selectable;
  inputTransport.value = selectable && settings.transport === "webrtc" ? "webrtc" : "ws";
  transportHint.textContent = selectable
    ? "How audio travels to the server. Applies on the next conversation."
    : "WebRTC needs a server URL pinned by the deployment (SPEECH_TO_SPEECH_URL).";
  gateField.hidden = effectiveTransport() === "webrtc";
}

/** Adapt the connection field to the mode learned from /api/config. */
function syncConnectionUi() {
  syncTransportUi();
  if (pinnedUrl) {
    // Deploy-pinned URL: show it, but locked — the deployment owns it.
    connField.hidden = false;
    inputLbUrl.value = pinnedUrl;
    inputLbUrl.readOnly = true;
    connHint.classList.remove("error");
    connHint.textContent = "Speech-to-speech server URL pinned by this deployment.";
  } else if (allowDirect) {
    // Direct mode: the user sets their own s2s server URL.
    connField.hidden = false;
    inputLbUrl.value = settings.directUrl;
    inputLbUrl.readOnly = false;
    inputLbUrl.placeholder = "http://localhost:port";
    connHint.classList.remove("error");
    connHint.textContent =
      "URL of your speech-to-speech server, e.g. http://localhost:8080 (the app adds /v1/realtime).";
  } else {
    // LB mode: the load balancer URL is deployment-owned — hide it entirely so
    // its address is never exposed in Settings.
    connField.hidden = true;
  }
}

/** True when the user must supply a server URL before connecting (direct mode
 *  with nothing set). */
function missingServerUrl() {
  return allowDirect && !pinnedUrl && !buildDirectWsUrl(settings.directUrl);
}

/** Open Settings and point the user at the empty server-URL field. */
function promptServerUrl() {
  if (settingsModal.open) syncConnectionUi();
  else openSettings();
  connHint.textContent = "Set the speech-to-speech server URL to start.";
  connHint.classList.add("error");
  inputLbUrl.focus();
}

settingsForm.addEventListener("submit", (event) => {
  const submitter = /** @type {HTMLButtonElement | null} */ ((/** @type {SubmitEvent} */ (event)).submitter);
  if (submitter?.value !== "save") return;
  textFallback.stop();

  settings = readSettingsFromForm();
  saveSettings(settings);
  avatar.setCharacter(settings.character, characterPresets[settings.character]);
  avatar.setAudioOutput(settings.audioOutputId);

  // Voice + instructions can apply to a live session without reconnecting; a
  // changed connection URL only takes effect on the next restart. Speaker
  // output can switch live when the browser supports AudioContext.setSinkId;
  // mic device changes need a Restart (new getUserMedia stream).
  if (client && LIVE_STATES.has(currentState)) {
    client.updateSession({ voice: settings.voice, instructions: sessionInstructions(settings.instructions) });
    if (typeof client.setAudioOutputDevice === "function") {
      void client.setAudioOutputDevice(settings.audioOutputId);
    }
  }
});

// The noise gate applies live (worklet param), so tune it without a restart:
// update the label/marker, persist, and push straight to the running client.
inputNoiseGate.addEventListener("input", () => {
  setGateThreshold(readGateThreshold());
});

// Transport persists on change (like the gate) and takes effect on the next
// conversation; the gate field previews its WS-only availability right away.
inputTransport.addEventListener("change", () => {
  if (!transportSelectable()) return;
  settings.transport = inputTransport.value === "webrtc" ? "webrtc" : "ws";
  localStorage.setItem(STORAGE_KEYS.transport, settings.transport);
  syncTransportUi();
});

restartBtn.addEventListener("click", async () => {
  if (currentState === "connecting") return; // a connect is already underway
  settings = readSettingsFromForm();
  saveSettings(settings);
  if (missingServerUrl()) { promptServerUrl(); return; } // keep settings open
  settingsModal.close();
  // Grab the AudioContext NOW, inside the click gesture — teardown() awaits, and
  // creating it afterwards would fall outside the gesture (silent on iOS).
  const audioContext = createResumedAudioContext();
  try {
    if (client) await teardown();
    await doStart(audioContext);
  } catch (err) {
    await handleStartError(err);
  }
});

circleBtn.addEventListener("click", async () => {
  try {
    if (textOnlySession && client && LIVE_STATES.has(currentState)) {
      const audioContext = createResumedAudioContext();
      await teardown();
      await doStart(audioContext);
    } else if (currentState === "idle" || currentState === "error") {
      if (missingServerUrl()) { promptServerUrl(); return; }
      await doStart();
    } else if (LIVE_STATES.has(currentState) && client) {
      const running = await client.resumeAudio(true);
      setCaption(running ? "声音已启用" : "浏览器仍在阻止声音，请在设置中测试扬声器", running ? "" : "error");
    }
  } catch (err) {
    await handleStartError(err);
  }
});

testSpeakerBtn.addEventListener("click", async () => {
  if (client && LIVE_STATES.has(currentState)) {
    const running = await client.resumeAudio(true);
    audioOutputHint.textContent = running
      ? "已播放测试音。如果仍听不到，请切换上面的扬声器。"
      : "浏览器阻止了播放。请再点一次测试扬声器。";
    audioOutputHint.classList.toggle("error", !running);
    return;
  }
  const ctx = createResumedAudioContext();
  if (!ctx) {
    audioOutputHint.textContent = "浏览器无法创建音频输出。";
    audioOutputHint.classList.add("error");
    return;
  }
  try {
    if (settings.audioOutputId && typeof /** @type {any} */ (ctx).setSinkId === "function") {
      await /** @type {any} */ (ctx).setSinkId(settings.audioOutputId);
    }
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    const now = ctx.currentTime;
    oscillator.frequency.value = 660;
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(0.12, now + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.16);
    oscillator.connect(gain).connect(ctx.destination);
    oscillator.start(now);
    oscillator.stop(now + 0.17);
    oscillator.addEventListener("ended", () => void ctx.close(), { once: true });
    audioOutputHint.textContent = "已播放测试音。如果仍听不到，请切换上面的扬声器。";
    audioOutputHint.classList.remove("error");
  } catch (error) {
    void ctx.close().catch(() => {});
    audioOutputHint.textContent = "测试音播放失败，请换用 Chrome 或 Edge。";
    audioOutputHint.classList.add("error");
  }
});

/** A failed start is either the daily limit (show the modal, return to idle) or
 *  a real fault (surface it). doStart already closed any orphan AudioContext.
 *  @param {any} err */
async function handleStartError(err) {
  if (err && err.code === "login-required") {
    await teardown();
    setState("error");
    setCaption("Sign in again to continue.", "error");
    account.showLoginRequired(err.loginUrl);
    return;
  }
  if (err && err.code === "limit") {
    await teardown();
    account.showLimit(err.tier);
    return;
  }
  // The user left the queue (close() aborted the wait): teardown already reset
  // the UI to idle, so there's nothing to report.
  if (err && err.code === "aborted") return;
  // The whole waiting line is full: a warm, reassuring modal rather than an error.
  if (err && err.code === "queue-full") {
    await teardown();
    account.showBusy();
    return;
  }
  // Our place lapsed (ticket reaped, or the join window ran out). Recoverable, not
  // a fault: land on the retry state with a kind, plain-language reason.
  if (err && (err.code === "queue-expired" || err.code === "join-expired")) {
    await teardown();
    setState("error");
    setCaption(
      err.code === "join-expired"
        ? "Your spot expired. Tap to rejoin."
        : "That took a while. Tap to rejoin.",
      "error",
    );
    return;
  }
  await onFatalError(err);
}

micBtn.addEventListener("click", () => {
  if (!micStream || !client) return;
  micMuted = !micMuted;
  syncMicMuteState();
  micBtn.classList.toggle("muted", micMuted);
  micBtn.setAttribute("aria-label", micMuted ? "Unmute" : "Mute");
  micBtn.title = micMuted ? "Unmute" : "Mute";
});

stopBtn.addEventListener("click", async () => {
  textFallback.stop();
  await teardown();
});

// "Leave queue": tear down the pending connect (aborts the poll wait) and drop
// our place in line. Same teardown path as stopping a live call.
leaveQueueBtn.addEventListener("click", async () => {
  await teardown();
});

// "Join now": accept the held slot. The click is a user gesture, so the client
// re-resumes the AudioContext here (iOS) before dialing.
joinQueueBtn.addEventListener("click", () => {
  stopJoinCountdown();
  if (client) client.join();
});

const MIC_CONSTRAINTS_BASE = {
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
};

/** @returns {MediaStreamConstraints} */
function micConstraints() {
  /** @type {MediaTrackConstraints} */
  const audio = { ...MIC_CONSTRAINTS_BASE };
  if (settings.audioInputId) {
    // ideal (not exact): if the saved device was unplugged, fall back quietly.
    audio.deviceId = { ideal: settings.audioInputId };
  }
  return { audio };
}

/** True when Web Audio can route playback to a chosen output device. */
function supportsAudioOutputSelection() {
  const Ctx = window.AudioContext || /** @type {any} */ (window).webkitAudioContext;
  return typeof Ctx?.prototype?.setSinkId === "function";
}

/**
 * Rebuild the mic/speaker <select>s from enumerateDevices. Labels are blank
 * until mic permission has been granted at least once.
 */
async function refreshAudioDeviceLists() {
  const canPickOutput = supportsAudioOutputSelection();
  inputAudioOutput.disabled = !canPickOutput;
  audioOutputHint.textContent = canPickOutput
    ? "Where assistant audio plays. Can change live while connected."
    : "Speaker selection needs a browser with AudioContext.setSinkId (Chrome/Edge).";

  /** @type {MediaDeviceInfo[]} */
  let devices = [];
  try {
    devices = await navigator.mediaDevices.enumerateDevices();
  } catch (err) {
    console.warn("[main] enumerateDevices failed:", err);
  }

  const inputs = devices.filter((d) => d.kind === "audioinput");
  const outputs = devices.filter((d) => d.kind === "audiooutput");
  const labelsReady = devices.some((d) => d.label);

  fillDeviceSelect(inputAudioInput, inputs, settings.audioInputId, "Microphone");
  fillDeviceSelect(inputAudioOutput, outputs, settings.audioOutputId, "Speaker");

  if (!labelsReady) {
    // Permission unlocks real device names; keep it quiet — user can tap Start
    // or we unlock when they already connected once this session.
    const hint = inputAudioInput.parentElement?.querySelector("small");
    if (hint) {
      hint.textContent =
        "Allow microphone access (tap Start once) to see device names. Mic changes apply on Restart.";
    }
  } else {
    const hint = inputAudioInput.parentElement?.querySelector("small");
    if (hint) hint.textContent = "Applies on the next conversation (or Restart).";
  }
}

/**
 * @param {HTMLSelectElement} select
 * @param {MediaDeviceInfo[]} devices
 * @param {string} selectedId
 * @param {string} fallbackLabel
 */
function fillDeviceSelect(select, devices, selectedId, fallbackLabel) {
  const prev = selectedId || select.value || "";
  select.replaceChildren();
  const def = document.createElement("option");
  def.value = "";
  def.textContent = "System default";
  select.appendChild(def);
  devices.forEach((d, i) => {
    const opt = document.createElement("option");
    opt.value = d.deviceId;
    opt.textContent = d.label || `${fallbackLabel} ${i + 1}`;
    select.appendChild(opt);
  });
  // Keep a saved id even if it isn't currently listed (unplugged); browser
  // will fall back via ideal constraints / setSinkId errors.
  if (prev && ![...select.options].some((o) => o.value === prev)) {
    const missing = document.createElement("option");
    missing.value = prev;
    missing.textContent = `${fallbackLabel} (saved, not found)`;
    select.appendChild(missing);
  }
  select.value = prev;
  if (select.value !== prev) select.value = "";
}

if (navigator.mediaDevices?.addEventListener) {
  navigator.mediaDevices.addEventListener("devicechange", () => {
    if (settingsModal.open) void refreshAudioDeviceLists();
  });
}

/** Prompt for mic permission up front, then immediately release the tracks so no
 *  recording indicator lingers during a queue wait. Throws a friendly error if the
 *  user denies. */
async function primeMicPermission() {
  try {
    const s = await navigator.mediaDevices.getUserMedia(micConstraints());
    await preferPhysicalMic();
    for (const track of s.getTracks()) track.stop();
  } catch (err) {
    throw new Error(
      `Microphone access denied${err instanceof Error ? `: ${err.message}` : ""}`,
    );
  }
}

/** On this Mac, avoid a system default that may point at Teams/WeMeet. Once
 * permission reveals labels, prefer the physical built-in mic unless the user
 * has already chosen a device. */
async function preferPhysicalMic() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const selected = devices.find((device) =>
      device.kind === "audioinput" && device.deviceId === settings.audioInputId
    );
    // Preserve an explicit physical-device choice. The browser's synthetic
    // `default` entry is not explicit: on this Mac it currently resolves to a
    // Bluetooth headset that may expose a silent mic. Replace default, missing,
    // and virtual selections with the known-good built-in microphone.
    if (
      selected
      && selected.deviceId !== "default"
      && !/Teams|WeMeet|Virtual/i.test(selected.label)
    ) return;
    const builtIn = devices.find((device) =>
      device.kind === "audioinput"
      && /MacBook Pro Microphone|Built-in/i.test(device.label)
      && device.deviceId
      && device.deviceId !== "default"
    );
    if (!builtIn) return;
    settings.audioInputId = builtIn.deviceId;
    localStorage.setItem(STORAGE_KEYS.audioInputId, builtIn.deviceId);
    inputAudioInput.value = builtIn.deviceId;
    console.info(`[audio] using built-in microphone: ${builtIn.label}`);
  } catch (error) {
    console.warn("[audio] could not choose built-in microphone:", error);
  }
}

/** Acquire the live capture stream once a slot is granted. Permission was primed
 *  in the tap gesture, so this is silent. Stored module-side for mute + teardown. */
async function acquireMicStream() {
  micStream = await navigator.mediaDevices.getUserMedia(micConstraints());
  return micStream;
}

/** @param {number} position Update the queued caption ("You're #N in line"). */
function onQueuePosition(position) {
  const n = Number(position) || 0;
  setCaption(n > 0 ? `You're #${n} in line` : "Finding you a spot…", "muted");
}

// ── "Your turn" join countdown ──────────────────────────────────────────────
// While a slot is held for us, show how long is left to accept it. The client's
// join gate expires just before the load balancer reclaims the slot.
let joinCountdownTimer = 0;

/** @param {number} sec */
function startJoinCountdown(sec) {
  stopJoinCountdown();
  let left = Math.max(0, Math.floor(sec));
  const paint = () => {
    joinQueueBtn.textContent = left > 0 ? `Join now (${left}s)` : "Join now";
  };
  paint();
  joinCountdownTimer = window.setInterval(() => {
    left -= 1;
    if (left <= 0) {
      stopJoinCountdown();
      joinQueueBtn.textContent = "Join now";
      return;
    }
    paint();
  }, 1000);
}

function stopJoinCountdown() {
  if (joinCountdownTimer) {
    clearInterval(joinCountdownTimer);
    joinCountdownTimer = 0;
  }
}

/**
 * Start a conversation. Pass a pre-created AudioContext when the caller already
 * made one inside the tap/click gesture (required on iOS); otherwise one is
 * created here, which is still inside the gesture for a direct orb tap.
 * @param {AudioContext | null} [audioContext]
 * @param {boolean} [textOnly]
 */
async function doStart(audioContext = null, textOnly = false) {
  textFallback.stop();
  const transport = textOnly ? "ws" : effectiveTransport();
  textOnlySession = textOnly;
  // Resolve the target before touching mic/audio so a misconfiguration (e.g.
  // direct mode with no URL) fails fast with a clear message. Over WebRTC the
  // browser never dials the s2s server itself — the offer goes to the
  // same-origin /api/calls proxy — so there is no target to resolve.
  const target = transport === "webrtc" ? null : connectionTarget();
  activeTransport = transport;
  // The radial gate arc (threshold handle around the mic button) is a WS
  // feature; over WebRTC only the mute button remains.
  document.body.classList.toggle("rtc-live", transport === "webrtc");

  chat.clear();
  chat.reset();
  setState("connecting");
  setCaption(textOnly ? "正在連線…" : "Asking for mic…", "muted");

  // Create + resume the AudioContext SYNCHRONOUSLY, still inside the gesture.
  // iOS Safari only starts an AudioContext from a user gesture; if we waited
  // until after the getUserMedia / session-creation awaits below, it would stay
  // suspended and the whole pipeline would be silent.
  if (!audioContext) audioContext = createResumedAudioContext();

  // Prime the mic permission now (get the prompt out of the way up front), then
  // release it. The real capture stream is acquired only once a slot is granted
  // (see acquireMicStream), so the mic 'in use' indicator never lights while we
  // sit in the queue. Permission persists, so the later acquire is silent.
  try {
    if (!textOnly) await primeMicPermission();
  } catch (err) {
    if (audioContext) void audioContext.close().catch(() => {});
    throw err;
  }

  // The webcam is started on arrival (autoStartCamera), so nothing to do here;
  // a still-pending grant just means the snapshot tool isn't ready yet.

  const common = {
    voice: settings.voice,
    instructions: sessionInstructions(settings.instructions),
    startupGreeting: textOnly ? "" : startupGreeting,
    ...(textOnly ? { textOnly: true } : { acquireMic: acquireMicStream }),
    tools: activeToolDefs(),
    audioOutputId: settings.audioOutputId || "",
    deferOutputAudio: avatarConfigured && transport === "ws",
    executeTool: async ({ name, arguments: args, callId }) => {
      let parsedArgs = {};
      try { parsedArgs = JSON.parse(args || "{}"); } catch { /* keep empty */ }
      window.dispatchEvent(new CustomEvent("fitness-agent-event", {
        detail: { kind: "call", name, arguments: parsedArgs, callId },
      }));
      chat.onToolCall(name);
      const result = await runTool(name, args, callId);
      if (client === c) {
        chat.onToolResult(name, args, result.output, result.image);
        window.dispatchEvent(new CustomEvent("fitness-agent-event", {
          detail: { kind: "result", name, output: result.output, imageAttached: Boolean(result.image), callId },
        }));
      }
      return result;
    },
    ...(audioContext ? { audioContext } : {}),
  };
  const c = target === null
    ? new S2sRealtimeClient({
        transport: "webrtc",
        callsUrl: "api/calls",
        iceServers,
        ...common,
      })
    : new S2sRealtimeClient({
        transport: "websocket",
        ...target,
        noiseGate: gateParams(settings.noiseGate),
        ...common,
      });
  client = c;
  c.setMuted(micMuted || userAudioReplaying);

  c.addEventListener("queue", (e) => {
    const { position, queueId } = /** @type {CustomEvent<{ position: number; queueId: string }>} */ (e).detail;
    if (queueId) queuedTicketId = queueId;
    onQueuePosition(position);
  });

  c.addEventListener("ready-to-join", (e) => {
    const { info, expiresSec } = /** @type {CustomEvent<{ info: import("./features/realtime/client.js").SessionInfo; expiresSec: number }>} */ (e).detail;
    // A slot is held for us. We're out of the queue now, so drop the ticket ref.
    // Track the granted session id already so that leaving (or letting the timer
    // lapse) refunds the budget the server reserved at claim, even before we dial.
    queuedTicketId = "";
    if (info?.sessionId) {
      trackedSessionId = info.sessionId;
      trackedTier = info.tier || "anon";
    }
    startJoinCountdown(expiresSec);
  });

  c.addEventListener("status", (e) => {
    const detail = /** @type {CustomEvent<{ status: string }>} */ (e).detail;
    onClientStatus(detail.status);
    if (detail.status === "ai-speaking") chat.onAssistantActivity();
  });
  c.addEventListener("transcript", (e) => {
    const d = /** @type {CustomEvent<{ role: "user" | "assistant"; text: string; partial: boolean; itemId?: string; responseId?: string }>} */ (e).detail;
    chat.onTranscript(d);
    if (d.role === "user" && !d.partial && d.text) {
      window.dispatchEvent(new CustomEvent("fitness-conversation-text", { detail: { text: d.text, itemId: d.itemId } }));
    }
  });
  c.addEventListener("user-turn-started", (e) => {
    const detail = /** @type {CustomEvent<{ itemId?: string }>} */ (e).detail;
    chat.onUserTurnStarted(detail);
    avatar.cancel();
  });
  c.addEventListener("user-turn-stopped", (e) => {
    const detail = /** @type {CustomEvent<{ itemId?: string }>} */ (e).detail;
    chat.onUserTurnStopped(detail);
  });
  c.addEventListener("user-audio", (e) => {
    const detail = /** @type {CustomEvent<{ itemId?: string; audio: Blob; durationMs?: number; truncated?: boolean }>} */ (e).detail;
    chat.onUserAudio(detail);
  });

  c.addEventListener("response-finished", (e) => {
    const detail = /** @type {CustomEvent<{ responseId: string; status: string; audible?: boolean; transcript?: string; usage?: { total_tokens?: number; input_tokens?: number; output_tokens?: number } | null }>} */ (e).detail;
    chat.onResponseFinished(detail);
    if (detail.status === "completed" && detail.transcript) {
      window.dispatchEvent(new CustomEvent("fitness-assistant-response", { detail: { text: detail.transcript } }));
    }
    if (detail.usage) {
      window.dispatchEvent(new CustomEvent("fitness-agent-event", { detail: { kind: "usage", usage: detail.usage } }));
    }
    if (detail.status === "failed" || detail.status === "incomplete") {
      setCaption("回覆未完成，請稍後重試。", "error");
    } else if (detail.status === "completed" && detail.transcript && !detail.audible) {
      setCaption("已收到文字回覆，但沒有收到語音。", "error");
    }
  });
  c.addEventListener("output-audio-chunk", (e) => {
    const detail = /** @type {CustomEvent<{audio: Blob; pcm: ArrayBuffer; responseId: string; chunkIndex: number; final: boolean}>} */ (e).detail;
    avatar.renderChunk(detail, (pcm) => {
      if (client === c) c.playPcm16(pcm);
    });
  });
  c.addEventListener("output-audio-stream-end", (e) => {
    const detail = /** @type {CustomEvent<{responseId: string}>} */ (e).detail;
    avatar.finishResponse(detail.responseId);
  });
  c.addEventListener("audio-interrupted", () => avatar.cancel());
  c.addEventListener("audio-state", (e) => {
    const detail = /** @type {CustomEvent<{ state: string; receivedBytes?: number }>} */ (e).detail;
    if (detail.receivedBytes && detail.state !== "running") {
      setCaption("语音已生成，但浏览器拦截了播放。点圆球启用声音。", "error");
    }
    // 一次性診斷回報：手機上看不到 console，把音訊圖狀態送回伺服器供排查
    if (detail.receivedBytes && !window.__diagSent) {
      window.__diagSent = true;
      void fetch("api/diag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ua: navigator.userAgent,
          ctxState: c._ctx?.state ?? null,
          ctxRate: c._ctx?.sampleRate ?? null,
          playbackNode: !!c._playbackNode,
          captureNode: !!c._captureNode,
          deferred: !!c._deferOutputAudio,
          avatarEnabled: avatarConfigured,
          transport: activeTransport,
          receivedBytes: detail.receivedBytes,
        }),
      }).catch(() => {});
    }
  });
  c.addEventListener("error", (e) => {
    const detail = /** @type {CustomEvent<{ error: unknown }>} */ (e).detail;
    void onFatalError(detail.error);
  });
  c.addEventListener("server-error", (e) => {
    // Non-fatal: the backend reported an error mid-session. Log it, keep the
    // socket and the conversation alive (the model can recover on its own).
    const detail = /** @type {CustomEvent<{ error: unknown }>} */ (e).detail;
    const msg = detail.error instanceof Error ? detail.error.message : String(detail.error);
    console.warn("[main] server error (non-fatal):", msg);
    setCaption("服務發生錯誤，請檢查連線後再試。", "error");
  });
  c.addEventListener("session", (e) => {
    const info = /** @type {CustomEvent<{ info: import("./features/realtime/client.js").SessionInfo }>} */ (e).detail.info;
    console.log("[ws] session created:", info.sessionId);
    // A slot was granted — we're out of the queue; drop the ticket reference so
    // teardown doesn't try to leave a line we already left.
    queuedTicketId = "";
    // A metered tier (anon / free): heartbeat so the server can extend the
    // reservation and tell us when the daily budget runs out. PRO isn't limited.
    if (info.limited && info.sessionId) {
      trackedSessionId = info.sessionId;
      trackedTier = info.tier || "anon";
      startHeartbeat(info.heartbeatSec || 5);
    }
  });
  c.addEventListener("input-level", (e) => {
    const { rms } = /** @type {CustomEvent<{ rms: number }>} */ (e).detail;
    paintInputLevel(rms);
  });

  try {
    await c.connect();
  } catch (err) {
    // The grant can be refused (402 → limit) or the dial can fail. In LB mode
    // the AudioContext hasn't been adopted by the client yet (the session POST
    // runs first), so close the one we created here to avoid leaking it.
    if (audioContext) void audioContext.close().catch(() => {});
    throw err;
  }
}

// ── Conversation-time heartbeat ─────────────────────────────────────────────

/** Ping the server every `sec` seconds so it can meter the live session; when
 *  it reports the daily budget is spent, cut the call and show the limit modal.
 *  @param {number} sec */
function startHeartbeat(sec) {
  stopHeartbeat();
  heartbeatTimer = window.setInterval(async () => {
    if (!trackedSessionId) return;
    try {
      const res = await fetch("api/session/heartbeat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sessionId: trackedSessionId }),
        keepalive: true,
      });
      const json = await res.json().catch(() => ({}));
      if (json.expired) await onLimitReached();
    } catch (err) {
      // A transient network blip shouldn't kill the call; the next tick retries.
      if (DEBUG) console.debug("[ui] heartbeat failed:", err);
    }
  }, Math.max(1, sec) * 1000);
}

function stopHeartbeat() {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer);
    heartbeatTimer = 0;
  }
}

/** The server cut the live session: tear down and explain why. */
async function onLimitReached() {
  const tier = trackedTier;
  stopHeartbeat();
  await teardown();
  account.showLimit(tier);
}

/** Tell the server a session ended so it reconciles + refunds the unused chunk.
 *  Uses sendBeacon so it still fires when the tab is closing. */
function endTrackedSession() {
  if (!trackedSessionId) return;
  const body = JSON.stringify({ sessionId: trackedSessionId });
  try {
    const blob = new Blob([body], { type: "application/json" });
    if (!navigator.sendBeacon("api/session/end", blob)) {
      void fetch("api/session/end", {
        method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true,
      }).catch(() => {});
    }
  } catch {
    // Best-effort; the server sweep reaps the session anyway.
  }
  trackedSessionId = "";
  trackedTier = "";
}

/** Leave the waiting queue so the LB frees our place. sendBeacon so it still
 *  fires on tab close; the LB also reaps the ticket on TTL as a backstop. */
function endQueueTicket() {
  if (!queuedTicketId) return;
  const body = JSON.stringify({ queueId: queuedTicketId });
  try {
    const blob = new Blob([body], { type: "application/json" });
    if (!navigator.sendBeacon("api/queue/end", blob)) {
      void fetch("api/queue/end", {
        method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true,
      }).catch(() => {});
    }
  } catch {
    // Best-effort; the LB reaps the ticket on TTL anyway.
  }
  queuedTicketId = "";
}

/** @param {string} status */
function onClientStatus(status) {
  switch (status) {
    case "creating-session":
    case "connecting":
      setState("connecting");
      break;
    case "queued":
      setState("queued");
      break;
    case "your-turn":
      setState("your-turn");
      break;
    case "connected":
      setState("listening");
      break;
    case "user-speaking":
      setState("user-speaking");
      break;
    case "processing":
      setState("processing");
      break;
    case "ai-speaking":
      setState("ai-speaking");
      break;
    case "closed":
      // teardown() will move us to idle
      break;
    case "error":
      setState("error");
      break;
  }
}

async function teardown() {
  stopHeartbeat();
  stopJoinCountdown();
  endTrackedSession();
  endQueueTicket();
  chat.reset({ dismiss: true });
  avatar.cancel();
  if (client) {
    try {
      await client.close();
    } catch (err) {
      console.warn("[main] error closing client:", err);
    }
    client = null;
  }
  if (micStream) {
    for (const track of micStream.getTracks()) track.stop();
    micStream = null;
  }
  // The webcam is independent of the call lifecycle (it runs while the user is
  // on the page), so we leave it on here — only the camera toggle stops it.
  micMuted = false;
  micBtn.classList.remove("muted");
  document.body.classList.remove("rtc-live");
  setState("idle");
  // Refresh the chip's remaining-today after the budget moved.
  if (limiterOn) void account.refresh();
}

/** @param {unknown} err */
async function onFatalError(err) {
  console.error("[main] fatal:", err);
  const message = err instanceof Error ? err.message : String(err);
  try {
    await teardown();
  } catch (teardownError) {
    console.warn("[main] error during fatal teardown:", teardownError);
  } finally {
    setState("error");
    setCaption(truncateError(message), "error");
  }
}

setState("idle");
chat.renderEmptyState();
initGateArc();
void fetchConfig();
void loadCharacterPresets();
// Start the webcam as soon as the user lands (camera tool defaults on), and
// react to later permission changes (re-grant after a denial re-enables it).
void autoStartCamera();
void watchCameraPermission();

// Reconcile a live session if the tab is closed/hidden mid-call (no teardown).
window.addEventListener("pagehide", () => { endTrackedSession(); endQueueTicket(); });

requestAnimationFrame(() => {
  document.body.classList.remove("booting");
});
