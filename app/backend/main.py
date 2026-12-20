"""Main application: assistant UI plus the existing local fitness APIs."""

import importlib
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from . import auth
from .privateConfig import apply_config
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.openStreet.api.outdoors import router
from .coach.api import router as coach_router
from backend.openStreet.services.windowsLocation import router as location_router

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT.parent / "config" / ".env")
apply_config(ROOT.parent / "config" / "config.yaml")
assistant_app = importlib.import_module(
    "backend.icon.webServer.app"
).app

app = FastAPI(title="AI Fitness Coach · 天氣與慢跑路線", version="1.0")
class AuthGate:
    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket'):
            return await self.application(scope, receive, send)
        path = scope['path']
        if scope['type'] == 'http' and (path in ('/login', '/healthz') or path.startswith('/auth/')):
            return await self.application(scope, receive, send)
        connection = HTTPConnection(scope)
        try:
            valid = auth.valid_session(connection)
            if scope['type'] == 'websocket':
                origin = connection.headers.get('origin')
                scheme = 'https' if scope.get('scheme') == 'wss' else 'http'
                valid = valid and auth.origin_allowed(
                    origin, scheme, connection.headers.get('host', '')
                )
        except (HTTPException, OSError, sqlite3.Error):
            valid = False
        if not valid:
            if scope['type'] == 'websocket':
                return await send({'type': 'websocket.close', 'code': 1008})
            response = (
                RedirectResponse('/login', status_code=303,
                                 headers={'Cache-Control': 'no-store'})
                if 'text/html' in connection.headers.get('accept', '')
                else Response(status_code=401, headers={'Cache-Control': 'no-store'})
            )
            return await response(scope, receive, send)
        scope['local_auth_validated'] = True
        return await self.application(scope, receive, send)


app.add_middleware(AuthGate)
app.include_router(auth.router)


@app.get('/healthz')
def healthz():
    return {'ok': True}


app.include_router(router)
app.include_router(coach_router)
app.include_router(location_router)


@app.get("/map.html", include_in_schema=False)
def map_page():
    return FileResponse(ROOT / "webUI" / "openStreet" / "index.html")


app.mount("/map-assets", StaticFiles(directory=ROOT / "webUI" / "openStreet"), name="map-assets")
app.mount("/", assistant_app, name="assistant")
