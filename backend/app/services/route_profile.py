"""Bounded terrain and public-facility summaries for candidate running routes."""
from concurrent.futures import ThreadPoolExecutor
from math import isfinite

import httpx

from .routes import segment_m
from .facilities import route_facilities

ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"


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


def facilities(coordinates):
    # The external search uses rounded approximate road samples; final matching
    # uses the full, exact geometry inside the facility service.
    return route_facilities(coordinates, sample_path(coordinates, 80))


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
