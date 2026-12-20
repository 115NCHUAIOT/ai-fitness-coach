"""
Tiny server for the speech-to-speech demo.

The demo used to ship as a `sdk: static` Space, but the web-search tool needs a
search key the browser must NOT see. A static Space has no runtime process, so it
can't hold a secret the front-end uses. This server fixes that: it serves the
unchanged front-end AND exposes a same-origin `/api/search` proxy that holds the
Serper key server-side (see docs/adr/0001).

Everything lives in one container; the speech-to-speech backend stays a separate,
load-balanced service the browser talks to over WebSocket as before. The load
balancer's address is a secret too (like the Serper key): the browser never sees
it. `/api/session` proxies the session handshake server-side so only the
per-session compute URL the LB hands back (which the browser must dial) is exposed.

On the deployed Space the server also meters conversation time by HF login tier
(anonymous / signed-in / PRO) — see `limiter.py` and `auth.py`. That whole feature
is off unless BOTH `LOAD_BALANCER_URL` and `SPACE_ID` are set, so it runs only on
the live Space, never locally (even with the LB exported for testing).

`SPEECH_TO_SPEECH_URL` overrides everything: when set, the LB logic above is
disabled entirely (no session proxy, no queue, no metering, no sign-in) and the
browser connects directly to that URL, shown read-only in Settings.

Endpoints:
  GET  /api/config           -> client config, including blockchainPublicSummaryUrl
  GET  /api/me               -> login + tier + remaining budget (LB mode only)
  POST /api/search           -> { results, answer }  Google via Serper.dev
  POST /api/calls            -> proxies the WebRTC SDP offer to <s2s>/v1/realtime/calls
  POST /api/session          -> proxies <LB>/session: a grant, or a queue ticket
  GET  /api/queue/{id}       -> proxies <LB>/queue/{id}: position, or a grant on claim
  DELETE /api/queue/{id}     -> leave the queue (explicit "Leave queue" button)
  POST /api/queue/end        -> leave the queue (sendBeacon on teardown)
  POST /api/session/heartbeat-> extend the reservation; { expired }
  POST /api/session/end      -> reconcile + refund (sendBeacon on teardown)
  /*                         -> static files (index.html, main.js, ...)

When every compute slot is busy the load balancer hands back a queue ticket
instead of a grant; the browser polls /api/queue/{id} until it reaches the front
and a slot frees. Waiting reserves nothing — the daily budget is only reserved at
the moment a slot is actually claimed (a grant), never while queued.
"""

import asyncio
import base64
import hashlib
import hmac
import importlib.util
import json
import logging
import os
import re
import secrets
import time
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from . import auth, limiter
import httpx
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from .expressionStream import ExpressionParser, stream_segments
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

logger = logging.getLogger("s2s.search")

SERPER_KEY = os.environ.get("SERPER_API_KEY", "").strip()
# Speech-to-speech load balancer URL. When set, the browser POSTs /api/session
# (which proxies <lb>/session here, server-side) and connects to the URL the LB
# returns (the original flow). The LB address itself is never sent to the browser.
# When empty, the user may instead set a direct s2s server URL in Settings and the
# browser connects to it straight (no load balancer).
LOAD_BALANCER_URL = os.environ.get("LOAD_BALANCER_URL", "").strip()
# Optional service credential for the Hugging Face Inference Endpoint ingress in
# front of the load balancer. Keep this separate from the visitor's OAuth token:
# ingress consumes the standard Authorization header, while the load-balancer
# app receives the dedicated Reachy header below for per-user attribution.
LB_HF_TOKEN = os.environ.get("LB_HF_TOKEN", "").strip()
# Direct s2s server URL pinned by the deploy. Takes priority over the load
# balancer: when set, ALL LB logic is disabled (no /api/session proxy, no queue,
# no limiter, no sign-in) and the browser connects to this URL directly. Unlike
# the LB address it is NOT a secret — /api/config sends it to the client, which
# shows it read-only in Settings.
SPEECH_TO_SPEECH_URL = os.environ.get("SPEECH_TO_SPEECH_URL", "").strip()
if SPEECH_TO_SPEECH_URL:
    LOAD_BALANCER_URL = ""
# 本機數位人服務（avatar service）。瀏覽器只打同源代理，所以服務位址留在伺服器端。
AVATAR_URL = os.environ.get("AVATAR_URL", "").strip()
LIVETALKING_URL = os.environ.get("LIVETALKING_URL", "").strip()
AVATAR_MAX_AUDIO_BYTES = int(os.environ.get("AVATAR_MAX_AUDIO_BYTES", str(4 * 1024 * 1024)))
# WebRTC 傳輸在我們的部署沒有接（/api/calls 未實作），預設關閉避免使用者選到壞掉的分支。
ENABLE_WEBRTC = os.environ.get("ENABLE_WEBRTC", "").strip().lower() in ("1", "true", "yes")
# HF injects SPACE_ID ("owner/space") into every Space runtime; it's absent
# locally and on a plain `docker run`. We meter conversation time ONLY on the
# deployed Space — i.e. when BOTH the LB is configured AND we're on a Space.
# Off-Space (local dev, even with the LB exported) the app still proxies the LB,
# but nothing is metered: no budget, no reservations, no sign-in gating.
SPACE_ID = os.environ.get("SPACE_ID", "").strip()
LIMITER_ENABLED = bool(LOAD_BALANCER_URL) and bool(SPACE_ID)


