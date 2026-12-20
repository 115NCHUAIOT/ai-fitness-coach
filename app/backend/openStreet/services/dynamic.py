"""Outdoor data tools exposed through the weather and pedestrian routing APIs."""

import os
from datetime import UTC, datetime
from math import cos, isfinite, radians, sin
from time import sleep
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.openStreet.integrations.forecast import METEO, WMO
from backend.openStreet.integrations.openMeteo import get_open_meteo
from backend.openStreet.integrations.weatherFallback import met_norway_weather
from backend.openStreet.services.routes import Line, LookupProblem, segment_m
from backend.openStreet.services.routeProfile import candidate_score, enrich_candidates


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class RunRequest(Position):
    distance_km: float = Field(ge=0.5, le=21.1)


class PreviewRequest(RunRequest):
    departure_at: AwareDatetime | None = None


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["circuit", "return"]
    laps: Literal[1, 2]


class RoutingRequest(RunRequest):
    strategy: Strategy


class ForecastPosition(Position):
    departure_at: AwareDatetime


def forecast_weather(req):
    at = req.departure_at
    if not -60 <= (at - datetime.now(UTC)).total_seconds() <= 48 * 3600:
        raise LookupProblem("FORECAST_RANGE", "請選擇未來 48 小時內的出發時間。")
    hour = int(at.timestamp()) // 3600 * 3600
    try:
        response = get_open_meteo(
            METEO,
            params={
                "latitude": round(req.lat, 2),
                "longitude": round(req.lon, 2),
                "hourly": "temperature_2m,precipitation,weather_code",
                "timeformat": "unixtime",
                "forecast_days": 4,
            },
            timeout=8,
        )
        data = response.json()["hourly"]
        i = data["time"].index(hour)
        t, p = float(data["temperature_2m"][i]), float(data["precipitation"][i])
        if not -80 <= t <= 65 or not 0 <= p <= 500:
            raise ValueError
        return {
            "source": "Open-Meteo",
            "valid_at": datetime.fromtimestamp(hour, UTC).isoformat(),
            "temperature_c": t,
            "precipitation_mm": p,
            "condition": WMO[data["weather_code"][i]],
        }
    except (
        httpx.HTTPError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
    ):
        try:
            return met_norway_weather(req.lat, req.lon, at)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError):
            raise LookupProblem(
                "WEATHER_UNAVAILABLE", "暫時無法取得指定時段預報。", 503
            ) from None


def current_weather(req):
    try:
        response = get_open_meteo(
            METEO,
            params={
                "latitude": round(req.lat, 2),
                "longitude": round(req.lon, 2),
                "current": "temperature_2m,precipitation,weather_code",
                "timeformat": "unixtime",
            },
            timeout=8,
        )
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
    except (httpx.HTTPError, KeyError, ValueError, OverflowError, TypeError, OSError, AttributeError):
        try:
            return met_norway_weather(req.lat, req.lon, datetime.now(UTC), current=True)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError):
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
    candidates = []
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
                        "costing_options": {"pedestrian": {"use_hills": 0.2}},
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
                if error <= 0.25 and not any(c["geojson"] == line for c in candidates):
                    candidates.append({
                        "geojson": line, "distance_m": round(meters),
                        "distance_km": round(meters * strategy.laps / 1000, 3),
                        "snap_m": round(snap), "laps": strategy.laps,
                    })
                if len(candidates) >= 2:
                    break
                if error <= 0.10:
                    bearing += 115
                else:
                    radius *= max(0.45, min(2, target / meters))
            except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
                if candidates:
                    break
                raise LookupProblem(
                    "ROUTER_UNAVAILABLE", "步行路由服務暫時無法使用。", 503
                ) from None
    if not candidates:
        raise LookupProblem(
            "NO_MATCHING_ROUTE",
            "附近找不到距離相近且能返回起點的步行路線。請移動出發點或調整距離。",
        )
    candidates = enrich_candidates(candidates)
    candidates.sort(key=lambda c: candidate_score(c, req.distance_km))
    return {**candidates[0], "alternatives": candidates[1:]}
