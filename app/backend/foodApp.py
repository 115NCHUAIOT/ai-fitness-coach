"""ASGI entry point for standalone food-calories module."""

from backend.foodCaleries.foodMain import app

__all__ = ["app"]

# The food API remains unchanged; the standalone launcher serves the shared UI.
from pathlib import Path
from fastapi.staticfiles import StaticFiles

app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "webUI" / "foodCaleries", html=True), name="foodWebUI")
