"""Weather-aware run planning. Coordinates always come from the runner and the router."""

import json
import os
from datetime import UTC, datetime
from math import cos, isfinite, radians, sin
from time import sleep
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..integrations.forecast import METEO, WMO
from .routes import Line, LookupProblem, segment_m


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    distance_km: float = Field(ge=0.5, le=21.1)


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["circuit", "return"]
    laps: Literal[1, 2]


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


def choose_strategy(req, weather):
    model = os.getenv("ROUTE_AGENT_MODEL", "").strip()
    if not model:
        compact = weather["precipitation_mm"] > 0 or weather["temperature_c"] >= 30
        return Strategy(
            layout="return" if compact else "circuit",
            laps=2 if compact and req.distance_km >= 2 else 1,
        ), "規則式教練"
    schema = Strategy.model_json_schema()
    tool = {
        "type": "function",
        "function": {
            "name": "plan_pedestrian_route",
            "description": "從使用者出發點沿步行路網規劃回到原點的跑步路線。",
            "parameters": schema,
        },
    }
    base = os.environ.get("ROUTE_AGENT_BASE_URL", "https://api.openai.com/v1").rstrip(
        "/"
    )
    key = os.getenv("ROUTE_AGENT_API_KEY")
    try:
        response = httpx.post(
            base + "/chat/completions",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            json={
                "model": model,
                "max_completion_tokens": 400,
                **({"reasoning_effort": "none"} if model.startswith("gpt-6") else {}),
                "tools": [tool],
                "tool_choice": {
                    "type": "function",
                    "function": {"name": "plan_pedestrian_route"},
                },
                "messages": [
                    {
                        "role": "system",
                        "content": "你是慢跑教練。依當下天氣及目標公里數選擇路型與圈數。降雨或炎熱時偏好短程往返，其他時候可選環線。工具自動使用已確認的位置。",
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {"distance_km": req.distance_km, "weather": weather},
                            ensure_ascii=False,
                        ),
                    },
                ],
            },
            timeout=20,
        )
        response.raise_for_status()
        calls = response.json()["choices"][0]["message"]["tool_calls"]
        function = calls[0]["function"]
        if len(calls) != 1 or function["name"] != "plan_pedestrian_route":
            raise ValueError
        return Strategy.model_validate_json(function["arguments"]), "模型教練"
    except (IndexError, KeyError, ValueError, TypeError, httpx.HTTPError):
        raise LookupProblem(
            "AGENT_UNAVAILABLE", "教練模型未回傳可用的步行路由工具呼叫。", 503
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


def plan_run(req: RunRequest):
    weather = current_weather(req)
    if weather["condition"].startswith(("雷雨", "強雷雨")):
        raise LookupProblem("STORM", "出發點目前有雷雨，請延後戶外慢跑再規劃。")
    strategy, agent = choose_strategy(req, weather)
    result = plan_pedestrian_route(req, strategy)
    return {
        **result,
        "route_id": "dynamic-" + uuid4().hex,
        "weather": weather,
        "agent": agent,
        "layout": strategy.layout,
        "target_km": req.distance_km,
        "source": "Valhalla / OpenStreetMap",
    }
