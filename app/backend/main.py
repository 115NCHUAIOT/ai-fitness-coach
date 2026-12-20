"""Main application: assistant UI plus the existing local fitness APIs."""

from contextlib import asynccontextmanager
import importlib
import os
import sqlite3
from pathlib import Path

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
from .coach.dataAgent import router as data_agent_router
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


app = FastAPI(title="AI Fitness Coach · 天氣與慢跑路線", version="1.0", lifespan=lifespan)
class AuthGate:
    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket'):
            return await self.application(scope, receive, send)
        path = scope['path']
        if scope['type'] == 'websocket':
            connection = HTTPConnection(scope)
            scheme = 'https' if scope.get('scheme') == 'wss' else 'http'
            if not auth.origin_allowed(connection.headers.get('origin'), scheme, connection.headers.get('host', '')):
                return await send({'type': 'websocket.close', 'code': 1008})
        avatar_paths = {'/api/avatar/lipsync', '/api/livetalking/offer',
                        '/api/livetalking/audio', '/api/livetalking/interrupt'}
        if scope['type'] != 'http' or path not in avatar_paths:
            scope['local_auth_validated'] = True
            return await self.application(scope, receive, send)
        connection = HTTPConnection(scope)
        try:
            valid = auth.valid_session(connection)
        except (HTTPException, OSError, sqlite3.Error):
            valid = False
        if not valid:
            response = Response(status_code=401, headers={'Cache-Control': 'no-store'})
            return await response(scope, receive, send)
        scope['local_auth_validated'] = True
        return await self.application(scope, receive, send)


app.add_middleware(AuthGate)
app.include_router(auth.router)


def _session_email(request: Request) -> str:
    # The email controls avatar use only; fitness data is a local profile.
    return 'local-profile'


def _main_food_user(email: str = Depends(_session_email)) -> UserInfo:
    return UserInfo(user_id=email, username='local-profile', display_name='本機使用者')


def _main_nutrition_owner(email: str = Depends(_session_email)) -> str:
    return email


app.dependency_overrides[food_user_dependency] = _main_food_user
app.dependency_overrides[nutrition_owner_dependency] = _main_nutrition_owner


@app.get('/api/v1/me')
def main_user(email: str = Depends(_session_email)) -> Result[UserInfo]:
    return Result(data=UserInfo(user_id=email, username='local-profile', display_name='本機使用者'))


@app.get('/healthz')
def healthz():
    return {'ok': True}


app.include_router(router)
app.include_router(coach_router)
app.include_router(run_assist_router)
app.include_router(data_agent_router)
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
