"""Read-only route catalogue shared by FastAPI and the coach."""

import json
from datetime import date, datetime, timedelta, timezone
from itertools import pairwise
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

TAIPEI = timezone(timedelta(hours=8))
SEEDS = Path(__file__).resolve().parents[3] / "seeds"


class LookupProblem(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


class Area(BaseModel):
    area_id: str
    name: str
    district: str
    lat: float
    lon: float
    bounds: tuple[float, float, float, float]

    def contains(self, lat: float, lon: float) -> bool:
        west, south, east, north = self.bounds
        return west <= lon < east and south <= lat < north


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    area_id: str | None = Field(None, min_length=1, max_length=48)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    accuracy_m: float | None = Field(None, gt=0)
    captured_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def location_mode(self):
        fields = (self.lat, self.lon, self.accuracy_m, self.captured_at)
        has_area = self.area_id is not None
        if (has_area and any(x is not None for x in fields)) or (not has_area and None in fields):
            raise ValueError("請擇一提供區域或完整定位。")
        return self

    def resolve(self, now: datetime) -> Area:
        if self.area_id is not None:
            if self.area_id in AREAS:
                return AREAS[self.area_id]
        else:
            age = (now - self.captured_at).total_seconds()
            if not -30 <= age <= 300 or self.accuracy_m > 150:
                raise LookupProblem(
                    "LOCATION_UNRELIABLE", "定位已逾時或精度不足，請重新定位或手動選區。"
                )
            for area in AREAS.values():
                if area.contains(self.lat, self.lon):
                    return area
        raise LookupProblem("UNSUPPORTED_AREA", "超出展示範圍，請手動選擇支援的區域。")


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cursor: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class RouteQuery(Location, Page):
    distance_km: float | None = Field(None, gt=0, le=100)


class Line(BaseModel):
    type: Literal["LineString"]
    coordinates: list[tuple[float, float]] = Field(min_length=3)


class Route(BaseModel):
    route_id: str
    area_id: str
    name: str
    kind: Literal["loop", "out_and_back"]
    start: str
    directions: str
    restrictions: str
    source: str
    source_url: str
    osm_ways: list[int]
    verified_at: date
    verification: str
    distance_m: int = Field(gt=0)
    geojson: Line


class Candidate(Route):
    laps: int
    distance_km: float  # full planned distance, including all repetitions


class Routes(BaseModel):
    area: Area
    items: list[Candidate]
    next_cursor: int | None
    retrieved_at: AwareDatetime


def segment_m(a, b):
    lon1, lat1, lon2, lat2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * asin(sqrt(h))


def load_routes():
    routes = {}
    for feature in json.loads((SEEDS / "routes.geojson").read_text(encoding="utf-8"))["features"]:
        line = Line.model_validate(feature["geometry"])
        points = line.coordinates
        distance = round(sum(segment_m(a, b) for a, b in pairwise(points)))
        route = Route(**feature["properties"], distance_m=distance, geojson=line)
        area = AREAS[route.area_id]
        if (
            route.route_id in routes
            or points[0] != points[-1]
            or not all(area.contains(lat, lon) for lon, lat in points)
        ):
            raise ValueError(f"Invalid route seed: {route.route_id}")
        routes[route.route_id] = route
    return routes


AREAS = {
    a["area_id"]: Area(**a) for a in json.loads((SEEDS / "areas.json").read_text(encoding="utf-8"))
}
ROUTES = load_routes()


def get_route(route_id: str) -> Route:
    if route_id not in ROUTES:
        raise LookupProblem("ROUTE_NOT_FOUND", "找不到已核對的路線。", 404)
    return ROUTES[route_id]


def find_running_routes(query: RouteQuery) -> Routes:
    now = datetime.now(TAIPEI)
    area = query.resolve(now)
    candidates = []
    for route in ROUTES.values():
        if route.area_id != area.area_id:
            continue
        # Prefer whole repetitions so the route always ends at its marked start.
        laps = round((query.distance_km or 0) * 1000 / route.distance_m)
        laps = max(1, min(laps, 100_000 // route.distance_m))
        candidates.append(
            Candidate(**route.model_dump(), laps=laps, distance_km=route.distance_m * laps / 1000)
        )
    if query.distance_km:
        candidates.sort(key=lambda r: (abs(r.distance_km - query.distance_km), r.laps))
    end = query.cursor + query.limit
    return Routes(
        area=area,
        items=candidates[query.cursor : end],
        retrieved_at=now,
        next_cursor=end if end < len(candidates) else None,
    )
