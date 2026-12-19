"""Independent weather and route tools for an external Agent."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

from .api.outdoors import router

load_dotenv(Path(__file__).resolve().parents[2] / ".env")
app = FastAPI(title="PACE · 戶外工具 API", version="2.0")
app.include_router(router)
