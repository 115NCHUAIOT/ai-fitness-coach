"""Bounded terrain and public-facility summaries for candidate running routes."""
from concurrent.futures import ThreadPoolExecutor
from statistics import median
import httpx

from backend.openStreet.integrations.elevation import elevation_profile
from backend.openStreet.services.routes import segment_m
from backend.openStreet.services.facilities import route_facilities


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
        heights, source = elevation_profile(tuple((lon, lat) for lon, lat, _ in points))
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
            "source": source,
        }
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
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


# 路線加權評分（多準則決策）。每個準則先換算成 0 到 1（越大越差），再乘權重相加；總分越低越好。
CRITERIA = ("distance", "ascent", "grade", "toilets", "shops")
# 各準則換算值達到 1 的原始值，沿用原公式的上限。
DISTANCE_ERROR_CAP_PCT = 25          # 距離誤差超過 25% 的路線在產生候選時已淘汰
ASCENT_CAP_M_PER_KM = 100            # 原式：min(20, 每公里爬升 × 0.2)
GRADE_CAP_PCT = 12 / 0.7             # 原式：min(12, 最大坡度 × 0.7)
MISSING_TERRAIN_VALUE = 0.5          # 整批候選都沒有海拔資料時使用的中間值
MISSING_TERRAIN_NOTE = "海拔資料不足"
# balanced 等於原公式各準則的最高分（25、20、12、3、3）所占比例。
BALANCED_WEIGHTS = {"distance": 25 / 63, "ascent": 20 / 63, "grade": 12 / 63, "toilets": 3 / 63, "shops": 3 / 63}
EASY_WEIGHTS = {"distance": 0.30, "ascent": 0.38, "grade": 0.24, "toilets": 0.04, "shops": 0.04}      # 新手
SUPPLY_WEIGHTS = {"distance": 0.32, "ascent": 0.24, "grade": 0.14, "toilets": 0.15, "shops": 0.15}    # 長跑補給
ROUTE_WEIGHTS = {"balanced": BALANCED_WEIGHTS, "easy": EASY_WEIGHTS, "supply": SUPPLY_WEIGHTS}


def _ascent_per_km(candidate):
    return candidate["terrain"]["ascent_m"] / max(1, candidate["distance_km"])


def terrain_fill(candidates):
    """用同一批候選的中位數補缺少的爬升與坡度；全部缺值時回傳固定中間值。"""
    known = [c for c in candidates if c.get("terrain")]
    if not known:
        return {"ascent": MISSING_TERRAIN_VALUE, "grade": MISSING_TERRAIN_VALUE}
    return {
        "ascent": median(min(1, _ascent_per_km(c) / ASCENT_CAP_M_PER_KM) for c in known),
        "grade": median(min(1, (c["terrain"]["max_grade_pct"] or 0) / GRADE_CAP_PCT) for c in known),
    }


def score_breakdown(candidate, target_km, weights=BALANCED_WEIGHTS, fill=None):
    """回傳各準則的原始值、換算值、加權分數與總分。"""
    terrain_data, amenities = candidate.get("terrain"), candidate.get("facilities")
    error = abs(candidate["distance_km"] / target_km - 1) * 100
    raw = {"distance": error, "ascent": None, "grade": None,
           "toilets": amenities["toilets"] if amenities else None,
           "shops": amenities["shops"] if amenities else None}
    values = {"distance": min(1, error / DISTANCE_ERROR_CAP_PCT),
              "toilets": 0 if amenities and amenities["toilets"] else 1,
              "shops": 0 if amenities and amenities["shops"] else 1}
    if terrain_data:
        raw["ascent"], raw["grade"] = _ascent_per_km(candidate), terrain_data["max_grade_pct"]
        values["ascent"] = min(1, raw["ascent"] / ASCENT_CAP_M_PER_KM)
        values["grade"] = min(1, (raw["grade"] or 0) / GRADE_CAP_PCT)
    else:
        fill = fill or terrain_fill([])
        values.update(ascent=fill["ascent"], grade=fill["grade"])
    criteria = {
        name: {"raw": None if raw[name] is None else round(raw[name], 2),
               "normalized": round(values[name], 4),
               "weighted": round(values[name] * weights[name], 6)}
        for name in CRITERIA
    }
    return {
        "criteria": criteria,
        "total": round(sum(values[name] * weights[name] for name in CRITERIA), 9),
        "note": None if terrain_data else MISSING_TERRAIN_NOTE,
    }


def candidate_score(candidate, target_km, preference="balanced", fill=None):
    """Prefer distance accuracy, gentler sampled terrain and available facilities."""
    return score_breakdown(candidate, target_km, ROUTE_WEIGHTS[preference], fill)["total"]


def rank_candidates(candidates, target_km, preference="balanced"):
    """替每條候選加上 score 欄位，回傳由好到差排序的清單。"""
    weights, fill = ROUTE_WEIGHTS[preference], terrain_fill(candidates)
    for candidate in candidates:
        candidate["score"] = {"preference": preference,
                              **score_breakdown(candidate, target_km, weights, fill)}
    return sorted(candidates, key=lambda c: c["score"]["total"])


def _describe(name, mine, other):
    a, b = mine["raw"], other["raw"]
    if name == "distance":
        return f"距離更接近目標（誤差 {a:.1f}% 對 {b:.1f}%）"
    if name in ("ascent", "grade"):
        label, unit = ("爬升較少", " 公尺／公里") if name == "ascent" else ("最大坡度較緩", "%")
        if a is None or b is None:
            return f"{label}（含推估值）"
        return f"{label}（{a:.1f}{unit} 對 {b:.1f}{unit}）"
    return "沿線有公廁" if name == "toilets" else "沿線有便利商店"


def explain(ranked):
    """一兩句中文說明第一名比第二名好在哪裡。"""
    if not ranked:
        return None
    first = ranked[0]["score"]
    note = "部分路線海拔資料不足，以同批中位數或固定值推估。" if any(c["score"]["note"] for c in ranked) else ""
    if len(ranked) == 1:
        return "只找到一條符合距離的路線，沒有其他候選可比較。" + ("海拔資料不足。" if first["note"] else "")
    second = ranked[1]["score"]
    gains = sorted(
        ((second["criteria"][n]["weighted"] - first["criteria"][n]["weighted"], n) for n in CRITERIA),
        reverse=True,
    )
    reasons = [_describe(n, first["criteria"][n], second["criteria"][n]) for gain, n in gains[:2] if gain > 0.001]
    if not reasons:
        return f"比較了 {len(ranked)} 條路線，前兩名條件幾乎相同。" + note
    return f"比較了 {len(ranked)} 條路線，推薦這條是因為和第二名相比" + "、".join(reasons) + "。" + note
