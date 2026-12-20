"""HTTP entry point for the coach, independently mountable from outdoor tools."""

import os

import httpx
from fastapi import APIRouter, Request

from backend.openStreet.api.outdoors import ErrorResult, OutdoorRoute, Result
from backend.openStreet.services.dynamic import PreviewRequest
from .planner import plan_run

router = APIRouter(
    prefix="/api/v1",
    tags=["教練 Agent"],
    route_class=OutdoorRoute,
    responses={422: {"model": ErrorResult}, 503: {"model": ErrorResult}},
)


@router.post("/run-plans/preview", deprecated=True)
@router.post("/coach/run-plans/preview")
async def preview_run(body: PreviewRequest, request: Request):
    base_url = os.getenv("OUTDOORS_API_BASE_URL", "").strip()
    token = os.getenv("OUTDOORS_API_TOKEN", "").strip()
    # Standalone demos exercise the same HTTP contract through ASGI.
    # A separately deployed outdoor service uses its configured network URL.
    transport = (
        None
        if base_url
        else httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
    )
    async with httpx.AsyncClient(
        base_url=base_url or "http://outdoor.local",
        transport=transport,
        cookies={"auth_session": request.cookies.get("auth_session", "")} if not base_url else None,
        timeout=60,
        headers={"Authorization": f"Bearer {token}"} if base_url and token else {},
    ) as api:
        return Result(data=await plan_run(body, api))
