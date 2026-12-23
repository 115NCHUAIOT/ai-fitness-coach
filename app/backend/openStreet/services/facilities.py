"""Merge public facility sources for nearby and along-route searches."""

import json
import os
from math import cos, isfinite, radians, sqrt
from pathlib import Path

import httpx

from backend.openStreet.integrations.facilityProviders import geoapify_facilities, overpass_facilities
from backend.openStreet.integrations.publicToilets import government_toilets
from backend.openStreet.services.routes import LookupProblem, segment_m

SNAPSHOT = Path(__file__).resolve().parents[2] / "openStreet/web/src/api/facilities-data.json"
CORRIDOR_M = 150
NEARBY_M = 1000
PROVIDER_ERRORS = (OSError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, OverflowError)


def corridor_distance(point, coordinates):
    """Approximate perpendicular distance in metres to mapped path segments."""
    lon, lat = point
    xscale = 111195 * cos(radians(lat))
    yscale = 111195
    best = float("inf")
    for a, b in zip(coordinates, coordinates[1:]):
        ax = ((a[0] - lon + 180) % 360 - 180) * xscale
        ay = (a[1] - lat) * yscale
        bx = ((b[0] - lon + 180) % 360 - 180) * xscale
        by = (b[1] - lat) * yscale
        dx, dy = bx - ax, by - ay
        denominator = dx * dx + dy * dy
        t = max(0, min(1, -(ax * dx + ay * dy) / denominator)) if denominator else 0
        best = min(best, sqrt((ax + t * dx) ** 2 + (ay + t * dy) ** 2))
    return best


def _same_place(left, right):
    if left["kind"] != right["kind"]:
        return False
    a, b = left["point"], right["point"]
    distance = segment_m((a[1], a[0]), (b[1], b[0]))
    if distance <= 3:
        return True
    if left["kind"] == "wc":
        return distance <= 15
    left_name = left["name"].casefold().replace(" ", "")
    right_name = right["name"].casefold().replace(" ", "")
    return distance <= 25 and (left_name.startswith(right_name) or right_name.startswith(left_name))


def facility_places(elements, distance_from, radius):
    """Normalize OSM-style records from all adapters, then remove duplicates."""
    places = []
    for item in elements:
        try:
            tags = item.get("tags") or {}
            kind = "wc" if tags.get("amenity") == "toilets" else "shop" if tags.get("shop") == "convenience" else None
            if not kind or tags.get("access") in {"private", "no", "customers", "permit"}:
                continue
            center = item.get("center", item)
            lon, lat = float(center["lon"]), float(center["lat"])
            if not (-180 <= lon <= 180 and -85 <= lat <= 85):
                continue
            distance = distance_from((lon, lat))
            if not isfinite(distance) or distance > radius:
                continue
            place = {"point": [lat, lon], "kind": kind,
                     "name": str(tags.get("name:zh") or tags.get("name") or tags.get("brand") or "")[:100],
                     "distance": round(distance), "hours": str(tags.get("opening_hours") or "")[:120],
                     "fee": str(tags.get("fee") or "")[:10]}
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            continue
        existing = next((other for other in places if _same_place(other, place)), None)
        if existing:
            # Government coordinates/names have priority; fill missing metadata.
            for field in ("name", "hours", "fee"):
                if not existing[field]:
                    existing[field] = place[field]
        else:
            places.append(place)
    return sorted(places, key=lambda place: place["distance"])


def _bounds(coordinates, radius):
    latitudes = [lat for _, lat in coordinates]
    longitudes = [lon for lon, _ in coordinates]
    padding_lat = radius / 111195
    padding_lon = padding_lat / max(.01, cos(radians(max(map(abs, latitudes)))))
    return (min(longitudes) - padding_lon, min(latitudes) - padding_lat,
            max(longitudes) + padding_lon, max(latitudes) + padding_lat)


