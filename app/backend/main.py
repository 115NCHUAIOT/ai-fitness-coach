"""Main application: assistant UI plus the existing local fitness APIs."""

from contextlib import asynccontextmanager
import hashlib
import importlib
import os
from pathlib import Path
import secrets
import threading
import time

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from . import auth
from .privateConfig import apply_config
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.openStreet.api.outdoors import router
from .coach.api import router as coach_router
from .coach.runAssistApi import router as run_assist_router
from .coach.foodEstimate import router as food_estimate_router
from backend.openStreet.services.windowsLocation import router as location_router
from backend.foodCaleries.api.food import router as food_router
from backend.foodCaleries.api.foodAuth import get_current_user as food_user_dependency
from backend.foodCaleries.repositories.foodDb import initialize_food_db
from backend.foodCaleries.schemas.food import Result, UserInfo
from backend.nutrtion.nutritionCore.api import current_owner as nutrition_owner_dependency
from backend.nutrtion.nutritionCore.api import router as nutrition_router
from backend.nutrtion.nutritionCore.db import initialize_local as initialize_nutrition_db

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT.parent / "config" / ".env")
load_dotenv(ROOT.parent / "config" / ".env.food")
apply_config(ROOT.parent / "config" / "config.yaml")
assistant_app = importlib.import_module(
    "backend.icon.webServer.app"
).app

@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_food_db()
    if os.getenv('NUTRITION_DB', 'sqlite') == 'sqlite' and not os.getenv('VERCEL'):
        initialize_nutrition_db()
    yield


