"""Bounded terrain and public-facility summaries for candidate running routes."""
import json
from concurrent.futures import ThreadPoolExecutor
from math import cos, isfinite, radians, sqrt
from pathlib import Path

import httpx

from .routes import LookupProblem, segment_m

ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT = ROOT / "web/src/api/facilities-data.json"
CORRIDOR_M = 150
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"


def sample_path(coordinates, maximum=60):
    """Interpolate on the road geometry, sampling approximately every 100 m."""
    cumulative = [0.0]
    for a, b in zip(coordinates, coordinates[1:]):
        cumulative.append(cumulative[-1] + segment_m(a, b))
    total = cumulative[-1]
    if total <= 0:
        return []
    intervals = min(maximum - 1, max(1, round(total / 100)))
    samples = []
    index = 1
    for n in range(intervals + 1):
        distance = total * n / intervals
        while index < len(cumulative) - 1 and cumulative[index] < distance:
            index += 1
        span = cumulative[index] - cumulative[index - 1]
        ratio = (distance - cumulative[index - 1]) / span if span else 0
        a, b = coordinates[index - 1], coordinates[index]
        lon_delta = (b[0] - a[0] + 180) % 360 - 180
        samples.append(((a[0] + ratio * lon_delta + 180) % 360 - 180,
                        a[1] + ratio * (b[1] - a[1]), distance))
    return samples


def terrain(coordinates, laps):
    points = sample_path(coordinates)
    if len(points) < 2:
        return None
    try:
        response = httpx.get(ELEVATION_URL, params={
            "latitude": ",".join(f"{p[1]:.5f}" for p in points),
            "longitude": ",".join(f"{p[0]:.5f}" for p in points),
        }, timeout=4)
        response.raise_for_status()
        heights = response.json()["elevation"]
        if (len(heights) != len(points) or any(
            not isinstance(h, (int, float)) or not isfinite(h) or not -500 <= h <= 9000
            for h in heights
        )):
            return None
        grades = [
            abs(right - left) * 100 / (b[2] - a[2])
            for a, b, left, right in zip(points, points[1:], heights, heights[1:])
            if b[2] - a[2] >= 10
        ]
        return {
            "min_m": round(min(heights), 1), "max_m": round(max(heights), 1),
            "ascent_m": round(sum(max(0, b - a) for a, b in zip(heights, heights[1:])) * laps, 1),
            "max_grade_pct": round(max(grades), 1) if grades else None,
            "sample_spacing_m": round(points[1][2], 1),
            "source": "Open-Meteo / Copernicus DEM (90 m)",
        }
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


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


def facility_places(elements, distance_from, radius):
    places = []
    seen = set()
    for item in elements:
        tags = item.get("tags") or {}
        if tags.get("access") in {"private", "no", "customers", "permit"}:
            continue
        kind = "wc" if tags.get("amenity") == "toilets" else "shop" if tags.get("shop") == "convenience" else None
        if not kind:
            continue
        center = item.get("center", item)
        lon, lat = float(center["lon"]), float(center["lat"])
        if not (-180 <= lon <= 180 and -85 <= lat <= 85):
            continue
        key = (kind, round(lat, 5), round(lon, 5))
        if key in seen:
            continue
        seen.add(key)
        distance = distance_from((lon, lat))
        if distance > radius:
            continue
        places.append({"point":[lat,lon], "kind":kind,
                       "name":str(tags.get("name:zh") or tags.get("name") or tags.get("brand") or "")[:100],
                       "distance":round(distance), "hours":str(tags.get("opening_hours") or "")[:120],
                       "fee":str(tags.get("fee") or "")[:10]})
    return sorted(places, key=lambda place:place["distance"])


def overpass_facilities(around):
    query = f'[out:json][timeout:4];(nwr{around}["amenity"="toilets"];nwr{around}["shop"="convenience"];);out center 400;'
    response = httpx.post(OVERPASS_URL, data={"data":query}, timeout=5)
    response.raise_for_status()
    result = response.json()
    if result.get("remark") or len(result["elements"]) >= 400:
        raise ValueError("Incomplete facility results")
    return result["elements"]


def nearby_facilities(lat, lon):
    try:
        if 24.114 <= lat <= 24.126 and 120.671 <= lon <= 120.681:
            snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
            elements = snapshot["elements"]
            source = f"興大周邊圖資（{snapshot['date']}）。"
            if not (24.1161 <= lat <= 24.1219 and 120.674 <= lon <= 120.676):
                source += "部分範圍超出本機圖資。"
        else:
            elements = overpass_facilities(f"(around:1100,{lat:.3f},{lon:.3f})")
            source = "OpenStreetMap / Overpass"
        places = facility_places(elements, lambda point: segment_m((lon, lat), point), 1000)
        return {"places": places, "source": source, "radius_m": 1000}
    except (OSError, httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise LookupProblem("FACILITIES_UNAVAILABLE", "附近設施資料暫時無法取得。", 503) from None


def facilities(coordinates):
    # Only claim local coverage when the full corridor fits the downloaded area.
    inside = all(120.666 <= lon <= 120.684 and 24.109 <= lat <= 24.129
                 for lon, lat in coordinates)
    try:
        if inside:
            snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
            elements = snapshot["elements"]
            source = "OpenStreetMap 本機圖資 " + snapshot["date"]
        else:
            points = sample_path(coordinates, 80)
            if not points:
                return None
            # Send rounded road samples, not a user's live location. Final matching
            # uses the full geometry below. The enlarged search is only a prefilter.
            pairs = ",".join(f"{lat:.3f},{lon:.3f}" for lon, lat, _ in points)
            around = f"(around:450,{pairs})"
            elements, source = overpass_facilities(around), "OpenStreetMap / Overpass"
        places = facility_places(elements, lambda point: corridor_distance(point, coordinates), CORRIDOR_M)
        counts = {"toilets": sum(place["kind"] == "wc" for place in places),
                  "shops": sum(place["kind"] == "shop" for place in places)}
        return {**counts, "corridor_m":CORRIDOR_M, "source":source,
                "places":places[:50]}
    except (OSError, httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def enrich_candidates(candidates):
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [(pool.submit(terrain, c["geojson"].coordinates, c["laps"]),
                 pool.submit(facilities, c["geojson"].coordinates)) for c in candidates]
        for candidate, (height, amenities) in zip(candidates, jobs):
            candidate["terrain"] = height.result()
            candidate["facilities"] = amenities.result()
    return candidates


def candidate_score(candidate, target_km):
    """Prefer distance accuracy, gentler sampled terrain and available facilities."""
    score = abs(candidate["distance_km"] / target_km - 1) * 100
    terrain_data, amenities = candidate.get("terrain"), candidate.get("facilities")
    if terrain_data:
        score += min(20, terrain_data["ascent_m"] / max(1, candidate["distance_km"]) * 0.2)
        score += min(12, (terrain_data["max_grade_pct"] or 0) * 0.7)
    else:
        score += 3
    if amenities:
        score -= 3 * bool(amenities["toilets"]) + 3 * bool(amenities["shops"])
    return score
