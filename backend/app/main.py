"""Standalone, read-only map demo. No account or private data is stored."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.outdoors import router
from .coach.api import router as coach_router
from .services.windows_location import router as location_router

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

app = FastAPI(title="AI Fitness Coach · 天氣與慢跑路線", version="1.0")
app.include_router(router)
app.include_router(coach_router)
app.include_router(location_router)


@app.get("/map.html", include_in_schema=False)
def map_page():
    return FileResponse(ROOT / "web" / "index.html")


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
