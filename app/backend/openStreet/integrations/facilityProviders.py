"""External POI adapters. Credentials stay in the backend."""

import os
from collections import OrderedDict
from hashlib import sha256
from json import dumps
from math import cos, isfinite, radians
from threading import Lock, RLock
from time import monotonic, sleep
from unicodedata import normalize
from urllib.parse import urlsplit

import httpx

GEOAPIFY_URL = "https://api.geoapify.com/v2/places"
DEFAULT_NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
# 對公用服務表明身分用的標頭，不含個人資料。
APP_USER_AGENT = "AI-Fitness-Coach/1.0 (+https://cyb.hackmad.net/)"
APP_REFERER = "https://cyb.hackmad.net/"
NOMINATIM_MIN_INTERVAL = 1.0
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_BACKUP_URL = "https://overpass.private.coffee/api/interpreter"
# 連線逾時會逐個 IP 累加（主服務有兩個 IP），兩個服務合計仍要在路線的 10 秒上限內。
OVERPASS_TIMEOUT = httpx.Timeout(5, connect=2)
UNREACHABLE_PAUSE = 5 * 60  # 連線失敗、逾時、5xx
REFUSED_PAUSE = 30 * 60  # 被限流或拒絕：403、406、429
CATEGORIES = ["amenity.toilet", "commercial.convenience"]
TTL = 15 * 60
STALE_TTL = 24 * 60 * 60
RETRY_DELAY = 30
_cache = OrderedDict()
_failures = OrderedDict()
_paused = {}  # 服務網址 → 暫停到什麼時候（monotonic 秒）
_lock = Lock()
_nominatim_request_lock = RLock()
_nominatim_last_request = 0.0


def _cached(key, fetch):
    now = monotonic()
    with _lock:
        previous = _cache.get(key)
        if previous and now - previous[0] < TTL:
            _cache.move_to_end(key)
            return previous[1], False
        if now < _failures.get(key, 0):
            if previous and now - previous[0] < STALE_TTL:
                return previous[1], True
            raise ValueError("Facility provider waiting to retry")
    try:
        result = fetch()
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        with _lock:
            _failures[key] = monotonic() + RETRY_DELAY
            _failures.move_to_end(key)
            while len(_failures) > 128:
                _failures.popitem(last=False)
        if previous and now - previous[0] < STALE_TTL:
            return previous[1], True
        raise
    with _lock:
        _failures.pop(key, None)
        _cache[key] = (monotonic(), result)
        _cache.move_to_end(key)
        while len(_cache) > 128:
            _cache.popitem(last=False)
    return result, False


def _geoapify_elements(features):
    elements = []
    for feature in features:
        props = feature.get("properties") or {}
        categories = props.get("categories") or []
        if "amenity.toilet" in categories:
            tags = {"amenity": "toilets"}
        elif "commercial.convenience" in categories:
            tags = {"shop": "convenience"}
        else:
            continue
        raw = (props.get("datasource") or {}).get("raw") or {}
        geometry = feature.get("geometry") or {}
        point = geometry.get("coordinates") if geometry.get("type") == "Point" else None
        if point is None:
            point = [props.get("lon"), props.get("lat")]
        if len(point) < 2 or point[0] is None or point[1] is None:
            continue
        elements.append({
            "lon": point[0], "lat": point[1],
            "tags": {
                **tags, "name": props.get("name") or raw.get("name") or props.get("brand"),
                "name:zh": raw.get("name:zh"),
                "access": raw.get("access"), "opening_hours": props.get("opening_hours") or raw.get("opening_hours"),
                "fee": props.get("fee") or raw.get("fee"),
            },
        })
    return elements


def geoapify_facilities(area):
    """Fetch at most 500 results using up to two pages."""
    token = os.getenv("GEOAPIFY_API_KEY", "").strip()
    if not token:
        raise ValueError("Geoapify key is not configured")

    def fetch():
        features = []
        with httpx.Client(timeout=6, headers={"x-api-key": token}) as client:
            for offset in (0, 250):
                try:
                    response = client.post(GEOAPIFY_URL, json={
                        "categories": CATEGORIES, "filter": area, "lang": "zh", "limit": 250, "offset": offset,
                    })
                    response.raise_for_status()
                    payload = response.json()
                    page = payload["features"]
                    if payload.get("type") != "FeatureCollection" or not isinstance(page, list):
                        raise ValueError("Invalid Geoapify response")
                except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                    if features:
                        return _geoapify_elements(features), True
                    raise
                features.extend(page)
                if len(page) < 250:
                    return _geoapify_elements(features), False
        return _geoapify_elements(features), True  # possibly truncated at our quota bound

    # The digest avoids sharing cached responses between changed keys.
    key = ("geoapify", sha256(token.encode()).hexdigest(), dumps(area, sort_keys=True))
    (elements, truncated), stale = _cached(key, fetch)
    return elements, stale, truncated


def _pause(url, seconds):
    with _lock:
        _paused[url] = monotonic() + seconds


def _overpass_request(url, query):
    """查一個服務；失敗時依原因暫停該服務，不分查詢範圍。"""
    with _lock:
        if monotonic() < _paused.get(url, 0):
            raise ValueError("Overpass service is paused")
    try:
        response = httpx.post(url, data={"data": query}, timeout=OVERPASS_TIMEOUT,
                              headers={"User-Agent": APP_USER_AGENT, "Referer": APP_REFERER})
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (403, 406, 429):
            _pause(url, REFUSED_PAUSE)
        elif status >= 500:
            _pause(url, UNREACHABLE_PAUSE)
        raise
    except httpx.TransportError:
        _pause(url, UNREACHABLE_PAUSE)
        raise
    result = response.json()
    elements = result["elements"]
    if result.get("remark") or not isinstance(elements, list):
        raise ValueError("Incomplete Overpass response")
    return elements


