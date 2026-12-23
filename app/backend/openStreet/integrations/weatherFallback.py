"""Keyless global hourly forecast fallback from MET Norway."""

from collections import OrderedDict
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite
from threading import Lock
from time import monotonic

import httpx

MET_NORWAY = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
USER_AGENT = "PACE-weather-route/2.1 (https://github.com/115NCHUAIOT/ai-fitness-coach)"
_cache = OrderedDict()
_lock = Lock()


def _series(lat, lon):
    key = (round(lat, 2), round(lon, 2))
    with _lock:
        previous = _cache.get(key)
        if previous and monotonic() < previous[0]:
            _cache.move_to_end(key)
            return previous[1]
        headers = {"User-Agent": USER_AGENT}
        if previous and previous[2]:
            headers["If-Modified-Since"] = previous[2]
        response = httpx.get(MET_NORWAY, params={"lat": key[0], "lon": key[1]},
                             headers=headers, timeout=8)
        if response.status_code == 304 and previous:
            series = previous[1]
        else:
            response.raise_for_status()
            series = response.json()["properties"]["timeseries"]
            if not series:
                raise ValueError("Empty MET Norway forecast")
        # The global model updates every six hours. MET Norway asks clients to
        # wait at least three hours before repeating identical location requests.
        lifetime = 3 * 3600
        expires = response.headers.get("Expires")
        if expires:
            try:
                lifetime = max(lifetime, (parsedate_to_datetime(expires) - datetime.now(UTC)).total_seconds())
            except (TypeError, ValueError):
                pass
        _cache[key] = (monotonic() + lifetime, series, response.headers.get("Last-Modified") or headers.get("If-Modified-Since"))
        _cache.move_to_end(key)
        while len(_cache) > 64:
            _cache.popitem(last=False)
        return series


def _condition(symbol):
    symbol = symbol.split("_")[0]
    if "thunder" in symbol:
        return "雷雨"
    if "snow" in symbol:
        return "降雪"
    if "sleet" in symbol:
        return "雨夾雪"
    if "heavyrain" in symbol:
        return "大雨"
    if "rainshowers" in symbol:
        return "短暫陣雨"
    if "rain" in symbol:
        return "雨"
    return {"clearsky": "晴朗", "fair": "晴時多雲", "partlycloudy": "多雲",
            "cloudy": "陰天", "fog": "霧"}.get(symbol, "天氣未分類")


def met_norway_weather(lat, lon, at, *, current=False):
    requested = at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    candidates = []
    for row in _series(lat, lon):
        stamp = datetime.fromisoformat(row["time"]).astimezone(UTC)
        data = row["data"]
        if "next_1_hours" in data and (stamp == requested or (current and abs((stamp - at).total_seconds()) <= 3600)):
            candidates.append((stamp, data))
    if not candidates:
        raise ValueError("Requested hourly forecast unavailable")
    stamp, data = min(candidates, key=lambda item: abs((item[0] - requested).total_seconds()))
    hourly = data["next_1_hours"]
    temperature = float(data["instant"]["details"]["air_temperature"])
    rain = float(hourly["details"]["precipitation_amount"])
    if not (isfinite(temperature) and -80 <= temperature <= 65 and isfinite(rain) and 0 <= rain <= 500):
        raise ValueError("Invalid MET Norway weather values")
    return {
        "source": "MET Norway / Locationforecast",
        "valid_at": stamp.isoformat(),
        "temperature_c": temperature,
        "precipitation_mm": rain,
        "condition": _condition(hourly["summary"]["symbol_code"]),
    }
