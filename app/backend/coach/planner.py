"""Coach orchestration. All outdoor data is obtained through the outdoor HTTP API."""

import asyncio
import json
import os
from uuid import uuid4

import httpx

from backend.openStreet.services.dynamic import PreviewRequest, RunRequest, Strategy
from backend.openStreet.services.routes import Line, LookupProblem
from .persona import COACH_PERSONA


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
                        "content": COACH_PERSONA + "依當下天氣及目標公里數選擇路型與圈數。降雨或炎熱時偏好短程往返，其他時候可選環線。工具自動使用已確認的位置。",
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


async def call_outdoor(api: httpx.AsyncClient, path: str, body: dict):
    try:
        response = await api.post(path, json=body)
        payload = response.json()
        if response.is_error:
            error = payload["error"]
            raise LookupProblem(error["code"], error["message"], response.status_code)
        return payload["data"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise LookupProblem(
            "OUTDOOR_API_UNAVAILABLE", "天氣或路由 API 暫時無法使用。", 503
        ) from None


async def plan_run(req: RunRequest | PreviewRequest, api: httpx.AsyncClient):
    departure = getattr(req, "departure_at", None)
    weather_body = {"lat": req.lat, "lon": req.lon}
    if departure:
        weather_body["departure_at"] = departure.isoformat()
    weather = await call_outdoor(
        api, "/api/v1/weather/" + ("forecast" if departure else "current"), weather_body
    )
    if weather["condition"].startswith(("雷雨", "強雷雨")):
        raise LookupProblem("STORM", "出發點目前有雷雨，請延後戶外慢跑再規劃。")
    destination = getattr(req, "destination", None)
    if destination:
        agent, layout = "目的地步行路線", "one-way"
        result = await call_outdoor(api, "/api/v1/routes/destination", {
            "lat": req.lat, "lon": req.lon, "destination": destination,
        })
    else:
        strategy, agent = await asyncio.to_thread(choose_strategy, req, weather)
        layout = strategy.layout
        route_body = {
            "lat": req.lat, "lon": req.lon, "distance_km": req.distance_km,
            "strategy": strategy.model_dump(),
        }
        preference = getattr(req, "preference", None)
        if preference:
            route_body["preference"] = preference
        result = await call_outdoor(api, "/api/v1/routes/plan", route_body)
    # Validate the path returned by a separately deployed outdoor service too.
    try:
        result["geojson"] = Line.model_validate(result["geojson"])
        for candidate in result.get("alternatives", []):
            candidate["geojson"] = Line.model_validate(candidate["geojson"])
    except (ValueError, KeyError, TypeError):
        raise LookupProblem(
            "OUTDOOR_API_UNAVAILABLE", "路由 API 回傳的路徑格式無效。", 503
        ) from None
    return {
        **result,
        "route_id": "dynamic-" + uuid4().hex,
        "weather": weather,
        "agent": agent,
        "layout": layout,
        "target_km": req.distance_km or result["distance_km"],
        "source": "Nominatim + Valhalla / OpenStreetMap" if destination else "Valhalla / OpenStreetMap",
        "route_review": "依距離、坡度、爬升及設施排序",
        "candidate_count": 1 + len(result.get("alternatives", [])),
    }
