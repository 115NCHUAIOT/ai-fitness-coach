"""Elevation lookup with an independent Mapzen terrain fallback."""

from functools import lru_cache
from math import isfinite
from threading import Lock
from time import monotonic, sleep

import httpx

from backend.openStreet.integrations.openMeteo import get_open_meteo

ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
TOPO_URL = "https://api.opentopodata.org/v1/mapzen"
_topo_lock = Lock()
_next_topo_request = 0.0


def _validated(heights, count):
    if len(heights) != count or any(
        not isinstance(h, (int, float)) or not isfinite(h) or not -500 <= h <= 9000
        for h in heights
    ):
        raise ValueError("Invalid elevation data")
    return tuple(heights)


@lru_cache(maxsize=64)
def elevation_profile(points):
    """All elevations within a profile use the same DEM."""
    coordinates = tuple((round(lon, 5), round(lat, 5)) for lon, lat in points)
    try:
        response = get_open_meteo(ELEVATION_URL, params={
            "latitude": ",".join(f"{lat:.5f}" for _, lat in coordinates),
            "longitude": ",".join(f"{lon:.5f}" for lon, _ in coordinates),
        }, timeout=5)
        return _validated(response.json()["elevation"], len(points)), "Open-Meteo / Copernicus DEM (90 m)"
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        pass

    global _next_topo_request
    with _topo_lock:
        sleep(max(0, _next_topo_request - monotonic()))
        try:
            response = httpx.get(TOPO_URL, params={
                "locations": "|".join(f"{lat:.5f},{lon:.5f}" for lon, lat in coordinates),
            }, timeout=8)
            response.raise_for_status()
            payload = response.json()
            if payload.get("status") != "OK":
                raise ValueError("Open Topo Data response unavailable")
            heights = [entry["elevation"] for entry in payload["results"]]
            return _validated(heights, len(points)), "Open Topo Data / Mapzen DEM (~30 m)"
        finally:
            # Respect the public provider's one-request-per-second limit even
            # when multiple candidate routes are enriched concurrently.
            _next_topo_request = monotonic() + 1
