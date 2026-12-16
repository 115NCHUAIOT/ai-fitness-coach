"""Mount this router with the host application's session dependency."""

import os
from typing import Annotated, Generic, TypeVar
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from ..services.dynamic import (
    Position,
    RoutingRequest,
    current_weather,
    plan_pedestrian_route,
)
from ..services.routes import (
    AREAS,
    Area,
    LookupProblem,
    Page,
    Route,
    RouteQuery,
    Routes,
    find_running_routes,
    get_route,
)
from ..services.weather import Weather, WeatherQuery, get_weather

T = TypeVar("T")


class Result(BaseModel, Generic[T]):
    data: T
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class Problem(BaseModel):
    code: str
    message: str
    retryable: bool
    supported_areas: list[str] | None = None


class ErrorResult(BaseModel):
    error: Problem
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class OutdoorRoute(APIRoute):
    """Keep the project's error envelope scoped to this router, even when mounted."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                # Avoid echoing the original input (including location) in a 422.
                problem = LookupProblem("INVALID_QUERY", "請確認區域、定位資料、距離或時間格式。")
            except LookupProblem as exc:
                problem = exc
            error = Problem(
                code=problem.code, message=str(problem), retryable=problem.status == 503
            )
            if problem.code in ("UNSUPPORTED_AREA", "LOCATION_UNRELIABLE"):
                error.supported_areas = list(AREAS)
            return JSONResponse(
                ErrorResult(error=error).model_dump(exclude_none=True), status_code=problem.status
            )

        return handle


router = APIRouter(
    prefix="/api/v1",
    tags=["天氣與路線"],
    route_class=OutdoorRoute,
    responses={422: {"model": ErrorResult}},
)


class Areas(BaseModel):
    items: list[Area]
    next_cursor: int | None
    tile_url: str | None


def public_tile_url():
    # Never interpolate private API credentials into the browser configuration.
    url = os.getenv("MAP_TILE_URL", "").strip()
    if not url:
        return "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    if url.startswith("https://maps.geoapify.com/v1/tile/") and all(
        part in urlsplit(url).path for part in ("{z}", "{x}", "{y}")
    ):
        return url
    return None


@router.post("/weather/current", responses={503: {"model": ErrorResult}})
def weather_at_position(body: Position):
    return Result(data=current_weather(body))


@router.post("/routes/plan", responses={503: {"model": ErrorResult}})
def route_at_position(body: RoutingRequest):
    return Result(data=plan_pedestrian_route(body, body.strategy))


@router.get("/areas")
def list_areas(page: Annotated[Page, Query()]) -> Result[Areas]:
    end = page.cursor + page.limit
    return Result(
        data=Areas(
            items=list(AREAS.values())[page.cursor : end],
            tile_url=public_tile_url(),
            next_cursor=end if end < len(AREAS) else None,
        )
    )


@router.get("/routes")
def routes(query: Annotated[RouteQuery, Query()]) -> Result[Routes]:
    return Result(data=find_running_routes(query))


@router.get("/routes/{route_id}", responses={404: {"model": ErrorResult}})
def route_detail(route_id: str) -> Result[Route]:
    return Result(data=get_route(route_id))


@router.get("/weather", responses={503: {"model": ErrorResult}})
def weather(query: Annotated[WeatherQuery, Query()]) -> Result[Weather]:
    return Result(data=get_weather(query))
