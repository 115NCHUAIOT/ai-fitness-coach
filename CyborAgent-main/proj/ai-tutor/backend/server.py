# -*- coding: utf-8 -*-
"""P0.5 語音助教後端：免按鍵即時對話。

管線：瀏覽器持續送 PCM16(16kHz) → Silero VAD 自動斷句 → whisper STT
      → LLM 串流逐句 → TTS 逐句送出 → 可隨時插話打斷。

跑法：
    export HF_HOME=/mnt/d/hf-cache
    export LLM_BASE_URL=http://172.17.64.1:8090/v1   # llama-server (Windows) 或 LM Studio
    export TTS_BACKEND=edge                          # edge | qwen（本地）
    ~/.venvs/chatterbox/bin/python -m uvicorn backend.server:app --host 0.0.0.0 --port 8765

通訊協定（JSON lines over WebSocket）：
  用戶端 → {type:"audio", data:<base64 PCM16 16kHz mono>}   # 持續串流，約每 100ms 一包
           {type:"text", text:"..."}                        # 純文字提問
  伺服端 → {type:"state", state:"listening|hearing|thinking|speaking"}
           {type:"text", text:"..."}      # 你（你：…）與助教逐句文字
           {type:"audio", data:<base64 mp3/wav>}            # 逐句語音
           {type:"audio_end"}             # 本回合語音結束
           {type:"interrupt"}             # 偵測到插話，請前端停止播放
           {type:"error", text:"..."}
"""
import asyncio
import base64
import datetime
import html as html_mod
import io
import json
import os
import re
import secrets
import subprocess
import tempfile
import urllib.parse
import urllib.request
import wave

import numpy as np
from fastapi import FastAPI, Response, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

app = FastAPI()

# --- 存取控制（HTTP Basic）--------------------------------------------
# 密碼一律由環境變數 TUTOR_PASS 提供（不寫在程式碼裡）；
# 設成空字串 TUTOR_PASS="" 即關閉驗證（本機除錯用）
AUTH_USER = os.environ.get("TUTOR_USER", "Shaun")
AUTH_PASS = os.environ.get("TUTOR_PASS")
if AUTH_PASS is None:
    raise RuntimeError("需設定環境變數 TUTOR_PASS（登入密碼）；本機除錯可設 TUTOR_PASS=\"\"")


def _authed(header):
    """驗證 Authorization: Basic ... 標頭。"""
    if not AUTH_PASS:
        return True
    if not header or not header.startswith("Basic "):
        return False
    try:
        user, _, pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except Exception:
        return False
    return secrets.compare_digest(user, AUTH_USER) and secrets.compare_digest(pw, AUTH_PASS)


