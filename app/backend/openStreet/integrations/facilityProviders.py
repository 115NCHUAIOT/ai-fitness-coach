"""External POI adapters. Credentials stay in the backend."""

import os
from collections import OrderedDict
from hashlib import sha256
from json import dumps
from threading import Lock
from time import monotonic

import httpx

GEOAPIFY_URL = "https://api.geoapify.com/v2/places"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
CATEGORIES = ["amenity.toilet", "commercial.convenience"]
TTL = 15 * 60
STALE_TTL = 24 * 60 * 60
RETRY_DELAY = 30
_cache = OrderedDict()
_failures = OrderedDict()
_lock = Lock()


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


def overpass_facilities(around):
    def fetch():
        query = f'[out:json][timeout:5];(nwr{around}["amenity"="toilets"];nwr{around}["shop"="convenience"];);out center 400;'
        response = httpx.post(OVERPASS_URL, data={"data": query}, timeout=7)
        response.raise_for_status()
        result = response.json()
        elements = result["elements"]
        if result.get("remark") or not isinstance(elements, list):
            raise ValueError("Incomplete Overpass response")
        return elements, len(elements) >= 400

    (elements, truncated), stale = _cached(("overpass", around), fetch)
    return elements, stale, truncated
