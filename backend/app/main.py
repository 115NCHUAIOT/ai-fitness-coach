"""Standalone, read-only map demo. No account or private data is stored."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api.outdoors import router

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
app = FastAPI(title="AI Fitness Coach · 天氣與慢跑路線", version="1.0")
app.include_router(router)
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