@app.middleware("http")
async def _basic_auth(request, call_next):
    if not _authed(request.headers.get("authorization")):
        return Response(status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="CyborAgent"'})
    return await call_next(request)


FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://172.17.64.1:1234/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "")
MODE = os.environ.get("TUTOR_MODE", "default")
TTS_BACKEND = os.environ.get("TTS_BACKEND", "edge")  # edge | qwen
EDGE_PY = os.environ.get("EDGE_PY", "/home/user/dev/intel-station/.venv/bin/python")
EDGE_VOICE = os.environ.get("EDGE_VOICE", "zh-TW-HsiaoChenNeural")
TTS_REPO = os.environ.get("TTS_REPO", "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice")
REF_AUDIO = os.environ.get("REF_AUDIO", "")

SR = 16000
VAD_MIN_SILENCE_MS = int(os.environ.get("VAD_MIN_SILENCE_MS", "900"))
VAD_THRESHOLD = float(os.environ.get("VAD_THRESHOLD", "0.5"))
# 保險：silero 要 ~0.9s 靜音才判句尾；吵雜環境或手機喇叭回音可能永遠等不到，
# 狀態就會卡在「聽到你說話…」不回應。連續講超過這個秒數就強制收句。
VAD_MAX_UTTERANCE_S = float(os.environ.get("VAD_MAX_UTTERANCE_S", "20"))
RECENT_MAX = SR * 120  # ring buffer 保留 120 秒（VAD 回傳絕對樣本，不裁切較安全）
HISTORY_MAX = int(os.environ.get("HISTORY_MAX", "16"))  # 對話記憶保留最近 16 則（8 回合）

# --- Agent SOUL：人格/聲音設定（可透過 /api/soul 編輯，即改即生效）-------
SOUL_FILE = os.environ.get(
    "SOUL_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "soul.json"))
_soul = None

VOICE_OPTIONS = [
    {"id": "zh-TW-HsiaoChenNeural", "label": "曉臻（台灣女聲）"},
    {"id": "zh-TW-HsiaoYuNeural", "label": "曉雨（台灣女聲）"},
    {"id": "zh-TW-YunJheNeural", "label": "雲哲（台灣男聲）"},
    {"id": "zh-CN-XiaoxiaoNeural", "label": "曉曉（中國女聲）"},
    {"id": "zh-CN-YunxiNeural", "label": "雲希（中國男聲）"},
    {"id": "zh-CN-YunjianNeural", "label": "雲健（中國男聲）"},
]


def save_soul(s: dict):
    with open(SOUL_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


# --- LLM API 設定（介面可改，即改即生效；存 api.json）-------------------
API_FILE = os.environ.get(
    "API_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "api.json"))
_api_cfg = None


def _ensure_api_cfg() -> dict:
    global _api_cfg
    if _api_cfg is not None:
        return _api_cfg
    cfg = {
        "base_url": LLM_BASE_URL,
        "model": LLM_MODEL,
        "api_key": "lm-studio",
    }
    if os.path.exists(API_FILE):
        try:
            with open(API_FILE, encoding="utf-8") as f:
                saved = json.load(f)
            cfg.update({k: saved.get(k, cfg[k]) for k in cfg})
        except Exception:
            pass
    _api_cfg = cfg
    return _api_cfg


def save_api_cfg(cfg: dict):
    with open(API_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def api_history_add(base_url: str, model: str):
    """把使用過的 base_url+model 記進歷史（存 api.json 的 history 欄位）。"""
    cfg = _ensure_api_cfg()
    hist = cfg.get("history") or []
    entry = {
        "label": (model or base_url.rsplit("/", 1)[-1] or base_url),
        "base_url": base_url,
        "model": model,
    }
    hist = [e for e in hist if not (e.get("base_url") == base_url and e.get("model") == model)]
    hist.insert(0, entry)
    cfg["history"] = hist[:12]
    save_api_cfg(cfg)


def _ensure_soul() -> dict:
    """載入 soul.json；不存在就用 TUTOR_MODE 對應的預設人格建立。"""
    global _soul
    if _soul is not None:
        return _soul
    if os.path.exists(SOUL_FILE):
        try:
            with open(SOUL_FILE, encoding="utf-8") as f:
                _soul = json.load(f)
            return _soul
        except Exception:
            pass
    from .tutor import get_persona
    p = get_persona(MODE)
    _soul = {"name": p["name"], "voice": EDGE_VOICE, "system": p["system"]}
    save_soul(_soul)
    return _soul

_whisper = None
_tts = None
_llm = None
_silero_model = None


# --- 模型單例 ----------------------------------------------------------
def _get_llm():
    global _llm
    if _llm is None:
        from openai import OpenAI
        cfg = _ensure_api_cfg()
        _llm = OpenAI(
            base_url=cfg["base_url"],
            api_key=cfg.get("api_key") or "lm-studio",
            timeout=90.0,
            max_retries=1,
        )
    return _llm


def _get_whisper():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        # 裝置與精度可用環境變數調整：三個助理共用一張顯卡，whisper 常駐約 2.5GB
        # （device=cuda/float16）。改 cpu/int8 可把顯存讓給 CyborAssistant 的數位人口型，
        # 代價是語音辨識變慢幾秒。
        _whisper = WhisperModel(
            os.environ.get("WHISPER_MODEL", "mobiuslabsgmbh/faster-whisper-large-v3-turbo"),
            device=os.environ.get("WHISPER_DEVICE", "cuda"),
            compute_type=os.environ.get("WHISPER_COMPUTE", "float16"),
        )
    return _whisper


def _get_silero_model():
    """Silero 底層模型可共用（無狀態）；VADIterator 包裝才是有狀態的，需 per-session。"""
    global _silero_model
    if _silero_model is None:
        from silero_vad import load_silero_vad
        _silero_model = load_silero_vad(onnx=False)
    return _silero_model


def new_vad_iterator():
    from silero_vad import VADIterator
    return VADIterator(
        _get_silero_model(),
        threshold=VAD_THRESHOLD,
        sampling_rate=SR,
        min_silence_duration_ms=VAD_MIN_SILENCE_MS,
        speech_pad_ms=80,
    )


def _get_tts():
    global _tts
    if _tts is None:
        import torch
        from qwen_tts import Qwen3TTSModel
        _tts = Qwen3TTSModel.from_pretrained(
            TTS_REPO, device_map="cuda:0", dtype=torch.bfloat16,
            attn_implementation=None,
        )
    return _tts


# --- 語音工具 ----------------------------------------------------------
def pcm16_to_float(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


# whisper 術語提示（依 persona 模式）——避免 "Vue" 被聽成 "Vooda" 之類
STT_HINTS = {
    "default": "以下是普通話的中文提問。",
    "vue3": "以下是中文提問。可能提到程式名詞：Vue、Nuxt、ref、computed、reactive、Prisma、TypeScript、JavaScript、HTML、CSS、component、props。",
    "english": "This is an English conversation.",
}

# --- 即時搜尋（問題含「最新/新聞/價格…」時自動查）------------------------
WEB_TRIGGER = re.compile(
    r"(最新|現在|目前|今年|今天|昨天|新聞|即時|股價|匯率|天氣|多少錢|價格|評測|"
    r"推薦|發布|發佈|上市|下載|202[4-9]|"
    r"latest|current|news|price|weather|today|now|release)",
    re.I,
)


def _web_search_zh(q: str, n: int = 5):
    """DuckDuckGo 搜尋（ddgs 套件，免 key）。回傳 [{title, snip, url}, ...]。"""
    try:
        from ddgs import DDGS
        rows = []
        with DDGS() as d:
            rows = d.text(q[:80], region="wt-wt", safesearch="moderate", max_results=n)
        out = []
        for r in rows or []:
            title = (r.get("title") or "").strip()
            link = (r.get("href") or "").strip()
            body = (r.get("body") or "").strip()
            if title and link.startswith("http"):
                out.append({"title": title, "snip": body[:200], "url": link})
        return out
    except Exception:
        return []


def _search_to_text(results) -> str:
    return "\n".join(f"{i + 1}. {r['title']}：{r['snip']}" for i, r in enumerate(results))


def _fetch_full_text(results, max_pages: int = 3, per_page: int = 3500) -> str:
    """用 jina reader (r.jina.ai) 讀取搜尋結果網頁全文，回傳合併 markdown。

    跳過：內容太短、含錯誤訊息的頁面；依序嘗試直到湊滿。
    """
    chunks = []
    for r in results:
        if len(chunks) >= max_pages:
            break
        u = r["url"]
        try:
            proc = subprocess.run(
                ["curl", "-sL", "-m", "35", "-A", "Mozilla/5.0",
                 "https://r.jina.ai/" + u],
                capture_output=True, timeout=40)
            txt = proc.stdout.decode("utf-8", "ignore")
            txt = re.sub(r"^Title:.*?(?=\n\n|\Z)", "", txt, flags=re.S)
            txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
            # 內容品質過濾：太短 / 錯誤頁 / 驗證頁 → 跳過
            if len(txt) < 200:
                continue
            if re.search(r"AssertionFailureError|access denied|請開啟 JavaScript|驗證|robot|challenge",
                         txt, re.I):
                continue
            if len(txt) > per_page:
                txt = txt[:per_page]
            chunks.append(f"【來源：{r['title']}】\n{txt}")
        except Exception:
            continue
    return "\n\n".join(chunks)


def _transcribe(audio_f32: np.ndarray) -> str:
    if audio_f32.size < 1600:  # <0.1s
        return ""
    segments, _ = _get_whisper().transcribe(
        audio_f32, language="zh", beam_size=5,
        initial_prompt=STT_HINTS.get(MODE, STT_HINTS["default"]),
    )
    return "".join(s.text for s in segments).strip()


def _clean_for_tts(text: str) -> str:
    text = re.sub(r"```.*?```", "", text, flags=re.S)  # 程式碼塊不朗讀
    text = re.sub(r"\$\$.*?\$\$", "", text, flags=re.S)  # 顯示型公式不朗讀
    text = re.sub(r"\$[^$]*\$", " ", text)  # inline 公式不朗讀（留空格避免黏字）
    text = re.sub(r"`([^`]*)`", r"\1", text)  # inline code 唸極短識別字（persona 已要求少用）
    text = re.sub(r"[#*_~>|]", "", text)
    text = re.sub(r"\s{2,}", " ", text)  # 移除移除區塊留下的多餘空白
    text = re.sub(r"\n{2,}", "\n", text).strip()
    if len(text) > 400:
        text = text[:400] + "……後面的內容請看文字版。"
    return text


def _speak_edge(text: str) -> bytes:
    text = _clean_for_tts(text)
    if not text:
        return b""
    voice = _ensure_soul().get("voice") or EDGE_VOICE
    script = (
        "import asyncio, edge_tts, sys\n"
        "async def m():\n"
        "    c = edge_tts.Communicate(sys.argv[2], sys.argv[3])\n"
        "    await c.save(sys.argv[1])\n"
        "asyncio.run(m())\n"
    )
    fd, out_path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        for _ in range(3):
            try:
                subprocess.run([EDGE_PY, "-c", script, out_path, text, voice],
                               check=True, capture_output=True, timeout=90)
                with open(out_path, "rb") as f:
                    return f.read()
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                continue
        return b""
    finally:
        try:
            os.remove(out_path)
        except OSError:
            pass


def _speak_qwen(text: str) -> bytes:
    tts = _get_tts()
    text = _clean_for_tts(text)
    if REF_AUDIO and not getattr(tts, "_ref_loaded", False):
        import librosa
        wav, sr = librosa.load(REF_AUDIO, sr=SR, mono=True)
        tts._ref_items = tts.create_voice_clone_prompt(
            ref_audio=(wav, sr), ref_text=None, x_vector_only_mode=True)
        tts._ref_loaded = True
    if getattr(tts, "_ref_items", None):
        wavs, sr = tts.generate_voice_clone(
            text=text, language="Auto", voice_clone_prompt=tts._ref_items)
    else:
        wavs, sr = tts.generate_custom_voice(text=text, language="Auto")
    pcm = np.clip(wavs[0], -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _speak(text: str) -> bytes:
    if TTS_BACKEND == "qwen":
        return _speak_qwen(text)
    return _speak_edge(text)


@app.on_event("startup")
async def _warmup_models() -> None:
    """啟動時先把模型載好。

    否則服務重啟後「第一次」語音對話要等 10～20 秒（whisper 冷載入），
    使用者會以為服務壞了（症狀：狀態停在 hearing / 完全沒回應）。
    """

    def _run() -> None:
        try:
            _get_silero_model()
        except Exception as exc:                        # noqa: BLE001
            print(f"[warmup] silero VAD 預載失敗: {exc}", flush=True)
        try:
            whisper = _get_whisper()
            list(whisper.transcribe(np.zeros(SR, dtype=np.float32), language="zh")[0])
            print("[warmup] whisper 預載完成", flush=True)
        except Exception as exc:                        # noqa: BLE001
            print(f"[warmup] whisper 預載失敗（首次語音會較慢）: {exc}", flush=True)
        try:
            _speak("預載完成")
            print("[warmup] TTS 預載完成", flush=True)
        except Exception as exc:                        # noqa: BLE001
            print(f"[warmup] TTS 預載失敗: {exc}", flush=True)

    asyncio.create_task(asyncio.to_thread(_run))


def _llm_feed_sentences(system: str, user_text: str, loop, q, max_tokens: int = 600,
                        history=None):
    """在 executor thread 中阻塞讀 LLM stream。

    分流成兩種事件送入 q：
      {"text": "口語句子"}   → 聊天氣泡 + 朗讀
      {"block": {"kind": "code"|"math", "lang": ..., "content": ...}} → 輸出面板
    """
    try:
        client = _get_llm()
        model = _ensure_api_cfg().get("model") or ""
        kwargs = {"model": model} if model else {}
        stream = client.chat.completions.create(
            **kwargs,
            messages=[{"role": "system", "content": system}]
            + list(history or [])
            + [{"role": "user", "content": user_text}],
            temperature=0.7,
            max_tokens=max_tokens,
            stream=True,
        )
        buf = ""
        in_code = False
        in_math = False
        code_lang = ""
        block_buf = []

        def emit_text(s: str):
            s = s.strip()
            if s:
                loop.call_soon_threadsafe(q.put_nowait, {"text": s})

        def emit_block(kind: str):
            # 串流 chunks 是連續 token，必須「直接相接」（不能用換行 join，
            # 否則每個 token 變成一行）；真正的換行只來自 delta 內部的 \n
            nonlocal code_lang
            content = "".join(block_buf).strip("\n")
            if kind == "code" and not code_lang:
                # 語言標記有時單獨成 chunk：若首行是純 token 就視為語言
                lines = content.split("\n")
                if len(lines) >= 2 and re.fullmatch(r"[A-Za-z0-9+#-]{1,24}",
                                                     lines[0].strip()):
                    code_lang = lines[0].strip()
                    content = "\n".join(lines[1:]).strip("\n")
            if content:
                loop.call_soon_threadsafe(
                    q.put_nowait,
                    {"block": {"kind": kind,
                               "lang": code_lang if kind == "code" else "",
                               "content": content}})

        def check_fence_start():
            """buf 內若出現 ``` 開頭，切進 code 收集模式；回 True。"""
            nonlocal buf, in_code, code_lang, block_buf
            if "```" in buf:
                pre, rest = buf.split("```", 1)
                buf = pre
                emit_text(buf)
                buf = ""
                if rest.startswith("\n"):
                    code_lang = ""
                    block_buf = [rest[1:]]
                else:
                    parts = rest.split("\n", 1)
                    code_lang = parts[0].strip()
                    block_buf = [parts[1]] if len(parts) > 1 else []
                in_code = True
                return True
            return False

        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content or ""
            if not delta:
                continue

            if in_code:
                # 語言標記可能在下一個 chunk 才到（例：先來 ```，再來 javascript\n）
                if not code_lang and not block_buf:
                    mm = re.match(r"^([A-Za-z0-9+#-]{1,24})\n", delta)
                    if mm:
                        code_lang = mm.group(1)
                        delta = delta[mm.end():]
                        if not delta:
                            continue
                if "```" in delta:
                    pre, post = delta.split("```", 1)
                    block_buf.append(pre)
                    emit_block("code")
                    in_code = False
                    block_buf = []
                    buf = post  # ``` 之後的內容回一般句子緩衝
                else:
                    block_buf.append(delta)
                continue

            if in_math:
                if "$$" in delta:
                    pre, post = delta.split("$$", 1)
                    block_buf.append(pre)
                    emit_block("math")
                    in_math = False
                    block_buf = []
                    buf = post
                else:
                    block_buf.append(delta)
                continue

            buf += delta
            if check_fence_start():
                continue
            if "$$" in buf:
                pre, rest = buf.split("$$", 1)
                buf = pre
                emit_text(buf)
                buf = ""
                block_buf = [rest]
                in_math = True
                continue
            # 一般句子分割
            while True:
                m = re.search(r"[。！？!?；\n]", buf)
                if not m:
                    break
                emit_text(buf[: m.end()])
                buf = buf[m.end():]
        # 收尾
        if in_code or in_math:
            emit_block("code" if in_code else "math")
        emit_text(buf)
    except Exception as e:
        loop.call_soon_threadsafe(q.put_nowait, f"__LLM_ERROR__:{e}")
    finally:
        loop.call_soon_threadsafe(q.put_nowait, None)


# --- WebSocket handler -------------------------------------------------
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    if not _authed(ws.headers.get("authorization")):
        await ws.close(code=1008)   # 未 accept 前 close → 回 HTTP 403
        return
    await ws.accept()

    sess = {
        "turn": 0,                # 每回合 +1；舊回合看到編號不符即放棄
        "busy": False,
        "vad_start_sample": None,
        "vad": new_vad_iterator(),  # per-session（VADIterator 有狀態，不能跨 session 共用）
        "recent": np.zeros(0, dtype=np.float32),
        "recent_base": 0,
        "vad_remainder": np.zeros(0, dtype=np.float32),
        "state": "listening",
        "pending": None,  # busy 期間收到的語音，worker 結束後接續處理
        "history": [],    # 對話記憶（本 session 的 user/assistant 訊息）
    }

    async def set_state(st: str):
        sess["state"] = st
        await ws.send_json({"type": "state", "state": st})

    def push_recent(x: np.ndarray):
        sess["recent"] = x if sess["recent"].size == 0 else np.concatenate([sess["recent"], x])
        over = sess["recent"].size - RECENT_MAX
        if over > 0:
            sess["recent"] = sess["recent"][over:]
            sess["recent_base"] += over

    def slice_speech(start_sample: int, end_sample: int) -> np.ndarray:
        a = max(0, start_sample - sess["recent_base"])
        b = min(sess["recent"].size, end_sample - sess["recent_base"])
        return sess["recent"][a:b].copy() if b > a else np.zeros(0, dtype=np.float32)

    def handle_vad(x: np.ndarray):
        """餵 512-sample 窗給 VAD；回 [('start',sample)|('end',sample)]。

        注意：silero-vad 6.x 的 VADIterator 在 return_seconds=False 時回傳的是
        「從串流開始的絕對樣本位置」（內部自己累計），不能再加上 chunk offset。
        """
        vad = sess["vad"]
        events = []
        buf = np.concatenate([sess["vad_remainder"], x])
        sess["vad_remainder"] = np.zeros(0, dtype=np.float32)
        n = (buf.size // 512) * 512
        windows = buf[:n].reshape(-1, 512)
        if buf.size > n:
            sess["vad_remainder"] = buf[n:]
        for w in windows:
            res = vad(w, return_seconds=False)
            if not res:
                continue
            for k, v in res.items():
                events.append((k, int(v)))
        return events

    async def finish_utterance(start_s: int, sample: int) -> None:
        """一句講完 → 切出語音、交給 worker（VAD 判定與強制收句共用）。"""
        speech = slice_speech(
            max(0, start_s - int(SR * 0.5)),  # 前面補 0.5s，避免開頭被切
            sample + int(SR * 0.2))           # 後面多留 0.2s
        if speech.size < SR * 0.25:
            await set_state("listening")
            return
        if sess["busy"]:
            # 上一回合還在跑：暫存這句，等 worker 結束接續處理（不丟失）
            sess["pending"] = speech
            await set_state("hearing")
            return
        sess["turn"] += 1
        myturn = sess["turn"]
        sess["busy"] = True
        asyncio.create_task(voice_worker(speech, myturn))

    async def run_turn(myturn: int, user_text: str, is_voice: bool):
        """LLM 串流 + 逐句 TTS；若 turn 已被插話 bump 就中止。"""
        if is_voice and not user_text:
            await ws.send_json({"type": "text", "text": "（沒聽清楚，可以再說一次嗎？）"})
            return
        if sess["turn"] != myturn:
            return
        hist_user = user_text[:600]   # 存進記憶的是原始提問（不含搜尋全文）
        reply_parts: list = []
        soul = _ensure_soul()
        system = soul["system"] + "\n\n【輸出格式約定】" \
            "會顯示在畫面的內容（程式碼、數學公式、表格）請放在專屬區塊：程式碼用 ```圍欄```、" \
            "數學用 $...$（行內）或 $$...$$（獨立行）。這些區塊會以 Markdown/LaTeX 漂亮顯示，但【不會被朗讀】。" \
            "所以你要「說出口」的說明請放在區塊外，用口語描述概念：" \
            "例如不要唸「const arr = [1,2,3,4,5]」，要說「我建立一個陣列，裡面放了五個數字」。\n" \
            "也不要說「我唸給你聽」或「這段程式碼是…」——程式碼與公式會自動顯示在輸出面板，你只需要講解概念。\n\n" \
            "【系統資訊】今天是 " + datetime.date.today().isoformat() + \
            "（台灣時間）。若上方附有「即時資料」請優先參考，並可說明來源。"
        await set_state("thinking")
        if is_voice:
            await ws.send_json({"type": "text", "text": f"你：{user_text}"})
        live_info = False
        if WEB_TRIGGER.search(user_text):
            await ws.send_json({"type": "text", "text": "🔎 我查一下最新資料…"})
            results = await asyncio.to_thread(_web_search_zh, user_text)
            if not results:  # 限流/暫時失敗 → 重試一次
                await asyncio.sleep(1)
                results = await asyncio.to_thread(_web_search_zh, user_text)
            if not results:
                await ws.send_json({"type": "text", "text": "🔎 搜尋暫時不可用（可能被限流），我改用一般知識回答。"})
            elif results:
                await ws.send_json({"type": "text", "text": f"📄 找到 {len(results)} 筆，讀取來源全文…"})
                full = await asyncio.to_thread(_fetch_full_text, results)
                if full:
                    live_info = True
                    user_text = (
                        "（以下是剛剛透過網頁搜尋＋全文閱讀取得的即時資料。"
                        "請據此「完整回答」使用者問題，可列出重點與來源，不要只給一句話；"
                        "資料可能過時或錯誤，不確定時請說明）\n"
                        + full[:6000] + f"\n\n問題：{user_text}"
                    )
                else:
                    snip = _search_to_text(results)
                    if snip:
                        user_text = (
                            "（以下是搜尋摘要，若與問題無關可忽略；請誠實回答，不清楚就說不清楚）\n"
                            + snip + f"\n\n問題：{user_text}"
                        )
        max_tokens = 1000 if live_info else 600
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        feed = asyncio.create_task(
            asyncio.to_thread(_llm_feed_sentences, system, user_text, loop, q, max_tokens,
                              sess["history"]))
        while True:
            item = await q.get()
            if item is None:
                break
            if isinstance(item, str) and item.startswith("__LLM_ERROR__"):
                await ws.send_json({"type": "error", "text": item.split(":", 1)[1]})
                break
            if sess["turn"] != myturn:
                break
            # 顯示區塊（程式碼/數學）→ 不朗讀，送輸出面板
            if isinstance(item, dict) and "block" in item:
                b = item["block"]
                await ws.send_json({"type": "block", "kind": b.get("kind", "code"),
                                    "lang": b.get("lang", ""), "content": b.get("content", "")})
                continue
            sentence = item.get("text", "") if isinstance(item, dict) else str(item)
            if not sentence:
                continue
            sent_any = True
            reply_parts.append(sentence)
            await ws.send_json({"type": "text", "text": sentence})
            audio = await asyncio.to_thread(_speak, sentence)
            if not audio:
                continue
            if sess["turn"] != myturn:
                break
            await set_state("speaking")
            await ws.send_json({"type": "audio", "data": base64.b64encode(audio).decode()})
        feed.cancel()
        if reply_parts:
            sess["history"].append({"role": "user", "content": hist_user})
            sess["history"].append({"role": "assistant",
                                    "content": " ".join(reply_parts)[:1500]})
            del sess["history"][:-HISTORY_MAX]
        if sess["turn"] == myturn:
            await ws.send_json({"type": "audio_end"})
            await set_state("listening")

    async def voice_worker(speech: np.ndarray, myturn: int):
        try:
            heard = await asyncio.to_thread(_transcribe, speech)
            if sess["turn"] != myturn:
                return
            await run_turn(myturn, heard, True)
        except Exception as e:
            try:
                await ws.send_json({"type": "error", "text": f"語音回合失敗: {e}"})
            except Exception:
                pass
        finally:
            sess["busy"] = False
            pending = sess.get("pending")
            if pending is not None:
                sess["pending"] = None
                sess["turn"] += 1
                myturn = sess["turn"]
                sess["busy"] = True
                asyncio.create_task(voice_worker(pending, myturn))

    async def text_worker(text: str, myturn: int):
        try:
            await run_turn(myturn, text, False)
        except Exception as e:
            try:
                await ws.send_json({"type": "error", "text": f"回合失敗: {e}"})
            except Exception:
                pass
        finally:
            sess["busy"] = False

    try:
        while True:
            msg = await ws.receive_json()
            mtype = msg.get("type")

            if mtype == "audio":
                chunk = pcm16_to_float(base64.b64decode(msg["data"]))
                if chunk.size == 0:
                    continue
                if os.environ.get("DEBUG_WS") == "1":
                    sess["dbg"] = sess.get("dbg", 0) + chunk.size
                    rms = float(np.sqrt(np.mean(chunk ** 2))) if chunk.size else 0.0
                    if sess["dbg"] % (SR * 2) < chunk.size:
                        print(f"[ws] 收到音訊 {sess['dbg'] / SR:.1f}s rms={rms:.4f}", flush=True)
                events = handle_vad(chunk)
                push_recent(chunk)
                for kind, sample in events:
                    if os.environ.get("DEBUG_WS") == "1":
                        print(f"[ws] VAD {kind} @ {sample / SR:.2f}s", flush=True)
                    if kind == "start":
                        # 重複 start（VAD 在同一句話開頭偶發）→ 不當插話，只更新位置
                        if sess["vad_start_sample"] is not None and \
                           sample - sess["vad_start_sample"] < int(SR * 0.6):
                            sess["vad_start_sample"] = sample
                            continue
                        if sess["busy"] or sess["state"] == "speaking":
                            sess["turn"] += 1          # 插話 → 取消現行回合
                            await ws.send_json({"type": "interrupt"})
                        sess["vad_start_sample"] = sample
                        await set_state("hearing")
                    elif kind == "end":
                        start_s = sess["vad_start_sample"]
                        sess["vad_start_sample"] = None
                        if start_s is None:
                            continue
                        await finish_utterance(start_s, sample)
                # 保險：一直判定不到句尾（噪音／回音）就強制收句，避免卡住不回應
                start_s = sess["vad_start_sample"]
                if os.environ.get("DEBUG_WS") == "1":
                    _now = sess["recent_base"] + sess["recent"].size
                    if _now % (SR * 4) < chunk.size:
                        print(f"[ws][dbg] events={[k for k, _ in events]} "
                              f"start_s={start_s} now={_now} "
                              f"diff_s={(_now - start_s) / SR if start_s is not None else None} "
                              f"limit={VAD_MAX_UTTERANCE_S}", flush=True)
                if start_s is not None:
                    now_sample = sess["recent_base"] + sess["recent"].size
                    if now_sample - start_s > VAD_MAX_UTTERANCE_S * SR:
                        sess["vad_start_sample"] = None
                        print(f"[ws] 連續說話超過 {VAD_MAX_UTTERANCE_S:.0f}s 未偵測到句尾"
                              f" → 強制收句", flush=True)
                        await finish_utterance(start_s, now_sample)

            elif mtype == "text":
                text = (msg.get("text") or "").strip()
                if not text:
                    continue
                if sess["busy"] or sess["state"] == "speaking":
                    sess["turn"] += 1
                    await ws.send_json({"type": "interrupt"})
                sess["turn"] += 1
                myturn = sess["turn"]
                sess["busy"] = True
                asyncio.create_task(text_worker(text, myturn))

            elif mtype == "interrupt":
                # 前端本地偵測到插話（正在播放時麥克風有聲）
                sess["turn"] += 1
                await ws.send_json({"type": "interrupt"})
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await ws.send_json({"type": "error", "text": str(e)})
        except Exception:
            pass


# --- Agent SOUL API（設定介面用）---------------------------------------
@app.get("/api/soul")
async def api_get_soul():
    from .tutor import PERSONAS
    return {
        "soul": _ensure_soul(),
        "presets": [
            {"id": k, "label": v["name"], "system": v["system"]}
            for k, v in PERSONAS.items()
        ],
        "voices": VOICE_OPTIONS,
    }


@app.put("/api/soul")
async def api_put_soul(body: dict):
    s = _ensure_soul()
    for k in ("name", "voice", "system"):
        v = body.get(k)
        if isinstance(v, str) and v.strip():
            s[k] = v.strip()
    save_soul(s)
    return {"ok": True, "soul": s}


# --- LLM API 設定 API ---------------------------------------------------
API_PRESETS = [
    {"id": "lmstudio", "label": "LM Studio（本機, 172.17.64.1:1234）",
     "base_url": "http://172.17.64.1:1234/v1", "model": ""},
    {"id": "llamaserver", "label": "llama-server（Windows, 8090）",
     "base_url": "http://172.17.64.1:8090/v1", "model": ""},
    {"id": "ollama", "label": "Ollama（本機 11434）",
     "base_url": "http://172.17.64.1:11434/v1", "model": ""},
]


@app.get("/api/config")
async def api_get_config():
    cfg = dict(_ensure_api_cfg())
    cfg["api_key"] = "••••••" if cfg.get("api_key") else ""
    cfg["history"] = cfg.get("history") or []
    return {"config": cfg, "presets": API_PRESETS}


@app.put("/api/config")
async def api_put_config(body: dict):
    global _llm
    cfg = _ensure_api_cfg()
    old_key = cfg.get("api_key")
    new_base = cfg.get("base_url")
    new_model = cfg.get("model")
    for k in ("base_url", "model"):
        v = body.get(k)
        if isinstance(v, str) and v.strip():
            cfg[k] = v.strip()
            if k == "base_url":
                new_base = v.strip()
            else:
                new_model = v.strip()
    if isinstance(body.get("api_key"), str):
        cfg["api_key"] = body["api_key"].strip() or old_key
    api_history_add(new_base or cfg["base_url"], new_model or "")
    save_api_cfg(cfg)
    _llm = None  # 下次對話重建 client，即改即生效
    return {"ok": True, "config": {**cfg, "api_key": "••••••" if cfg.get("api_key") else ""}}


@app.post("/api/config/test")
async def api_test_config(body: dict):
    """用給的參數試連 /v1/models，回傳可用的模型清單。"""
    from openai import OpenAI
    base_url = body.get("base_url") or _ensure_api_cfg()["base_url"]
    api_key = body.get("api_key") or _ensure_api_cfg().get("api_key") or "lm-studio"
    try:
        client = OpenAI(base_url=base_url, api_key=api_key, timeout=10.0, max_retries=0)
        models = client.models.list()
        ids = [m.id for m in models.data][:30]
        return {"ok": True, "models": ids, "count": len(ids)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# 靜態前端要最後註冊，否則會攔截 /ws（StaticFiles 只吃 http scope）
if os.path.isdir(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
