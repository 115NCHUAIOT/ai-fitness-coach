"""Convert weather providers to hourly local forecast slots, never mixing sources."""

from datetime import datetime, timedelta

import httpx

from backend.openStreet.services.routes import TAIPEI, Area

CWA = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-D0047-073"
METEO = "https://api.open-meteo.com/v1/forecast"
HOUR = timedelta(hours=1)

# provider field -> response field
CWA_FIELDS = {
    "Temperature": "temperature_c",
    "ApparentTemperature": "apparent_c",
    "RelativeHumidity": "humidity_pct",
    "WindSpeed": "wind_mps",
    "ProbabilityOfPrecipitation": "rain_pct",
    "Weather": "condition",
}
METEO_FIELDS = {
    "temperature_2m": "temperature_c",
    "apparent_temperature": "apparent_c",
    "relative_humidity_2m": "humidity_pct",
    "wind_speed_10m": "wind_mps",
    "precipitation_probability": "rain_pct",
    "weather_code": "condition",
}
LIMITS = {
    "temperature_c": (-60, 65),
    "apparent_c": (-90, 90),
    "humidity_pct": (0, 100),
    "rain_pct": (0, 100),
    "wind_mps": (0, 150),
}
WMO = {
    0: "晴朗",
    1: "晴時多雲",
    2: "多雲",
    3: "陰天",
    45: "霧",
    48: "霧淞",
    51: "小毛雨",
    53: "毛毛雨",
    55: "濃毛雨",
    56: "凍毛雨",
    57: "凍毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "凍雨",
    67: "凍雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "短暫小雨",
    81: "陣雨",
    82: "強陣雨",
    85: "陣雪",
    86: "強陣雪",
    95: "雷雨",
    96: "雷雨伴冰雹",
    99: "強雷雨伴冰雹",
}


def clean(field, value):
    if field == "condition":
        if isinstance(value, str) and value.strip() not in ("", "-", "--", "-99"):
            return value.strip()[:60]
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    low, high = LIMITS[field]
    return number if low <= number <= high else None


def local_time(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone(TAIPEI) if dt.tzinfo else dt.replace(tzinfo=TAIPEI)


def parse_cwa(payload, district):
    city = next(c for c in payload["records"]["Locations"] if c["LocationsName"] == "臺中市")
    location = next(loc for loc in city["Location"] if loc["LocationName"] == district)
    slots = {}
    for element in location["WeatherElement"]:
        times = element["Time"]
        for i, row in enumerate(times):
            # Point values are hourly at first, then three-hourly. Rain / conditions
            # have explicit intervals. Never select the first record by default.
            if "DataTime" in row:
                start = local_time(row["DataTime"])
                end = local_time(times[i + 1]["DataTime"]) if i + 1 < len(times) else start + HOUR
            else:
                start, end = local_time(row["StartTime"]), local_time(row["EndTime"])
            values = {
                field: clean(field, entry[key])
                for entry in row["ElementValue"]
                for key, field in CWA_FIELDS.items()
                if key in entry
            }
            if not values or end - start > 3 * HOUR:
                continue
            while start < end:
                slots.setdefault(start, {}).update(values)
                start += HOUR
    return slots


def parse_meteo(payload):
    hourly = payload["hourly"]
    slots = {}
    times = [local_time(value) for value in hourly["time"]]
    for i, stamp in enumerate(times):
        slot = {}
        for key, field in METEO_FIELDS.items():
            series = hourly.get(key) or []
            # Open-Meteo timestamps precipitation and weather codes at the
            # END of the preceding hour. Other fields are point forecasts.
            index = i
            if field in ("rain_pct", "condition"):
                index += 1
                if index >= len(times) or times[index] != stamp + HOUR:
                    slot[field] = None
                    continue
            raw = series[index] if index < len(series) else None
            slot[field] = clean(field, WMO.get(raw) if key == "weather_code" else raw)
        slots[stamp] = slot
    return slots


def fetch_forecast(area: Area, api_key: str):
    if api_key:
        response = httpx.get(
            CWA,
            headers={"Authorization": api_key},
            timeout=5,
            params={"format": "JSON", "LocationName": area.district},
        )
        response.raise_for_status()
        return parse_cwa(response.json(), area.district)
    # Only public area centroids go to the provider, never device coordinates.
    response = httpx.get(
        METEO,
        timeout=5,
        params={
            "latitude": area.lat,
            "longitude": area.lon,
            "hourly": ",".join(METEO_FIELDS),
            "wind_speed_unit": "ms",
            "timezone": "Asia/Taipei",
            "forecast_days": 4,
        },
    )
    response.raise_for_status()
    return parse_meteo(response.json())