def overpass_facilities(around):
    """回傳 (elements, stale, truncated, backup)；主服務失敗才改查備用服務。"""
    def fetch():
        query = f'[out:json][timeout:5];(nwr{around}["amenity"="toilets"];nwr{around}["shop"="convenience"];);out center 400;'
        try:
            elements, backup = _overpass_request(OVERPASS_URL, query), False
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            elements, backup = _overpass_request(OVERPASS_BACKUP_URL, query), True
        return elements, len(elements) >= 400, backup

    (elements, truncated, backup), stale = _cached(("overpass", around), fetch)
    return elements, stale, truncated, backup


def _nominatim_endpoint():
    value = os.getenv("NOMINATIM_SEARCH_URL", DEFAULT_NOMINATIM_SEARCH_URL).strip() or DEFAULT_NOMINATIM_SEARCH_URL
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Invalid Nominatim endpoint")
    return value


def _nominatim_viewbox(lat, lon):
    radius = 21100
    latitude_delta = radius / 111195
    longitude_delta = min(180, radius / (111195 * max(abs(cos(radians(lat))), 1e-6)))
    west, east = max(-180, lon - longitude_delta), min(180, lon + longitude_delta)
    south, north = max(-85, lat - latitude_delta), min(85, lat + latitude_delta)
    return f"{west:.6f},{north:.6f},{east:.6f},{south:.6f}"


def _reserve_nominatim_slot():
    """Serialize public Nominatim searches to the service's one-request/second limit."""
    global _nominatim_last_request
    with _nominatim_request_lock:
        now = monotonic()
        wait = NOMINATIM_MIN_INTERVAL - (now - _nominatim_last_request)
        if _nominatim_last_request and wait > 0:
            sleep(wait)
            now = monotonic()
        _nominatim_last_request = now


def _nominatim_results(endpoint, text, lat, lon):
    params = {
        "q": text,
        "format": "jsonv2",
        "limit": 5,
        "addressdetails": 1,
        "namedetails": 1,
        "accept-language": "zh-TW,zh;q=0.9,en;q=0.8",
        "viewbox": _nominatim_viewbox(lat, lon),
        "bounded": 1,
    }
    request = httpx.Request(
        "GET",
        endpoint,
        params=params,
        headers={"User-Agent": APP_USER_AGENT, "Referer": APP_REFERER},
        extensions={"timeout": {"connect": 8, "read": 8, "write": 8, "pool": 8}},
    )
    # Serialize the complete request and enforce the public service's one/sec policy.
    with _nominatim_request_lock:
        _reserve_nominatim_slot()
        with httpx.HTTPTransport() as transport:
            response = transport.handle_request(request)
            try:
                response.read()
                if response.status_code != 200:
                    raise httpx.HTTPError("Nominatim unavailable")
                results = response.json()
            finally:
                response.close()
    if not isinstance(results, list):
        raise ValueError("Invalid Nominatim response")
    return results


def _normalized_name(value):
    return "".join(character for character in normalize("NFKC", str(value)).casefold() if character.isalnum())


def _nominatim_names(result):
    names = []
    details = result.get("namedetails")
    if isinstance(details, dict):
        names.extend(value for value in details.values() if isinstance(value, str))
    if isinstance(result.get("name"), str):
        names.append(result["name"])
    display = result.get("display_name")
    if isinstance(display, str):
        names.append(display.split(",", 1)[0].strip())
    return names


def geocode_destination(text, lat, lon):
    """Resolve a user-requested destination via cached, rate-limited public Nominatim."""
    from backend.openStreet.services.routes import LookupProblem, segment_m

    query = " ".join(str(text or "").split())
    if not query or len(query) > 160:
        raise LookupProblem("DESTINATION_UNRESOLVED", "請提供完整目的地名稱或地址。")
    try:
        endpoint = _nominatim_endpoint()
        key = ("nominatim", endpoint, _normalized_name(query), round(lat, 3), round(lon, 3))
        results, _stale = _cached(key, lambda: _nominatim_results(endpoint, query, lat, lon))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise LookupProblem("GEOCODER_UNAVAILABLE", "目的地查詢暫時無法使用，請稍後重試。", 503) from None

    query_name = _normalized_name(query)
    broad_types = {
        "country", "state", "province", "region", "county", "city", "town",
        "village", "hamlet", "suburb", "district", "municipality", "postcode",
        "administrative",
    }
    candidates = []
    for result in results[:5]:
        if not isinstance(result, dict):
            continue
        place_type = str(result.get("type", "")).casefold()
        if place_type in broad_types:
            continue
        try:
            candidate_lon, candidate_lat = float(result["lon"]), float(result["lat"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (
            isfinite(candidate_lon) and isfinite(candidate_lat)
            and -180 <= candidate_lon <= 180 and -85 <= candidate_lat <= 85
        ):
            continue
        distance = segment_m((lon, lat), (candidate_lon, candidate_lat))
        if not isfinite(distance) or distance > 21100:
            continue
        exact = query_name in {_normalized_name(name) for name in _nominatim_names(result)}
        candidates.append((exact, distance, candidate_lat, candidate_lon))

    if not candidates:
        raise LookupProblem("DESTINATION_UNRESOLVED", "附近找不到可信的目的地，請提供更完整的名稱或地址。")
    exact_matches = [candidate for candidate in candidates if candidate[0]]
    if exact_matches:
        chosen = min(exact_matches, key=lambda candidate: candidate[1])
    elif len(candidates) == 1:
        chosen = candidates[0]
    else:
        raise LookupProblem("DESTINATION_UNRESOLVED", "目的地有多個可能結果，請提供更完整的名稱或地址。")
    return {"lat": chosen[2], "lon": chosen[3]}
