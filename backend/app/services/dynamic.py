"""Outdoor data tools exposed through the weather and pedestrian routing APIs."""

import os
from datetime import UTC, datetime
from math import cos, isfinite, radians, sin
from time import sleep
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..integrations.forecast import METEO, WMO
from .routes import Line, LookupProblem, segment_m


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class RunRequest(Position):
    distance_km: float = Field(ge=0.5, le=21.1)


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["circuit", "return"]
    laps: Literal[1, 2]


class RoutingRequest(RunRequest):
    strategy: Strategy


def current_weather(req):
    try:
        response = httpx.get(
            METEO,
            params={
                "latitude": round(req.lat, 2),
                "longitude": round(req.lon, 2),
                "current": "temperature_2m,precipitation,weather_code",
                "timeformat": "unixtime",
            },
            timeout=8,
        )
        response.raise_for_status()
        data = response.json()["current"]
        stamp = datetime.fromtimestamp(data["time"], UTC)
        temp, rain = float(data["temperature_2m"]), float(data["precipitation"])
        if not (
            -300 <= (datetime.now(UTC) - stamp).total_seconds() <= 5400
            and -80 <= temp <= 65
            and 0 <= rain <= 500
        ):
            raise ValueError
        return {
            "source": "Open-Meteo",
            "valid_at": stamp.isoformat(),
            "temperature_c": temp,
            "precipitation_mm": rain,
            "condition": WMO[data["weather_code"]],
        }
    except (httpx.HTTPError, KeyError, ValueError, OverflowError, TypeError, OSError):
        raise LookupProblem(
            "WEATHER_UNAVAILABLE", "出發點的當下天氣暫時無法取得，請稍後重試。", 503
        ) from None


def waypoint(req, radius_m, bearing):
    angle = radians(bearing)
    return {
        "lat": req.lat + cos(angle) * radius_m / 111195,
        "lon": (
            (req.lon + sin(angle) * radius_m / (111195 * cos(radians(req.lat))) + 180)
            % 360
        )
        - 180,
    }


def plan_pedestrian_route(req: RunRequest, strategy: Strategy):
    target = req.distance_km * 1000 / strategy.laps
    radius = target / (4.7 if strategy.layout == "circuit" else 2.7)
    origin = {"lat": req.lat, "lon": req.lon}
    best = None
    bearing = 50
    url = (
        os.getenv("VALHALLA_BASE_URL", "https://valhalla1.openstreetmap.de").rstrip("/")
        + "/route"
    )
    with httpx.Client(
        timeout=8, headers={"X-Client-Id": "115NCHUAIOT-ai-fitness-coach"}
    ) as client:
        for attempt in range(3):
            if attempt:
                sleep(1)
            via = [waypoint(req, radius, bearing)]
            if strategy.layout == "circuit":
                via.append(waypoint(req, radius, bearing + 85))
            try:
                response = client.post(
                    url,
                    json={
                        "locations": [origin, *via, origin],
                        "costing": "pedestrian",
                        "format": "osrm",
                        "shape_format": "geojson",
                        "directions_type": "none",
                        "units": "kilometers",
                    },
                )
                if response.status_code in (400, 422):
                    bearing += 115
                    continue
                response.raise_for_status()
                data = response.json()
                if data.get("code") != "Ok":
                    bearing += 115
                    continue
                route = data["routes"][0]
                line = Line.model_validate(route["geometry"])
                meters = float(route["distance"])
                if (
                    not isfinite(meters)
                    or meters < 10
                    or not all(
                        -180 <= x <= 180 and -90 <= y <= 90 for x, y in line.coordinates
                    )
                ):
                    raise ValueError
                snap = segment_m((req.lon, req.lat), line.coordinates[0])
                if (
                    snap > 100
                    or segment_m(line.coordinates[0], line.coordinates[-1]) > 15
                ):
                    bearing += 115
                    continue
                error = abs(meters / target - 1)
                if best is None or error < best[0]:
                    best = error, meters, line, snap
                if error <= 0.10:
                    break
                radius *= max(0.45, min(2, target / meters))
            except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
                if best:
                    break
                raise LookupProblem(
                    "ROUTER_UNAVAILABLE", "步行路由服務暫時無法使用。", 503
                ) from None
    if best is None or best[0] > 0.25:
        raise LookupProblem(
            "NO_MATCHING_ROUTE",
            "附近找不到距離相近且能返回起點的步行路線。請移動出發點或調整距離。",
        )
    _, meters, line, snap = best
    return {
        "geojson": line,
        "distance_m": round(meters),
        "distance_km": round(meters * strategy.laps / 1000, 3),
        "snap_m": round(snap),
        "laps": strategy.laps,
    }
