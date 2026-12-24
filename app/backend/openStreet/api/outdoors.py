"""Mount this router with the host application's session dependency."""

import os
from datetime import datetime, timedelta
from typing import Annotated, Generic, Literal, TypeVar
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.openStreet.services.dynamic import (
    DestinationRequest,
    plan_destination_route,
    ForecastPosition,
    Position,
    RoutingRequest,
    current_weather,
    forecast_weather,
    plan_pedestrian_route,
)
from backend.openStreet.integrations.hourlyForecast import hourly_forecast
from backend.openStreet.services.runPrediction import DEFAULT_PACE_MIN_PER_KM, DEFAULT_WEIGHT_KG, predict
from backend.openStreet.services.routes import (
    AREAS,
    TAIPEI,
    Area,
    Line,
    LookupProblem,
    Page,
    Route,
    get_route,
)
from backend.openStreet.services.facilities import nearby_facilities
from backend.openStreet.services.weather import Weather, WeatherQuery, get_weather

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
                problem = LookupProblem(
                    "INVALID_QUERY", "請確認區域、定位資料、距離、目的地或時間格式。"
                )
            except LookupProblem as exc:
                problem = exc
            error = Problem(
                code=problem.code, message=str(problem), retryable=problem.status == 503
            )
            if problem.code in ("UNSUPPORTED_AREA", "LOCATION_UNRELIABLE"):
                error.supported_areas = list(AREAS)
            return JSONResponse(
                ErrorResult(error=error).model_dump(exclude_none=True),
                status_code=problem.status,
                headers={"WWW-Authenticate": "Bearer"} if problem.status == 401 else None,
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


class CoordinateWeather(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    source: str
    valid_at: AwareDatetime
    temperature_c: float
    precipitation_mm: float
    condition: str


class Terrain(BaseModel):
    min_m: float
    max_m: float
    ascent_m: float
    max_grade_pct: float | None
    sample_spacing_m: float
    source: str


class Facility(BaseModel):
    point: tuple[float, float]
    kind: Literal["wc", "shop"]
    name: str
    distance: int
    hours: str
    fee: str


class RouteFacilities(BaseModel):
    toilets: int
    shops: int | None
    corridor_m: int
    source: str
    places: list[Facility]


class CriterionScore(BaseModel):
    raw: float | None = None
    normalized: float
    weighted: float


class RouteScore(BaseModel):
    preference: Literal["balanced", "easy", "supply"]
    criteria: dict[str, CriterionScore]
    total: float
    note: str | None = None


class RouteCandidate(BaseModel):
    geojson: Line
    distance_m: int
    distance_km: float
    snap_m: int
    laps: Literal[1, 2]
    terrain: Terrain | None = None
    facilities: RouteFacilities | None = None
    score: RouteScore | None = None


class RoutePlan(RouteCandidate):
    alternatives: list[RouteCandidate] = Field(default_factory=list, max_length=4)
    recommendation: str | None = None


class NearbyFacilities(BaseModel):
    places: list[Facility]
    source: str
    radius_m: int


class RunPredictionRequest(Position):
    distance_km: float = Field(ge=0.1, le=30)
    ascent_m: float | None = Field(None, ge=0, le=5000)
    weight_kg: float | None = Field(None, ge=30, le=200)
    pace_min_per_km: float | None = Field(None, ge=3, le=12)
    departure_at: AwareDatetime | None = None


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


@router.post("/weather/forecast", responses={503: {"model": ErrorResult}})
def forecast_at_position(body: ForecastPosition) -> Result[CoordinateWeather]:
    return Result[CoordinateWeather](data=forecast_weather(body))


@router.post("/weather/current", responses={503: {"model": ErrorResult}})
def weather_at_position(body: Position) -> Result[CoordinateWeather]:
    return Result[CoordinateWeather](data=current_weather(body))


@router.post("/routes/plan", responses={503: {"model": ErrorResult}})
def route_at_position(body: RoutingRequest) -> Result[RoutePlan]:
    return Result[RoutePlan](data=plan_pedestrian_route(body, body.strategy))


@router.post("/routes/destination", responses={503: {"model": ErrorResult}})
def route_to_destination(body: DestinationRequest) -> Result[RoutePlan]:
    return Result[RoutePlan](data=plan_destination_route(body))


@router.post("/run-predictions")
def run_predictions(body: RunPredictionRequest) -> Result[dict]:
    """依路線與天氣估算熱量、時間、難度、補水量與最佳出發時段。體重只用於這次計算，不保存。"""
    now = datetime.now(TAIPEI)
    departure = body.departure_at or now
    if not -timedelta(minutes=10) <= departure - now <= timedelta(hours=48):
        raise LookupProblem("FORECAST_RANGE", "請選擇未來 48 小時內的出發時間。")
    source, slots = hourly_forecast(body.lat, body.lon)
    data = predict(body.distance_km, body.ascent_m, body.weight_kg or DEFAULT_WEIGHT_KG,
                   body.pace_min_per_km or DEFAULT_PACE_MIN_PER_KM, departure, now, slots)
    return Result[dict](data={
        **data, "weather_source": source,
        "assumed_weight": body.weight_kg is None, "assumed_pace": body.pace_min_per_km is None,
    })


@router.post("/facilities/nearby", responses={503: {"model": ErrorResult}})
def facilities_at_position(body: Position) -> Result[NearbyFacilities]:
    return Result[NearbyFacilities](data=nearby_facilities(body.lat, body.lon))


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


@router.get("/routes/{route_id}", responses={404: {"model": ErrorResult}})
def route_detail(route_id: str) -> Result[Route]:
    return Result(data=get_route(route_id))


@router.get("/weather", responses={503: {"model": ErrorResult}})
def weather(query: Annotated[WeatherQuery, Query()]) -> Result[Weather]:
    return Result(data=get_weather(query))