def _campus_snapshot(bounds):
    west, south, east, north = bounds
    overlaps = west <= 120.686 and east >= 120.664 and south <= 24.131 and north >= 24.107
    if not overlaps:
        return [], None
    try:
        snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        return snapshot["elements"], f"興大周邊圖資（{snapshot['date']}）"
    except PROVIDER_ERRORS:
        return [], None


def _search(area, around, bounds, distance, radius, *, local_coverage=False):
    official, government_source = government_toilets(bounds)
    campus, campus_source = _campus_snapshot(bounds)
    elements = list(official)
    sources = [government_source] if government_source else []
    geo_complete = False
    general_available = False
    general_complete = False
    # Try the managed Places service whenever configured, including the campus.
    configured = bool(os.getenv("GEOAPIFY_API_KEY", "").strip())
    if configured:
        try:
            geo, stale, truncated = geoapify_facilities(area)
            elements.extend(geo)
            sources.append("Geoapify / OpenStreetMap" +
                           ("（前次快取）" if stale else "") +
                           ("（部分結果）" if truncated else ""))
            general_available = True
            geo_complete = not (stale or truncated)
            general_complete = geo_complete
        except PROVIDER_ERRORS:
            pass
    # A complete campus snapshot also makes the demo usable without any API key.
    if not geo_complete and (not local_coverage or not campus_source or configured):
        try:
            fallback, stale, truncated = overpass_facilities(around)
            elements.extend(fallback)
            sources.append("OpenStreetMap / Overpass" +
                           ("（前次快取）" if stale else "") +
                           ("（部分結果）" if truncated else ""))
            general_available = True
            general_complete = general_complete or not (stale or truncated)
        except PROVIDER_ERRORS:
            pass
    # Include the original campus data as a local backup and extra POI coverage.
    if campus_source:
        elements.extend(campus)
        sources.append(campus_source)
        general_available = True
        general_complete = general_complete or local_coverage
    if not sources:
        raise LookupProblem("FACILITIES_UNAVAILABLE", "附近設施資料暫時無法取得。", 503)
    if not general_available:
        sources.append("僅有官方公廁，便利商店暫時無法查詢")
    elif not general_complete:
        sources.append("部分範圍或類別資料可能缺漏")
    return facility_places(elements, distance, radius), "；".join(sources)


def nearby_facilities(lat, lon):
    area = {"type": "circle", "lat": round(lat, 3), "lon": round(lon, 3), "radius": 1100}
    nearby = f"(around:1100,{lat:.3f},{lon:.3f})"
    local = 24.1161 <= lat <= 24.1219 and 120.674 <= lon <= 120.676
    places, source = _search(area, nearby, _bounds([(lon, lat)], NEARBY_M),
                             lambda point: segment_m((lon, lat), point), NEARBY_M,
                             local_coverage=local)
    return {"places": places, "source": source, "radius_m": NEARBY_M}


def route_facilities(coordinates, samples):
    if not samples:
        return None
    points = []
    for lon, lat, _ in samples:
        point = (round(lon, 3), round(lat, 3))
        if not points or points[-1] != point:
            points.append(point)
    if len(points) > 1:
        area = {"type": "polyline", "geometry": {"type": "LineString", "coordinates": points},
                "buffer": 450}
    else:
        area = {"type": "circle", "lon": points[0][0], "lat": points[0][1], "radius": 450}
    pairs = ",".join(f"{lat:.3f},{lon:.3f}" for lon, lat in points)
    local = all(120.666 <= lon <= 120.684 and 24.109 <= lat <= 24.129 for lon, lat in coordinates)
    try:
        places, source = _search(area, f"(around:450,{pairs})", _bounds(coordinates, CORRIDOR_M),
                                 lambda point: corridor_distance(point, coordinates), CORRIDOR_M,
                                 local_coverage=local)
    except LookupProblem:
        return None
    return {"toilets": sum(p["kind"] == "wc" for p in places),
            "shops": sum(p["kind"] == "shop" for p in places),
            "corridor_m": CORRIDOR_M, "source": source, "places": places[:50]}
