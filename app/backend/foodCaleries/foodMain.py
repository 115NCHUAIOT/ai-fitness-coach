"""Standalone FastAPI entrypoint for the food vision & calories module (port 8002)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend.foodCaleries.api.food import internal_router, router as food_router
from backend.foodCaleries.api.foodAuth import auth_router
from backend.foodCaleries.repositories.foodDb import connect, initialize_food_db

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT.parent / "config" / ".env")
load_dotenv(PROJECT_ROOT.parent / "config" / ".env.food", override=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_food_db()
    yield


app = FastAPI(
    title="AI Fitness Coach · 食物熱量辨識模組（允柔）",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health/live", tags=["系統健康檢查"])
def health_live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["系統健康檢查"])
def health_ready():
    with connect() as conn:
        conn.execute("SELECT 1").fetchone()
    provider = os.getenv("FOOD_VISION_PROVIDER", "mock").strip().lower()
    has_key = bool(os.getenv("FOOD_VISION_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY", "").strip())
    return {
        "status": "ready",
        "database": "ok",
        "vision_mode": "gemini" if (provider == "gemini" and has_key) else "mock",
        "storage_backend": os.getenv("STORAGE_BACKEND", "local").strip().lower(),
        "nutrition_sync_configured": bool(
            os.getenv("NUTRITION_API_BASE_URL", "").strip()
            and os.getenv("NUTRITION_API_TOKEN", "").strip()
        ),
    }


@app.get("/", include_in_schema=False)
def root_redirect():
    return RedirectResponse(url="/food.html")


app.include_router(auth_router)
app.include_router(food_router)
app.include_router(internal_router)

web_dir = PROJECT_ROOT / "webUI" / "foodCaleries"
if web_dir.is_dir():
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
