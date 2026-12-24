"""Outdoor data tools exposed through the weather and pedestrian routing APIs."""

import os
from datetime import UTC, datetime
from math import cos, isfinite, radians, sin
from time import monotonic, perf_counter, sleep
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.openStreet.integrations.forecast import METEO, WMO
from backend.openStreet.integrations.openMeteo import get_open_meteo
from backend.openStreet.integrations.weatherFallback import met_norway_weather
from backend.openStreet.services.routes import Line, LookupProblem, segment_m
from backend.openStreet.services.routeProfile import enrich_candidates, explain, rank_candidates


# 候選路線上限、查詢次數與產生候選的總時間。外層 API 逾時 60 秒，需保留時間查海拔與設施。
MAX_CANDIDATES = 5
MAX_ROUTE_ATTEMPTS = 10
CANDIDATE_TIME_BUDGET_S = 12
# 已有 EARLY_STOP_CANDIDATES 條且超過 EARLY_STOP_AFTER_S 秒就不再找下一條。
EARLY_STOP_CANDIDATES = 3
EARLY_STOP_AFTER_S = 8
Preference = Literal["balanced", "easy", "supply"]


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class RunRequest(Position):
    distance_km: float = Field(ge=0.5, le=21.1)


class DestinationRequest(Position):
    destination: str = Field(min_length=1, max_length=160)

    @model_validator(mode="after")
    def nonblank_destination(self):
        self.destination = self.destination.strip()
        if not self.destination:
            raise ValueError("請提供目的地名稱。")
        return self


class PreviewRequest(Position):
    distance_km: float | None = Field(default=None, ge=0.5, le=21.1)
    destination: str | None = Field(default=None, min_length=1, max_length=160)
    departure_at: AwareDatetime | None = None
    preference: Preference | None = None

    @model_validator(mode="after")
    def at_least_one_target(self):
        if self.distance_km is None and self.destination is None:
            raise ValueError("請至少提供距離或目的地一項。")
        if self.destination is not None:
            self.destination = DestinationRequest(lat=self.lat, lon=self.lon, destination=self.destination).destination
        return self


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["circuit", "return"]
    laps: Literal[1, 2]


class RoutingRequest(RunRequest):
    strategy: Strategy
    preference: Preference | None = None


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
    begun = perf_counter()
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
        started = monotonic()
        deadline = started + CANDIDATE_TIME_BUDGET_S
        for attempt in range(MAX_ROUTE_ATTEMPTS):
            if attempt:
                sleep(1)
            now = monotonic()
            remaining = deadline - now
            if remaining <= 0 or (len(candidates) >= EARLY_STOP_CANDIDATES and now - started >= EARLY_STOP_AFTER_S):
                break
            via = [waypoint(req, radius, bearing)]
            if strategy.layout == "circuit":
                via.append(waypoint(req, radius, bearing + 85))
            try:
                response = client.post(
                    url,
                    timeout=min(8, remaining),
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
                duplicate = any(c["geojson"] == line for c in candidates)
                if error <= 0.25 and not duplicate:
                    candidates.append({
                        "geojson": line, "distance_m": round(meters),
                        "distance_km": round(meters * strategy.laps / 1000, 3),
                        "snap_m": round(snap), "laps": strategy.laps,
                    })
                if len(candidates) >= MAX_CANDIDATES:
                    break
                if error <= 0.10 or duplicate:
                    bearing += 115
                else:
                    radius *= max(0.45, min(2, target / meters))
            except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
                if candidates:
                    bearing += 115
                    continue
                raise LookupProblem(
                    "ROUTER_UNAVAILABLE", "步行路由服務暫時無法使用。", 503
                ) from None
    if not candidates:
        raise LookupProblem(
            "NO_MATCHING_ROUTE",
            "附近找不到距離相近且能返回起點的步行路線。請移動出發點或調整距離。",
        )
    preference = getattr(req, "preference", None) or "balanced"
    timing = {"candidates": round(perf_counter() - begun, 2)}
    enrich_candidates(candidates, timing)
    scoring = perf_counter()
    candidates = rank_candidates(candidates, req.distance_km, preference)
    recommendation = explain(candidates)
    timing["score"] = round(perf_counter() - scoring, 4)
    timing["total"] = round(perf_counter() - begun, 2)
    return {**candidates[0], "alternatives": candidates[1:], "recommendation": recommendation, "timing_s": timing}


def plan_destination_route(req: DestinationRequest):
    """Resolve one nearby destination, then enrich the actual one-way path."""
    from backend.openStreet.integrations.facilityProviders import geocode_destination

    destination = geocode_destination(req.destination, req.lat, req.lon)
    url = os.getenv("VALHALLA_BASE_URL", "https://valhalla1.openstreetmap.de").rstrip("/") + "/route"
    try:
        with httpx.Client(timeout=8) as client:
            response = client.post(url, json={
                "locations": [{"lat": req.lat, "lon": req.lon}, destination],
                "costing": "pedestrian",
                "costing_options": {"pedestrian": {"use_hills": 0.2}},
                "format": "osrm", "shape_format": "geojson",
                "directions_type": "none", "units": "kilometers",
            })
            response.raise_for_status()
            data = response.json()
        if data.get("code") != "Ok":
            raise ValueError
        route = data["routes"][0]
        line = Line.model_validate(route["geometry"])
        meters = float(route["distance"])
        if not isfinite(meters) or not 10 <= meters <= 21100:
            raise LookupProblem("DESTINATION_DISTANCE", "目的地步行路線須在 21.1 公里內，請選擇較近的目的地。")
        if not all(isfinite(x) and isfinite(y) and -180 <= x <= 180 and -85 <= y <= 85 for x, y in line.coordinates):
            raise ValueError
        snap = segment_m((req.lon, req.lat), line.coordinates[0])
        if snap > 100 or segment_m((destination["lon"], destination["lat"]), line.coordinates[-1]) > 100:
            raise ValueError
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise LookupProblem("ROUTER_UNAVAILABLE", "無法取得到目的地的步行路線，請確認目的地或稍後重試。", 503) from None
    candidate = {"geojson": line, "distance_m": round(meters), "distance_km": round(meters / 1000, 3), "snap_m": round(snap), "laps": 1}
    return {**enrich_candidates([candidate])[0], "alternatives": []}
