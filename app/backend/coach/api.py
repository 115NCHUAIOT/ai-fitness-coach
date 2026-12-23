"""HTTP entry point for the coach, independently mountable from outdoor tools."""

import os

import httpx
from fastapi import APIRouter, HTTPException, Request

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
    if not request.scope.get('local_auth_validated'):
        raise HTTPException(401, 'Authentication required')
    base_url = os.getenv("OUTDOORS_API_BASE_URL", "").strip()
    token = os.getenv("OUTDOORS_API_TOKEN", "").strip()
    # Standalone demos exercise the same HTTP contract through ASGI.
    # A separately deployed outdoor service uses its configured network URL.
    internal_base_url = base_url or "http://outdoor.local"
    transport = (
        None
        if base_url
        else httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
    )
    headers = {}
    if base_url and token:
        headers["Authorization"] = f"Bearer {token}"
    headers["Origin"] = os.getenv("AUTH_PUBLIC_ORIGIN", "").strip().rstrip("/") or internal_base_url
    async with httpx.AsyncClient(
        base_url=internal_base_url,
        transport=transport,
        timeout=60,
        headers=headers,
    ) as api:
        return Result(data=await plan_run(body, api))
