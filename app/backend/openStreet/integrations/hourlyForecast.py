"""一次取得未來逐時天氣，供跑步預測使用。Open-Meteo 失敗時改用 MET Norway。"""

from collections import OrderedDict
from datetime import datetime
from threading import Lock
from time import monotonic

import httpx

from backend.openStreet.integrations import weatherFallback
from backend.openStreet.integrations.forecast import METEO, METEO_FIELDS, clean, parse_meteo
from backend.openStreet.integrations.openMeteo import get_open_meteo
from backend.openStreet.services.routes import TAIPEI

FRESH_S = 600
ERRORS = (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError)
_cache = OrderedDict()
_lock = Lock()


def _open_meteo(lat, lon):
    response = get_open_meteo(METEO, timeout=8, params={
        "latitude": lat, "longitude": lon, "hourly": ",".join(METEO_FIELDS),
        "wind_speed_unit": "ms", "timezone": "Asia/Taipei", "forecast_days": 3,
    })
    slots = parse_meteo(response.json())
    if not any(slot.get("temperature_c") is not None for slot in slots.values()):
        raise ValueError("Empty hourly forecast")
    return slots


def _met_norway(lat, lon):
    slots = {}
    for row in weatherFallback._series(lat, lon):
        data = row["data"]
        if "next_1_hours" not in data:
            continue
        now, following = data["instant"]["details"], data["next_1_hours"]
        rain = float(following["details"]["precipitation_amount"])
        slots[datetime.fromisoformat(row["time"]).astimezone(TAIPEI)] = {
            "temperature_c": clean("temperature_c", now.get("air_temperature")),
            "humidity_pct": clean("humidity_pct", now.get("relative_humidity")),
            "precipitation_mm": rain if 0 <= rain <= 500 else None,
            "condition": weatherFallback._condition(following["summary"]["symbol_code"]),
        }
    if not slots:
        raise ValueError("Empty hourly forecast")
    return slots


def hourly_forecast(lat, lon):
    """回傳 (來源, {台灣時間整點: 天氣})；兩個來源都失敗時回傳 (None, {})。"""
    key = round(lat, 2), round(lon, 2)
    with _lock:
        saved = _cache.get(key)
        if saved and monotonic() < saved[0]:
            return saved[1]
    for source, fetch in (("Open-Meteo", _open_meteo), ("MET Norway", _met_norway)):
        try:
            result = source, fetch(*key)
        except ERRORS:
            continue
        with _lock:
            _cache[key] = monotonic() + FRESH_S, result
            _cache.move_to_end(key)
            while len(_cache) > 64:
                _cache.popitem(last=False)
        return result
    return None, {}
