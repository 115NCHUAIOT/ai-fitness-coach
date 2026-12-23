"""HTTPS map demonstration with a server-side proxy to the protected outdoor API."""

import os
import time
from hmac import compare_digest, digest
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs, quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.openStreet.api.outdoors import OutdoorRoute, Result
from backend.coach.planner import plan_run
from backend.openStreet.services.dynamic import PreviewRequest
from backend.openStreet.services.routes import LookupProblem

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "webUI" / "openStreet"
SESSION_COOKIE = "pace_map_session"
SESSION_SECONDS = 12 * 60 * 60
PUBLIC_API = "https://pace-weather-route.onrender.com"
MAX_BODY = 16_384


def _signature(token: str, payload: str) -> str:
    return digest(token.encode("utf-8"), ("pace-map-session:" + payload).encode(), "sha256").hex()


def _new_session(token: str) -> str:
    payload = f"{int(time.time()) + SESSION_SECONDS}.{token_urlsafe(18)}"
    return f"{payload}.{_signature(token, payload)}"


def _valid_session(token: str, cookie: str) -> bool:
    if not token or len(cookie) > 200:
        return False
    try:
        expires, nonce, signature = cookie.split(".")
        return (
            bool(nonce)
            and int(expires) > time.time()
            and compare_digest(_signature(token, f"{expires}.{nonce}").encode(), signature.encode())
        )
    except ValueError:
        return False


async def _bounded_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise LookupProblem("INVALID_QUERY", "請求內容過大。", 413)
        body.extend(chunk)
    return bytes(body)


def create_frontend_app(base_url: str, token: str, *, secure_cookie: bool = True,
                        transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    application = FastAPI(title="PACE · 雲端地圖測試", docs_url=None, redoc_url=None, openapi_url=None)
    application.router.route_class = OutdoorRoute
    base_url = base_url.rstrip("/")

    def signed_in(request: Request) -> bool:
        return _valid_session(token, request.cookies.get(SESSION_COOKIE, ""))

    def require_session(request: Request):
        if not token:
            raise LookupProblem("OUTDOOR_API_UNAVAILABLE", "展示服務尚未設定。", 503)
        if not signed_in(request):
            raise LookupProblem("UNAUTHORIZED", "請登入地圖測試頁後重試。", 401)

    def login_page(message: str = "", status: int = 200):
        html = (WEB / "demo-login.html").read_text(encoding="utf-8")
        # All messages are server-owned fixed strings.
        return HTMLResponse(html.replace("<!-- LOGIN_MESSAGE -->", message), status_code=status,
                            headers={"Cache-Control": "no-store"})

    def client():
        return httpx.AsyncClient(base_url=base_url, transport=transport,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                                 timeout=httpx.Timeout(110, connect=15))

    @application.get("/healthz", include_in_schema=False)
    def health():
        return JSONResponse({"status": "ok" if token else "unconfigured"},
                            status_code=200 if token else 503)

    @application.get("/demo/login", include_in_schema=False)
    def signin(request: Request):
        return RedirectResponse("/", status_code=303) if signed_in(request) else login_page()

    @application.post("/demo/login", include_in_schema=False)
    async def login(request: Request):
        if not token:
            return login_page("展示服務尚未設定，請聯繫管理者。", 503)
        try:
            form = parse_qs((await _bounded_body(request)).decode("utf-8"))
        except UnicodeDecodeError:
            return login_page("請確認 Token 格式。", 400)
        supplied = (form.get("token") or [""])[0].strip()
        if not compare_digest(supplied.encode(), token.encode()):
            return login_page("Token 不正確，請確認後重試。", 401)
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        response.set_cookie(SESSION_COOKIE, _new_session(token), max_age=SESSION_SECONDS,
                            httponly=True, secure=secure_cookie, samesite="strict", path="/")
        return response

    @application.post("/demo/logout", include_in_schema=False)
    def logout():
        response = RedirectResponse("/demo/login", status_code=303,
                                    headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE, path="/", secure=secure_cookie,
                               httponly=True, samesite="strict")
        return response

    @application.get("/", include_in_schema=False)
    @application.get("/map.html", include_in_schema=False)
    @application.get("/index.html", include_in_schema=False)
    def map_page(request: Request):
        if not signed_in(request):
            return RedirectResponse("/demo/login", status_code=303, headers={"Cache-Control": "no-store"})
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace("<!-- CLOUD_DEMO_ACTIONS -->",
                            '<footer><form action="/demo/logout" method="post">'
                            '<button type="submit">登出測試頁</button></form></footer>')
        return HTMLResponse(html, headers={"Cache-Control": "no-store", "Permissions-Policy": "geolocation=(self)"})

    @application.get("/docs", include_in_schema=False)
    def cloud_docs():
        return RedirectResponse(base_url + "/docs", status_code=302)

    async def forward(request: Request, path: str):
        require_session(request)
        try:
            async with client() as api:
                upstream = await api.request(
                    request.method, path,
                    params=list(request.query_params.multi_items()) if request.method == "GET" else None,
                    content=await _bounded_body(request) if request.method == "POST" else None,
                    headers={"Content-Type": "application/json"} if request.method == "POST" else None,
                )
            if upstream.status_code == 401:
                raise LookupProblem("OUTDOOR_API_UNAVAILABLE", "雲端工具的服務憑證暫時無效。", 503)
            payload = upstream.json()
            if not isinstance(payload, dict):
                raise ValueError("Unexpected upstream data")
            return JSONResponse(payload, status_code=upstream.status_code, headers={"Cache-Control": "no-store"})
        except (httpx.HTTPError, ValueError):
            raise LookupProblem("OUTDOOR_API_UNAVAILABLE", "雲端戶外服務暫時無法使用，請稍後重試。", 503) from None

    @application.get("/api/v1/areas")
    @application.get("/api/v1/weather")
    @application.post("/api/v1/weather/current")
    @application.post("/api/v1/weather/forecast")
    @application.post("/api/v1/routes/plan")
    @application.post("/api/v1/facilities/nearby")
    async def proxy(request: Request):
        return await forward(request, request.url.path)

    @application.get("/api/v1/routes/{route_id}")
    async def route_detail(request: Request, route_id: str):
        if not route_id or len(route_id) > 64 or any(not (c.isalnum() or c in "-_") for c in route_id):
            raise LookupProblem("INVALID_QUERY", "路線代碼無效。")
        return await forward(request, "/api/v1/routes/" + quote(route_id, safe=""))

    @application.post("/api/v1/coach/run-plans/preview")
    @application.post("/api/v1/run-plans/preview")
    async def preview(request: Request, body: PreviewRequest):
        require_session(request)
        async with client() as api:
            return Result(data=await plan_run(body, api))

    @application.get("/icons.svg", include_in_schema=False)
    def icons():
        return FileResponse(WEB / "icons.svg")

    @application.get("/lucide-license.txt", include_in_schema=False)
    def license_file():
        return FileResponse(WEB / "lucide-license.txt")

    application.mount("/src", StaticFiles(directory=WEB / "src"), name="src")
    application.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")
    return application


load_dotenv(ROOT.parent / "config" / ".env")
app = create_frontend_app(
    os.getenv("OUTDOORS_API_BASE_URL", "").strip() or PUBLIC_API,
    os.getenv("OUTDOORS_API_TOKEN", "").strip(),
    secure_cookie=os.getenv("RENDER", "").lower() == "true",
)
