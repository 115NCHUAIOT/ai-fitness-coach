"""Independent weather and route tools for an external Agent."""

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI

from backend.openStreet.api.auth import outdoor_token_dependency
from backend.openStreet.api.outdoors import ErrorResult, router


def create_outdoor_app(token: str = "", *, require_token: bool = False) -> FastAPI:
    if require_token and not token:
        raise RuntimeError("OUTDOORS_API_TOKEN must be configured on Render.")

    application = FastAPI(title="PACE · 戶外工具 API", version="2.1")
    if token:
        application.include_router(
            router,
            dependencies=[Depends(outdoor_token_dependency(token))],
            responses={401: {"model": ErrorResult, "description": "Bearer Token required"}},
        )
    else:
        application.include_router(router)

    @application.get("/healthz", include_in_schema=False)
    def health():
        return {"status": "ok"}

    return application


load_dotenv(Path(__file__).resolve().parents[3] / "config" / ".env")
app = create_outdoor_app(
    os.getenv("OUTDOORS_API_TOKEN", "").strip(),
    require_token=os.getenv("RENDER", "").lower() == "true",
)