app = FastAPI(title="AI Fitness Coach · 天氣與慢跑路線", version="1.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)
MAX_REALTIME_WS_CONNECTIONS = 1
_REALTIME_WS_CONNECTIONS = 0
_REALTIME_WS_LOCK = threading.Lock()
_RATE_LIMITS = {
    '/v1/realtime': (12, 60),
    '/api/search': (30, 60),
    '/api/text-reply': (30, 60),
    '/api/text-reply-stream': (30, 60),
    '/api/calls': (30, 60),
    '/api/session': (30, 60),
    '/api/avatar/lipsync': (60, 60),
    '/api/livetalking/offer': (60, 60),
    '/api/livetalking/audio': (60, 60),
    '/api/livetalking/interrupt': (60, 60),
}
_DEFAULT_API_RATE_LIMIT = (300, 60)
_RATE_LIMIT_BUCKETS: dict[tuple[str, bytes], tuple[float, int]] = {}
_RATE_LIMIT_SALT = secrets.token_bytes(32)
_RATE_LIMIT_LOCK = threading.Lock()


def _allow_rate_limited_request(path: str, client_ip: str, now: float | None = None) -> bool:
    config = _RATE_LIMITS.get(path)
    if config is None and path.startswith('/api/'):
        config = _DEFAULT_API_RATE_LIMIT
    if config is None:
        return True
    limit, window = config
    current = time.monotonic() if now is None else now
    ip_key = hashlib.blake2b(client_ip.encode(), key=_RATE_LIMIT_SALT, digest_size=16).digest()
    bucket_key = (path, ip_key)
    with _RATE_LIMIT_LOCK:
        start, count = _RATE_LIMIT_BUCKETS.get(bucket_key, (current, 0))
        if current - start >= window:
            _RATE_LIMIT_BUCKETS[bucket_key] = (current, 1)
            return True
        if count >= limit:
            return False
        _RATE_LIMIT_BUCKETS[bucket_key] = (start, count + 1)
        if len(_RATE_LIMIT_BUCKETS) > 8192:
            for key, (bucket_start, _) in list(_RATE_LIMIT_BUCKETS.items()):
                if current - bucket_start >= window:
                    _RATE_LIMIT_BUCKETS.pop(key, None)
        return True


class AuthGate:
    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket'):
            return await self.application(scope, receive, send)
        path = scope['path']
        if scope['type'] == 'http' and path in ('/openapi.json', '/docs', '/redoc', '/login', '/logout'):
            return await Response(status_code=404, headers={'Cache-Control': 'no-store'})(scope, receive, send)
        websocket = scope['type'] == 'websocket'
        connection = HTTPConnection(scope)
        avatar_path = (
            path == '/api/avatar/health'
            or path.startswith('/api/avatar/idle/')
            or path == '/api/avatar/lipsync'
            or path == '/api/livetalking'
            or path.startswith('/api/livetalking/')
        )
        if websocket or scope.get('method') not in ('GET', 'HEAD', 'OPTIONS'):
            scheme = 'https' if scope.get('scheme') in ('https', 'wss') else 'http'
            origin = connection.headers.get('origin')
            if origin and not auth.origin_allowed(origin, scheme, connection.headers.get('host', '')):
                if websocket:
                    return await send({'type': 'websocket.close', 'code': 1008})
                return await Response(status_code=403)(scope, receive, send)
        client_ip = connection.headers.get('cf-connecting-ip', '').strip()
        if not client_ip:
            client_ip = connection.client.host if connection.client else 'unknown'
        if not _allow_rate_limited_request(path, client_ip):
            if websocket:
                return await send({'type': 'websocket.close', 'code': 1013})
            return await Response(status_code=429, headers={
                'Cache-Control': 'no-store', 'Retry-After': '60',
            })(scope, receive, send)
        avatar_allowed = auth.avatar_grant_valid(connection)
        if avatar_path and not avatar_allowed:
            if websocket:
                return await send({'type': 'websocket.close', 'code': 1008})
            return await Response(status_code=403, headers={'Cache-Control': 'no-store'})(scope, receive, send)
        if not websocket and auth.demo_path_allowed(path):
            if auth.demo_grant_valid(connection):
                scope['demo_owner'] = 'demo-owner'
            elif not scope.get('auth_email'):
                return await Response(status_code=401, headers={'Cache-Control': 'no-store'})(scope, receive, send)
        scope['avatar_allowed'] = avatar_allowed
        scope['local_auth_validated'] = True
        realtime_reserved = False
        if websocket and path == '/v1/realtime':
            global _REALTIME_WS_CONNECTIONS
            with _REALTIME_WS_LOCK:
                if _REALTIME_WS_CONNECTIONS < MAX_REALTIME_WS_CONNECTIONS:
                    _REALTIME_WS_CONNECTIONS += 1
                    realtime_reserved = True
            if not realtime_reserved:
                return await send({'type': 'websocket.close', 'code': 1013})
        try:
            return await self.application(scope, receive, send)
        finally:
            if realtime_reserved:
                with _REALTIME_WS_LOCK:
                    _REALTIME_WS_CONNECTIONS -= 1


app.add_middleware(AuthGate)
app.include_router(auth.router)


def _food_nutrition_owner(request: Request) -> str:
    owner = request.scope.get('auth_email')
    if not owner and auth.demo_path_allowed(request.url.path):
        owner = request.scope.get('demo_owner')
    if not owner:
        raise HTTPException(401, 'Authentication required')
    return owner


def _main_food_user(owner: str = Depends(_food_nutrition_owner)) -> UserInfo:
    return UserInfo(user_id=owner, username='local-profile', display_name='共用 DEMO 資料' if owner == 'demo-owner' else '本機使用者')


def _main_nutrition_owner(owner: str = Depends(_food_nutrition_owner)) -> str:
    return owner


app.dependency_overrides[food_user_dependency] = _main_food_user
app.dependency_overrides[nutrition_owner_dependency] = _main_nutrition_owner


@app.get('/api/v1/me')
def main_user(owner: str = Depends(_food_nutrition_owner)) -> Result[UserInfo]:
    return Result(data=UserInfo(user_id=owner, username='local-profile', display_name='共用 DEMO 資料' if owner == 'demo-owner' else '本機使用者'))


@app.get('/healthz')
def healthz():
    return {'ok': True}


app.include_router(router)
app.include_router(coach_router)
app.include_router(run_assist_router)
app.include_router(food_estimate_router)
app.include_router(location_router)
app.include_router(food_router)
app.include_router(nutrition_router)


@app.get("/map.html", include_in_schema=False)
def map_page():
    return FileResponse(ROOT / "webUI" / "openStreet" / "index.html")


app.mount("/map-assets", StaticFiles(directory=ROOT / "webUI" / "openStreet"), name="map-assets")
app.mount("/food", StaticFiles(directory=ROOT / "webUI" / "foodCaleries"), name="food-web")
app.mount("/", assistant_app, name="assistant")