def _public_summary_url(raw: str) -> str:
    """Filter the optional summary URL before exposing it in public config."""
    url = raw.strip()
    # Check delimiters before parsing, including empty query and fragment markers.
    if re.search(r"[\s\x00-\x1f\x7f?#\\]", url):
        return ""
    try:
        parts = urlsplit(url)
        if not re.fullmatch(r"(?:[a-zA-Z0-9._-]+|\[[a-fA-F0-9:.]+\])(?::[0-9]+)?", parts.netloc):
            return ""
        if parts.port == 0:
            return ""
    except ValueError:
        return ""
    if parts.path not in ("", "/", "/api/v1/integration/public-summary"):
        return ""
    if parts.scheme == "https" or (
        parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        return url
    return ""


BLOCKCHAIN_PUBLIC_SUMMARY_URL = _public_summary_url(
    os.environ.get("BLOCKCHAIN_PUBLIC_SUMMARY_URL", "")
)


def _parse_ice_servers(raw: str) -> list:
    """ICE servers for the browser's RTCPeerConnection, from RTC_ICE_SERVERS.

    Accepts a JSON list of RTCIceServer dicts (same format as the s2s
    server's SPEECH_TO_SPEECH_ICE_SERVERS, e.g.
    ``[{"urls": "turn:t.example.com", "username": "u", "credential": "c"}]``),
    a single such dict, or a plain comma-separated list of STUN/TURN URLs.
    Empty when unset — host candidates only, which is fine for local use."""
    raw = raw.strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return [data]
    except ValueError:
        pass
    return [{"urls": u.strip()} for u in raw.split(",") if u.strip()]


RTC_ICE_SERVERS = _parse_ice_servers(os.environ.get("RTC_ICE_SERVERS", ""))
DEFAULT_STARTUP_GREETING = (
    "Start the conversation now with a brief, spontaneous greeting in character. "
    "Keep it to one sentence, invite the user in naturally, and vary the wording each time."
)
# Exposed to the browser through /api/config. Set an empty value to disable the
# automatic greeting without changing the client bundle.
STARTUP_GREETING = os.environ.get("STARTUP_GREETING", DEFAULT_STARTUP_GREETING).strip()


def _webrtc_calls_url(s2s_url: str) -> str:
    """Derive the WebRTC handshake URL from the pinned realtime URL.

    ``ws://host:port/v1/realtime`` -> ``http://host:port/v1/realtime/calls``
    (ws->http, wss->https; a bare host gets the default /v1/realtime path,
    mirroring the client's buildDirectWsUrl normalisation)."""
    s = s2s_url.strip()
    if not s.startswith(("ws://", "wss://", "http://", "https://")):
        s = "http://" + s
    parts = urlsplit(s)
    scheme = {"ws": "http", "wss": "https"}.get(parts.scheme, parts.scheme)
    path = parts.path if parts.path not in ("", "/") else "/v1/realtime"
    return urlunsplit((scheme, parts.netloc, path.rstrip("/") + "/calls", parts.query, ""))


SERPER_URL = "https://google.serper.dev/search"
# Cap results so the tool output stays small enough to feed back to the model.
MAX_RESULTS = 5
APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HERE = os.path.join(APP_ROOT, "webUI", "icon")
PUBLIC_DIR = os.path.join(HERE, "public")
LB_USER_AGENT = "speech-to-speech-demo"
LB_FAILURE_HEADER_NAMES = (
    "content-type",
    "server",
    "x-request-id",
    "ratelimit",
    "ratelimit-policy",
    "retry-after",
)

app = FastAPI(title="s2s-demo")

# --- CyborAssistant: Basic Auth + Realtime WS 代理 ---------------------
# AMY_PASS 設空字串即關閉驗證（本機除錯用）
AUTH_USER = os.environ.get("AMY_USER", "Shaun")
AUTH_PASS = os.environ.get("AMY_PASS", "")
REALTIME_UPSTREAM = os.environ.get(
    "REALTIME_UPSTREAM", "ws://127.0.0.1:8770/v1/realtime")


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


# --- 登入：網頁表單 + 簽章 cookie（Basic 認證保留給 API/腳本） -------------------
SESSION_COOKIE = "amy_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30          # 30 天
OPEN_PATHS = {"/login", "/logout", "/favicon.ico"}


def _session_secret() -> bytes:
    """簽章金鑰由帳密推導 → 改密碼即讓所有既有登入失效。"""
    return hashlib.sha256(f"amy-session-v1::{AUTH_USER}::{AUTH_PASS}".encode()).digest()


def _issue_session() -> str:
    payload = f"{AUTH_USER}:{int(time.time()) + SESSION_MAX_AGE}"
    signature = hmac.new(_session_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def _valid_session(request) -> bool:
    raw = (request.cookies or {}).get(SESSION_COOKIE, "")
    if "." not in raw:
        return False
    payload, _, signature = raw.rpartition(".")
    expected = hmac.new(_session_secret(), payload.encode(), hashlib.sha256).hexdigest()
    if not secrets.compare_digest(signature, expected):
        return False
    try:
        user, expires = payload.rsplit(":", 1)
    except ValueError:
        return False
    return user == AUTH_USER and int(expires) > time.time()


def _logged_in(request) -> bool:
    if request.scope.get("local_auth_validated"):
        return True
    return _authed(request.headers.get("authorization")) or _valid_session(request)


_LOGIN_PAGE = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>登入</title><style>
:root{color-scheme:light}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#f4f5f7;
color:#1a1c22;font-family:-apple-system,BlinkMacSystemFont,"Noto Sans TC","PingFang TC",sans-serif}
form{width:min(340px,86vw);padding:28px;border-radius:20px;background:#ffffff;
border:1px solid #e3e5ea;box-shadow:0 12px 34px rgba(18,20,28,.10)}
label{display:block;font-size:12px;color:#6b7280;margin:0 0 6px}
input{width:100%;box-sizing:border-box;padding:12px 14px;margin-bottom:14px;border-radius:12px;
border:1px solid #d5d8e0;background:#ffffff;color:#1a1c22;font-size:16px}
input:focus{outline:none;border-color:#6f8cff;box-shadow:0 0 0 3px rgba(111,140,255,.16)}
button{width:100%;padding:13px;border:0;border-radius:12px;font-size:16px;font-weight:600;
background:linear-gradient(135deg,#6f8cff,#9d7bff);color:#fff}
.err{margin:0 0 14px;padding:10px 12px;border-radius:10px;background:#fdecec;
color:#b4232a;font-size:13px;border:1px solid #f7d4d4}
.err:first-child{margin-top:2px}
</style></head><body><form method="post" action="/login">
{ERR}
<label for="u">帳號</label>
<input id="u" name="username" autocomplete="username" autocapitalize="none" required>
<label for="p">密碼</label>
<input id="p" name="password" type="password" autocomplete="current-password" required>
<button type="submit">登入</button></form></body></html>"""


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> Response:
    if _logged_in(request):
        return RedirectResponse("/", status_code=303)
    error = ('<p class="err">帳號或密碼錯誤，請再試一次（密碼有大小寫之分）</p>'
             if request.query_params.get("e") else "")
    return HTMLResponse(_LOGIN_PAGE.replace("{ERR}", error))


@app.post("/login")
async def login_submit(request: Request) -> Response:
    form = dict(parse_qsl((await request.body()).decode("utf-8", "ignore")))
    # 手機輸入法／密碼管理器常多帶前後空白、把帳號首字自動大寫 → 這裡先正規化
    user = (form.get("username") or "").strip()
    password = (form.get("password") or "").strip()
    if user.lower() == AUTH_USER.lower():
        user = AUTH_USER                       # 帳號不分大小寫（密碼仍嚴格比對）
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    if not _authed(f"Basic {token}"):
        # 只記帳號與密碼長度，不記密碼本身（方便之後排查「登不進去」）
        print(f"[login] 失敗 user={user!r} password_len={len(password)}", flush=True)
        return RedirectResponse("/login?e=1", status_code=303)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(SESSION_COOKIE, _issue_session(), max_age=SESSION_MAX_AGE,
                        httponly=True, secure=True, samesite="lax", path="/")
    return response


@app.get("/logout")
async def logout() -> Response:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.middleware("http")
async def _require_login(request: Request, call_next):
    if request.url.path in OPEN_PATHS:
        return await call_next(request)
    if not _logged_in(request):
        # 瀏覽器要 HTML → 導到登入頁；API／媒體資源 → 401（腳本仍可用 Basic）
        if "text/html" in (request.headers.get("accept") or ""):
            return RedirectResponse("/login", status_code=303)
        return Response(status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="CyborAssistant"'})
    return await call_next(request)


@app.websocket("/v1/realtime")
async def realtime_proxy(ws: WebSocket):
    """把瀏覽器的 Realtime WebSocket 轉到本機的 s2s 後端。

    走這條（而不是讓瀏覽器直連後端）的原因：後端埠不對外，且這裡才能一起驗證登入。
    """
    if not _logged_in(ws):
        await ws.close(code=1008)   # 未 accept 前 close → 回 HTTP 403
        return
    subpro = [p.strip() for p in
              (ws.headers.get("sec-websocket-protocol") or "").split(",") if p.strip()]
    await ws.accept(subprotocol=subpro[0] if subpro else None)

    import websockets

    try:
        async with websockets.connect(REALTIME_UPSTREAM, subprotocols=subpro or None,
                                      max_size=None, open_timeout=30) as upstream:
            async def client_to_upstream():
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        break
                    if msg.get("bytes") is not None:
                        await upstream.send(msg["bytes"])
                    elif msg.get("text") is not None:
                        await upstream.send(msg["text"])

            async def upstream_to_client():
                async for m in upstream:
                    if isinstance(m, bytes):
                        await ws.send_bytes(m)
                    else:
                        await ws.send_text(m)

            tasks = [asyncio.create_task(client_to_upstream()),
                     asyncio.create_task(upstream_to_client())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
    except Exception as e:                      # noqa: BLE001
        logger.warning("realtime proxy closed: %s: %s", type(e).__name__, e)
    finally:
        try:
            await ws.close()
        except Exception:
            pass


@app.get("/vendor/openai-realtime-agents.umd.js", include_in_schema=False)
def agents_sdk_bundle():
    """Serve the exact npm-pinned browser bundle without committing build output."""
    bundled = os.path.join(PUBLIC_DIR, "vendor", "openai-realtime-agents.umd.js")
    installed = os.path.join(
        HERE,
        "node_modules",
        "@openai",
        "agents-realtime",
        "dist",
        "bundle",
        "openai-realtime-agents.umd.js",
    )
    path = bundled if os.path.isfile(bundled) else installed
    if not os.path.isfile(path):
        raise HTTPException(status_code=503, detail="Run npm ci in app/webUI/icon/")
    return FileResponse(path, media_type="text/javascript")

# Wire HF OAuth before the app serves (no-op unless the OAuth env is present).
# Sign-in only matters when we're metering (prod Space), so gate it on that.
AUTH_ENABLED = LIMITER_ENABLED and auth.attach(app)


@app.on_event("startup")
async def _startup():
    """Stand up the usage DB and a periodic sweeper — metered (prod Space) only."""
    if not LIMITER_ENABLED:
        return
    limiter.init()
    asyncio.create_task(_sweeper())


async def _sweeper():
    while True:
        await asyncio.sleep(limiter.REAP_AFTER_SEC)
        try:
            await asyncio.to_thread(limiter.sweep)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("usage sweep failed: %r", exc)


class SearchRequest(BaseModel):
    query: str
    # Optional user-supplied key (fallback when the deploy has no server key).
    # Used for this request only; never stored.
    key: str | None = None


@app.get("/api/config")
async def config():
    """Client bootstrap: whether web search is available, whether the deploy runs
    behind a load balancer (so the browser uses the /api/session proxy + limiter),
    whether HF sign-in is available, and whether the user may instead set a direct
    s2s server URL. The LB address itself is intentionally NOT included."""
    return {
        "search": bool(SERPER_KEY),
        "lb": bool(LOAD_BALANCER_URL),
        "allowDirect": not LOAD_BALANCER_URL,
        # Deploy-pinned direct s2s URL (empty when unset). Not a secret: the
        # browser dials it itself, and Settings shows it locked.
        "s2sUrl": SPEECH_TO_SPEECH_URL,
        # WebRTC transport availability: the /api/calls proxy only forwards to
        # the env-pinned URL (never a client-supplied one), so the toggle is
        # offered exactly when that URL exists.
        "rtc": bool(SPEECH_TO_SPEECH_URL) and ENABLE_WEBRTC,
        "iceServers": RTC_ICE_SERVERS,
        "startupGreeting": STARTUP_GREETING,
        "auth": AUTH_ENABLED,
        "avatar": bool(AVATAR_URL),
        "liveTalking": bool(_livetalking_base()),
        "textFallbackReady": _text_fallback_ready(),
        "blockchainPublicSummaryUrl": BLOCKCHAIN_PUBLIC_SUMMARY_URL,
    }


def _resolve_text_llm_config():
    provider = os.environ.get("S2S_LLM_PROVIDER", "").strip().lower()
    if provider == "deepseek":
        # Keep these defaults aligned with backend/icon/s2s/provider_config.py.
        base = os.environ.get("DEEPSEEK_BASE_URL", "").strip() or "https://api.deepseek.com"
        model = os.environ.get("DEEPSEEK_MODEL", "").strip() or "deepseek-flash"
        key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    elif provider in ("", "local", "lmstudio"):
        base = os.environ.get("LLM_BASE_URL", "").strip()
        model = os.environ.get("LLM_MODEL", "").strip()
        key = os.environ.get("OPENAI_API_KEY", "").strip()
    else:
        return None
    return (base.rstrip("/"), model, key) if base and model and key else None


def _text_fallback_ready():
    return (os.environ.get("EDGE_TTS_ENABLED", "false").lower() == "true"
            and _resolve_text_llm_config() is not None and importlib.util.find_spec("edge_tts") is not None)


@app.post("/api/text-reply-stream")
@app.post("/api/text-reply")
async def text_reply(request: Request):
    if not _text_fallback_ready():
        raise HTTPException(503, "文字語音服務尚未就緒；請檢查伺服器 LLM 設定與 Edge TTS 依賴。")
    llm_config = _resolve_text_llm_config()
    if llm_config is None:
        raise HTTPException(503, "文字語音服務尚未就緒；請檢查伺服器 LLM 設定與 Edge TTS 依賴。")
    base, model, api_key = llm_config
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > 16384:
            raise HTTPException(413, "訊息過長，請縮短後重試。")
    try:
        data = json.loads(body)
        text = data.get("text") if isinstance(data, dict) else None
        character = data.get("character", "xiaoqing") if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        text = None
        character = None
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise HTTPException(400, "請輸入 1 至 2000 字的訊息。")
    try:
        with open(os.path.join(PUBLIC_DIR, "characters.json"), encoding="utf-8") as character_file:
            character_presets = json.load(character_file)
    except (OSError, ValueError):
        raise HTTPException(500, "角色設定無法使用，請稍後重試。") from None
    if not isinstance(character, str) or character not in character_presets:
        raise HTTPException(400, "請選擇有效角色。")
    instructions = character_presets[character].get("instructions")
    if not isinstance(instructions, str):
        raise HTTPException(500, "角色設定無法使用，請稍後重試。")
    system_prompt = f"請使用繁體中文回答，口語自然，遵守角色設定：{instructions}"
    edge_voice = (os.environ.get("EDGE_TTS_MALE_VOICE", "zh-TW-YunJheNeural")
                  if character in {"zian", "bohan", "chengyuan"}
                  else os.environ.get("EDGE_TTS_VOICE", "zh-TW-HsiaoChenNeural"))
    if request.url.path.endswith('-stream'):
        async def generate():
            try:
                parts = urlsplit(base)
                if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
                    raise ValueError('invalid base URL')
                import edge_tts

                async def synthesize(sentence):
                    audio = bytearray()
                    async with asyncio.timeout(60):
                        async for chunk in edge_tts.Communicate(sentence, edge_voice).stream():
                            if chunk['type'] == 'audio':
                                audio.extend(chunk['data'])
                                if len(audio) > 4 * 1024 * 1024:
                                    raise ValueError('audio too large')
                    if not audio:
                        raise ValueError('empty audio')
                    return base64.b64encode(audio).decode('ascii')

                async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
                    async with client.stream('POST', base + '/chat/completions',
                        headers={'Authorization': 'Bearer ' + api_key},
                        json={'model': model, 'messages': [
                            {'role': 'system', 'content': system_prompt + ' 回答開頭必須先輸出一個表情標籤，從 <expression:neutral>、<expression:happy>、<expression:sad>、<expression:surprised> 擇一，再輸出回答文字；之後只可在句子邊界視需要改變表情。標籤不是要朗讀的內容。'},
                            {'role': 'user', 'content': text.strip()}], 'max_tokens': 512,
                            'thinking': {'type': 'disabled'}, 'stream': True}) as response:
                        response.raise_for_status()
                        async def tokens():
                            async for line in response.aiter_lines():
                                if not line.startswith('data:'):
                                    continue
                                data = line[5:].strip()
                                if data == '[DONE]':
                                    break
                                payload = json.loads(data)
                                choices = payload.get('choices', [])
                                if choices:
                                    content = choices[0].get('delta', {}).get('content')
                                    if isinstance(content, str):
                                        yield content
                        async for event in stream_segments(tokens(), synthesize):
                            yield json.dumps(event, ensure_ascii=False) + '\n'
                yield '{"type":"done"}\n'
            except Exception:
                yield '{"type":"error"}\n'
        return StreamingResponse(generate(), media_type='application/x-ndjson', headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
    try:
        parts = urlsplit(base)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("invalid base URL")
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as client:
            response = await client.post(
                base + "/chat/completions",
                headers={"Authorization": "Bearer " + api_key},
                json={"model": model, "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": text.strip()}], "max_tokens": 512, "thinking": {"type": "disabled"}},
            )
            response.raise_for_status()
            reply = response.json()["choices"][0]["message"]["content"]
            if not isinstance(reply, str) or not reply.strip():
                raise ValueError("empty reply")
            parser = ExpressionParser()
            reply = ''.join(value for kind, value in parser.feed(reply.strip()[:2000]) if kind == 'text').strip()
            if not reply:
                raise ValueError('empty reply')
        import edge_tts
        audio = bytearray()
        async with asyncio.timeout(60):
            async for chunk in edge_tts.Communicate(reply, edge_voice).stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
                    if len(audio) > 4 * 1024 * 1024:
                        raise ValueError("audio too large")
        if not audio:
            raise ValueError("empty audio")
    except Exception:
        raise HTTPException(502, "文字或語音服務暫時無法使用；請檢查伺服器設定後重試。") from None
    return {"text": reply, "audio": base64.b64encode(audio).decode("ascii")}


def _livetalking_base() -> str:
    """Allow only an explicitly configured loopback HTTP service."""
    try:
        parts = urlsplit(LIVETALKING_URL)
        if (parts.scheme != "http" or parts.hostname not in ("localhost", "127.0.0.1", "::1")
                or parts.username or parts.password or parts.query or parts.fragment):
            return ""
        _ = parts.port
        return LIVETALKING_URL.rstrip("/")
    except ValueError:
        return ""


async def _livetalking_post(path: str, **kwargs):
    base = _livetalking_base()
    if not base:
        raise HTTPException(404, "LiveTalking is disabled")
    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as http:
            response = await http.post(base + path, **kwargs)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("code", 0) != 0:
            raise ValueError("LiveTalking request failed")
        return data
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "LiveTalking is unavailable") from exc


@app.post("/api/livetalking/offer")
async def livetalking_offer(payload: dict):
    if payload.get("type") != "offer" or not isinstance(payload.get("sdp"), str):
        raise HTTPException(400, "Invalid offer")
    return await _livetalking_post("/offer", json={"type": "offer", "sdp": payload["sdp"]})


@app.post("/api/livetalking/audio")
async def livetalking_audio(request: Request, sessionid: str):
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "WAV body is empty")
    if len(audio) > AVATAR_MAX_AUDIO_BYTES:
        raise HTTPException(413, "WAV body is too large")
    return await _livetalking_post("/humanaudio", data={"sessionid": sessionid},
                                   files={"file": ("chunk.wav", audio, "audio/wav")})


@app.post("/api/livetalking/interrupt")
async def livetalking_interrupt(payload: dict):
    sessionid = payload.get("sessionid")
    if not isinstance(sessionid, (str, int)) or isinstance(sessionid, bool):
        raise HTTPException(400, "Invalid session ID")
    return await _livetalking_post("/interrupt_talk", json={"sessionid": sessionid})


@app.get("/api/avatar/health")
async def avatar_health():
    if not AVATAR_URL:
        raise HTTPException(status_code=404, detail="Avatar service is disabled")
    try:
        async with httpx.AsyncClient(timeout=5.0) as http:
            response = await http.get(f"{AVATAR_URL.rstrip('/')}/health")
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Avatar service is unavailable") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Avatar service is not ready")
    return response.json()


@app.get("/api/avatar/idle/{character}")
async def avatar_idle(character: str, request: Request):
    """Proxy the continuously-looping idle video, including byte ranges."""
    if not AVATAR_URL:
        raise HTTPException(status_code=404, detail="Avatar service is disabled")
    upstream_headers = {}
    if byte_range := request.headers.get("range"):
        upstream_headers["Range"] = byte_range
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0)) as http:
            response = await http.get(
                f"{AVATAR_URL.rstrip('/')}/idle/{character}",
                headers=upstream_headers,
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Avatar idle stream is unavailable") from exc
    if response.status_code not in {200, 206}:
        detail = response.text[:500] or "Avatar idle stream failed"
        raise HTTPException(status_code=502, detail=detail)
    forwarded = {
        name.title(): value
        for name in ("content-range", "accept-ranges", "content-length", "cache-control")
        if (value := response.headers.get(name))
    }
    forwarded.setdefault("Cache-Control", "public, max-age=86400")
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "video/mp4"),
        headers=forwarded,
    )


@app.post("/api/avatar/lipsync")
async def avatar_lipsync(request: Request, character: str = "xiaoqing", start_frame: int = 0):
    """Render one short speech chunk without stopping the idle stream."""
    if not AVATAR_URL:
        raise HTTPException(status_code=404, detail="Avatar service is disabled")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > AVATAR_MAX_AUDIO_BYTES:
                raise HTTPException(status_code=413, detail="WAV body is too large")
        except ValueError:
            pass

    audio_buffer = bytearray()
    async for chunk in request.stream():
        if len(audio_buffer) + len(chunk) > AVATAR_MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="WAV body is too large")
        audio_buffer.extend(chunk)
    audio = bytes(audio_buffer)
    if not audio:
        raise HTTPException(status_code=400, detail="WAV body is empty")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=5.0)) as http:
            response = await http.post(
                f"{AVATAR_URL.rstrip('/')}/lipsync",
                params={"character": character, "start_frame": max(0, start_frame)},
                content=audio,
                headers={"Content-Type": "audio/wav"},
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Avatar lip-sync request failed") from exc
    if response.status_code != 200:
        detail = response.text[:500] or "Avatar lip-sync failed"
        raise HTTPException(status_code=502, detail=detail)
    forwarded = {
        name.title(): value
        for name in (
            "x-avatar-render-seconds",
            "x-avatar-start-frame",
            "x-avatar-next-frame",
            "x-avatar-frame-count",
        )
        if (value := response.headers.get(name))
    }
    return Response(content=response.content, media_type="video/mp4", headers=forwarded)


@app.post("/api/diag")
async def diag(payload: dict) -> Response:
    """前端回報音訊圖狀態。手機端沒法看 console，靠這個診斷「沒反應」的問題。"""
    print("DIAG " + json.dumps(payload, ensure_ascii=False)[:700], flush=True)
    return Response(status_code=204)


@app.get("/api/me")
async def me(request: Request):
    """Login state, tier, and remaining daily budget. Only meaningful in LB mode;
    sets the anonymous tracking cookie when first seen."""
    if not LIMITER_ENABLED:
        return {"enabled": False}
    tier, keys, set_cookie = auth.resolve_identity(request)
    view = auth.user_view(request, tier=tier)
    unlimited = limiter.budget_for(tier) is None
    rem = None if unlimited else await asyncio.to_thread(limiter.remaining, keys, tier)
    out = {
        "enabled": True,
        "auth": AUTH_ENABLED,
        **view,
        "remainingSec": rem,
        "limitSec": limiter.budget_for(tier),
        "loginUrl": auth.OAUTH_LOGIN_PATH if AUTH_ENABLED else None,
        "logoutUrl": auth.OAUTH_LOGOUT_PATH if AUTH_ENABLED else None,
    }
    resp = JSONResponse(out)
    if set_cookie:
        auth.set_anon_cookie(resp, set_cookie)
    return resp


@app.post("/api/search")
async def search(req: SearchRequest):
    """Proxy a Google search via Serper.dev. The key stays on the server unless
    the user brought their own (then theirs is used for this request only)."""
    query = (req.query or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="Empty query.")

    key = (req.key or "").strip() or SERPER_KEY
    if not key:
        # No server key and the user didn't supply one — search is unavailable.
        raise HTTPException(status_code=503, detail="Search is not configured.")

    headers = {"X-API-KEY": key, "Content-Type": "application/json"}
    payload = {"q": query, "num": MAX_RESULTS}
    try:
        async with httpx.AsyncClient(timeout=12.0) as http:
            resp = await http.post(SERPER_URL, headers=headers, json=payload)
    except httpx.RequestError as exc:
        logger.warning("Serper unreachable: %r", exc)
        raise HTTPException(status_code=502, detail="Search provider unreachable.")

    if resp.status_code != 200:
        # Serper's error body carries the real reason (e.g. "Not enough
        # credits") and contains no key, so it's safe to log and relay.
        body = resp.text[:300]
        logger.warning("Serper error %s: %s", resp.status_code, body)
        msg = None
        try:
            msg = resp.json().get("message")
        except Exception:
            pass
        detail = f"Search provider error ({resp.status_code})"
        if msg:
            detail += f": {msg}"
        raise HTTPException(status_code=502, detail=detail)

    data = resp.json()
    results = []
    for item in (data.get("organic") or [])[:MAX_RESULTS]:
        results.append(
            {
                "title": item.get("title", ""),
                "snippet": item.get("snippet", ""),
                "url": item.get("link", ""),
            }
        )

    # A direct answer when Google has one — saves the model a hop.
    box = data.get("answerBox") or {}
    answer = box.get("answer") or box.get("snippet") or None
    if not answer:
        kg = data.get("knowledgeGraph") or {}
        answer = kg.get("description") or None

    return JSONResponse({"query": query, "answer": answer, "results": results})


@app.post("/api/calls")
async def calls(request: Request):
    """Proxy the WebRTC SDP handshake to the pinned s2s server.

    The browser can't POST /v1/realtime/calls cross-origin (the s2s server has
    no CORS middleware, and an application/sdp POST is preflighted), so it
    posts the offer here and we forward it server-side. Only the signaling hop
    goes through this proxy — the negotiated audio/data-channel media flows
    directly between the browser and the s2s server.

    Deliberately forwards ONLY to SPEECH_TO_SPEECH_URL: honouring a
    client-supplied target would make this an open proxy (SSRF). No env pin,
    no WebRTC — the client keeps such setups on the WebSocket transport."""
    if not SPEECH_TO_SPEECH_URL:
        raise HTTPException(status_code=404, detail="Not found.")

    offer = await request.body()
    url = _webrtc_calls_url(SPEECH_TO_SPEECH_URL)
    try:
        # Generous timeout: the s2s server waits for its own ICE gathering
        # (up to ~5 s) before returning the answer.
        async with httpx.AsyncClient(timeout=15.0) as http:
            resp = await http.post(url, headers={"Content-Type": "application/sdp"}, content=offer)
    except httpx.RequestError as exc:
        logger.warning("s2s calls endpoint unreachable: %r", exc)
        raise HTTPException(status_code=502, detail="Speech service unreachable.")

    # Relay the answer (or the error body) as-is; keep the Location header the
    # s2s server sets on success (the call id, per the OpenAI GA contract).
    headers = {}
    if "location" in resp.headers:
        headers["Location"] = resp.headers["location"]
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/sdp"),
        headers=headers,
    )


@app.post("/api/session")
async def session(request: Request):
    """Proxy the session handshake to the load balancer, keeping its URL secret,
    and meter conversation time by tier.

    The browser POSTs here (same-origin); we resolve the caller's tier, refuse if
    today's budget is already spent (402), otherwise POST <LOAD_BALANCER_URL>/session
    and relay the JSON back. The LB body carries a per-session `connect_url`
    (compute host + short-lived token) the browser must dial directly — that one
    URL is unavoidably exposed, but the stable load-balancer address is not. On a
    successful grant we reserve the first time chunk against the day's budget."""
    if not LOAD_BALANCER_URL:
        # No LB configured — this deploy is direct-mode only; the browser should
        # never call this. 404 so it's indistinguishable from a missing route.
        raise HTTPException(status_code=404, detail="Not found.")

    login_reason = auth.oauth_login_required_reason(request)
    if login_reason:
        return _login_required_response(login_reason)

    tier, keys, set_cookie = auth.resolve_identity(request)
    # Metering runs only on the deployed Space; off-Space the LB still proxies but
    # nothing is tracked. Within metering, unlimited tiers (pro, org) aren't either.
    tracked = LIMITER_ENABLED and limiter.budget_for(tier) is not None

    # Refuse before troubling the LB if the day's budget is already gone. Done
    # here (at enqueue) so we never put a user who can't talk into the queue.
    if tracked:
        rem = await asyncio.to_thread(limiter.remaining, keys, tier)
        if rem is not None and rem <= 0:
            resp = JSONResponse(
                {"tier": tier, "reason": "limit", "remainingSec": 0}, status_code=402
            )
            if set_cookie:
                auth.set_anon_cookie(resp, set_cookie)
            return resp

    url = f"{LOAD_BALANCER_URL.rstrip('/')}/session"
    try:
        async with httpx.AsyncClient(timeout=15.0) as http:
            lb = await http.post(
                url,
                headers=_load_balancer_headers(request),
                content="{}",
            )
    except httpx.RequestError as exc:
        logger.warning("Load balancer unreachable: %r", exc)
        raise HTTPException(status_code=502, detail="Speech service unreachable.")

    # The queue is full: the LB replies 503 {state:"at_capacity"}. Relay it as-is
    # so the client shows a soft "try again shortly", not a hard error.
    if lb.status_code == 503:
        body = _safe_json(lb)
        if body.get("state") == "at_capacity":
            resp = JSONResponse({"state": "at_capacity"}, status_code=503)
            if set_cookie:
                auth.set_anon_cookie(resp, set_cookie)
            return resp

    if lb.status_code == 401:
        body = _safe_json(lb)
        reason = body.get("reason", "login_required")
        if reason == "token_invalid":
            session = getattr(request, "scope", {}).get("session")
            if isinstance(session, dict):
                session.pop("oauth_info", None)
        logger.info("Session authentication rejected: %s", reason)
        return _login_required_response(reason, set_cookie)

    if lb.status_code != 200:
        # The LB's error body may name the reason (e.g. capacity); it carries no
        # secret, so relay a trimmed copy.
        _log_load_balancer_failure("session handshake", lb)
        raise HTTPException(status_code=502, detail=f"Session handshake failed ({lb.status_code}).")

    data = lb.json()

    # Busy pool: the LB queued us. Relay the ticket untouched — crucially with NO
    # reservation, so waiting in line never costs the day's budget.
    if data.get("state") == "queued":
        data["tier"] = tier
        resp = JSONResponse(data)
        if set_cookie:
            auth.set_anon_cookie(resp, set_cookie)
        return resp

    # A slot was free: reserve the first chunk now and return the grant.
    return await _finalize_grant(data, keys, tier, tracked, set_cookie)


def _login_required_response(reason: str, set_cookie=None) -> JSONResponse:
    """Actionable 401 understood by the browser's login-required flow."""
    resp = JSONResponse(
        {
            "reason": reason,
            "loginUrl": auth.OAUTH_LOGIN_PATH if AUTH_ENABLED else None,
        },
        status_code=401,
    )
    if set_cookie:
        auth.set_anon_cookie(resp, set_cookie)
    return resp


def _load_balancer_headers(request: Request | None = None) -> dict[str, str]:
    """Headers for the server-to-server session allocation request.

    A dedicated service token authenticates the Space to the HF ingress. The
    signed-in visitor's OAuth token remains in the Reachy-specific header so the
    load-balancer app can validate and attribute that user after ingress consumes
    the standard Authorization header. When no service token is configured, a
    signed-in user's token authenticates both hops; anonymous use remains allowed.
    """
    headers = {
        "Content-Type": "application/json",
        "User-Agent": LB_USER_AGENT,
    }
    user_token = auth.current_access_token(request) if request is not None else None
    gateway_token = LB_HF_TOKEN or user_token
    if gateway_token:
        headers["Authorization"] = f"Bearer {gateway_token}"
    if user_token:
        headers["X-Reachy-Mini-Authorization"] = f"Bearer {user_token}"
    return headers


def _log_load_balancer_failure(operation: str, response: httpx.Response) -> None:
    """Log enough ingress metadata to diagnose failures without credentials."""
    response_headers = {
        name: value
        for name in LB_FAILURE_HEADER_NAMES
        if (value := response.headers.get(name))
    }
    body = " ".join(response.text[:500].split())
    logger.warning(
        "Load balancer %s failed status=%s headers=%s body=%s",
        operation,
        response.status_code,
        response_headers,
        body,
    )


@app.get("/api/queue/{queue_id}")
async def queue_status(queue_id: str, request: Request):
    """Poll a waiting ticket: relay the position, or — when the head of the line
    claims a freed slot — reserve the budget now and return the grant. Re-checks the
    daily budget at claim, since a multi-minute wait could have spent it elsewhere."""
    if not LOAD_BALANCER_URL:
        raise HTTPException(status_code=404, detail="Not found.")

    login_reason = auth.oauth_login_required_reason(request)
    if login_reason:
        return _login_required_response(login_reason)

    tier, keys, set_cookie = auth.resolve_identity(request)
    tracked = LIMITER_ENABLED and limiter.budget_for(tier) is not None

    url = f"{LOAD_BALANCER_URL.rstrip('/')}/queue/{queue_id}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as http:
            lb = await http.get(url, headers=_load_balancer_headers(request))
    except httpx.RequestError as exc:
        logger.warning("Load balancer unreachable: %r", exc)
        raise HTTPException(status_code=502, detail="Speech service unreachable.")

    if lb.status_code == 404:
        # Ticket unknown/expired (reaped after we stopped polling). Tell the client
        # to start over rather than spin.
        resp = JSONResponse({"state": "expired"}, status_code=404)
        if set_cookie:
            auth.set_anon_cookie(resp, set_cookie)
        return resp

    if lb.status_code != 200:
        _log_load_balancer_failure("queue poll", lb)
        raise HTTPException(status_code=502, detail=f"Queue poll failed ({lb.status_code}).")

    data = lb.json()

    if data.get("state") == "queued":
        data["tier"] = tier
        resp = JSONResponse(data)
        if set_cookie:
            auth.set_anon_cookie(resp, set_cookie)
        return resp

    # Claimed a slot. Re-check the budget: it may have been spent in another tab
    # during the wait. If so, refuse — the just-claimed slot is now a pending
    # session on the LB and its pending-timeout reaper reclaims it shortly.
    if tracked:
        rem = await asyncio.to_thread(limiter.remaining, keys, tier)
        if rem is not None and rem <= 0:
            resp = JSONResponse(
                {"tier": tier, "reason": "limit", "remainingSec": 0}, status_code=402
            )
            if set_cookie:
                auth.set_anon_cookie(resp, set_cookie)
            return resp

    return await _finalize_grant(data, keys, tier, tracked, set_cookie)


@app.delete("/api/queue/{queue_id}")
async def queue_leave(queue_id: str, request: Request):
    """Leave the queue from the explicit 'Leave queue' button (a real fetch)."""
    if not LOAD_BALANCER_URL:
        raise HTTPException(status_code=404, detail="Not found.")
    await _lb_leave(queue_id, request)
    return {"ok": True}


@app.post("/api/queue/end")
async def queue_end(request: Request):
    """Leave the queue on teardown/tab-close (navigator.sendBeacon, which can only
    POST). Body: { queueId }. Best-effort; the LB reaps the ticket on TTL anyway."""
    if not LOAD_BALANCER_URL:
        raise HTTPException(status_code=404, detail="Not found.")
    qid = await _queue_id(request)
    if qid:
        await _lb_leave(qid, request)
    return {"ok": True}


async def _finalize_grant(data, keys, tier, tracked, set_cookie):
    """Shared grant tail (fast path or queue claim): reserve the first chunk, attach
    the metering fields the client needs, and set the anon cookie."""
    remaining = None
    if tracked and data.get("session_id"):
        await asyncio.to_thread(limiter.begin, data["session_id"], keys, tier)
        remaining = await asyncio.to_thread(limiter.remaining, keys, tier)

    data.update({
        "tier": tier,
        "limited": tracked,
        "remainingSec": remaining,
        "heartbeatSec": limiter.HEARTBEAT_SEC,
    })
    resp = JSONResponse(data)
    if set_cookie:
        auth.set_anon_cookie(resp, set_cookie)
    return resp


async def _lb_leave(queue_id: str, request: Request | None = None) -> None:
    """Best-effort: tell the LB to drop a waiting ticket."""
    url = f"{LOAD_BALANCER_URL.rstrip('/')}/queue/{queue_id}"
    try:
        async with httpx.AsyncClient(timeout=5.0) as http:
            response = await http.delete(url, headers=_load_balancer_headers(request))
            if response.status_code not in {200, 404}:
                _log_load_balancer_failure("queue leave", response)
    except httpx.RequestError as exc:
        logger.warning("Queue leave failed: %r", exc)


def _safe_json(response) -> dict:
    try:
        body = response.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


async def _queue_id(request: Request) -> str:
    """Pull `queueId` from a JSON body, tolerating sendBeacon's blob posts."""
    try:
        data = await request.json()
    except Exception:
        return ""
    return (data or {}).get("queueId", "") if isinstance(data, dict) else ""


async def _session_id(request: Request) -> str:
    """Pull `sessionId` from a JSON body, tolerating sendBeacon's blob posts."""
    try:
        data = await request.json()
    except Exception:
        return ""
    return (data or {}).get("sessionId", "") if isinstance(data, dict) else ""


@app.post("/api/session/heartbeat")
async def session_heartbeat(request: Request):
    """Extend the live reservation one chunk at a time. `expired` once the day's
    budget is spent — the client then tears down."""
    if not LIMITER_ENABLED:
        raise HTTPException(status_code=404, detail="Not found.")
    sid = await _session_id(request)
    alive = bool(sid) and await asyncio.to_thread(limiter.heartbeat, sid)
    return {"expired": not alive}


@app.post("/api/session/end")
async def session_end(request: Request):
    """Clean teardown: reconcile to real elapsed time and refund the unused
    chunk. Sent via navigator.sendBeacon, so it must succeed without a response."""
    if not LIMITER_ENABLED:
        raise HTTPException(status_code=404, detail="Not found.")
    sid = await _session_id(request)
    if sid:
        await asyncio.to_thread(limiter.end, sid)
    return {"ok": True}


# Static front-end. Registered last so the /api routes win. `html=True` serves
# index.html at "/". The repo is public anyway, so serving the dir is fine.
@app.middleware("http")
async def _revalidate_frontend_files(request, call_next):
    """前端原始檔（html/js/mjs/css/json）一律要求重新驗證。

    StaticFiles 不送 Cache-Control，瀏覽器會用啟發式快取，導致改了前端卻
    還是載到舊檔（實際踩過：立繪/版號更新了但手機仍顯示舊畫面）。
    圖片與口型影片走帶版號的網址，不受影響。
    """
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".mjs", ".css", ".json")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


DATA_WINDOW_DIR = os.path.abspath(os.path.join(HERE, "..", "dataWindow"))
KATEX_DIST = os.path.join(HERE, "node_modules", "katex", "dist")


@app.get("/fitnessPanel.js", include_in_schema=False)
def fitness_panel_script():
    return FileResponse(os.path.join(DATA_WINDOW_DIR, "fitnessPanel.js"), media_type="text/javascript")


@app.get("/runAssist.mjs", include_in_schema=False)
def run_assist_script():
    return FileResponse(os.path.join(DATA_WINDOW_DIR, "runAssist.mjs"), media_type="text/javascript")


@app.get("/outdoorResult.js", include_in_schema=False)
def outdoor_result_script():
    return FileResponse(os.path.join(DATA_WINDOW_DIR, "outdoorResult.js"), media_type="text/javascript")


@app.get("/styles/fitnessPanel.css", include_in_schema=False)
def fitness_panel_styles():
    return FileResponse(os.path.join(DATA_WINDOW_DIR, "fitnessPanel.css"), media_type="text/css")


app.mount("/src", StaticFiles(directory=os.path.join(HERE, "src")), name="src")
if os.path.isdir(KATEX_DIST):
    app.mount("/vendor/katex", StaticFiles(directory=KATEX_DIST), name="katex")
app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="static")
