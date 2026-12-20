"""Area-level forecasts with a small, bounded, process-local cache."""

import os
from datetime import datetime, timedelta
from threading import Lock
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel

from backend.openStreet.integrations.forecast import HOUR, LIMITS, fetch_forecast
from backend.openStreet.services.routes import AREAS, TAIPEI, Location, LookupProblem

FRESH = timedelta(minutes=10)
MAX_AGE = timedelta(hours=1)
FIELDS = ["condition", *LIMITS]
_cache = {}
_retry_after = {}
_locks = {area_id: Lock() for area_id in AREAS}


class WeatherQuery(Location):
    at: AwareDatetime | None = None


class Weather(BaseModel):
    area_id: str
    source: Literal["CWA", "Open-Meteo"]
    source_url: str
    retrieved_at: AwareDatetime
    valid_at: AwareDatetime
    valid_until: AwareDatetime
    rain_period_hours: int
    cached: bool
    stale: bool
    fallback: bool
    condition: str | None
    temperature_c: float | None
    apparent_c: float | None
    humidity_pct: float | None
    wind_mps: float | None
    rain_pct: float | None
    missing_fields: list[str]


def _forecast(area, now, hour, key):
    cache_key = (area.area_id, bool(key))
    entry = _cache.get(cache_key)
    if entry:
        retrieved, slots = entry
        if now - retrieved < FRESH:
            return slots.get(hour), retrieved, True
    if cache_key in _retry_after and now < _retry_after[cache_key]:
        if entry and now - entry[0] < MAX_AGE:
            return entry[1].get(hour), entry[0], True
        return None, now, False
    try:
        slots = fetch_forecast(area, key)
        if not any(any(v is not None for v in slot.values()) for slot in slots.values()):
            raise ValueError("empty forecast")
        _retry_after.pop(cache_key, None)
        _cache[cache_key] = now, slots
        return slots.get(hour), now, False
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        StopIteration,
        AttributeError,
        OverflowError,
    ):
        _retry_after[cache_key] = now + timedelta(seconds=30)
        if entry and now - entry[0] < MAX_AGE:
            return entry[1].get(hour), entry[0], True
        return None, now, False


def get_weather(query: WeatherQuery) -> Weather:
    now = datetime.now(TAIPEI)
    area = query.resolve(now)
    requested = query.at or now
    if requested < now.replace(minute=0, second=0, microsecond=0) or requested > now + 48 * HOUR:
        raise LookupProblem("FORECAST_RANGE", "請選擇本小時起至未來 48 小時內的出發時間。")

    hour = requested.astimezone(TAIPEI).replace(minute=0, second=0, microsecond=0)
    cwa_key = os.getenv("CWA_API_KEY", "").strip()
    with _locks[area.area_id]:
        for key in [cwa_key, ""] if cwa_key else [""]:
            slot, retrieved, cached = _forecast(area, now, hour, key)
            if not slot or not any(value is not None for value in slot.values()):
                continue
            return Weather(
                area_id=area.area_id,
                source="CWA" if key else "Open-Meteo",
                source_url=(
                    "https://opendata.cwa.gov.tw/dataset/forecast/F-D0047-073"
                    if key
                    else "https://open-meteo.com/"
                ),
                retrieved_at=retrieved,
                valid_at=hour,
                valid_until=hour + HOUR,
                rain_period_hours=3 if key else 1,
                cached=cached,
                stale=now - retrieved >= FRESH,
                fallback=bool(cwa_key and not key),
                missing_fields=[f for f in FIELDS if slot.get(f) is None],
                **{f: slot.get(f) for f in FIELDS},
            )
    raise LookupProblem("WEATHER_UNAVAILABLE", "暫時找不到此時段的預報，請稍後重試。", 503)
