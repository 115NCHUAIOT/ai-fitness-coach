"""Bounded terrain and public-facility summaries for candidate running routes."""
from concurrent.futures import ThreadPoolExecutor, wait
from statistics import median
from time import perf_counter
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


ENRICH_TIME_BUDGET_S = 10  # 海拔與設施合計的等待上限
ELEVATION_ERRORS = (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError, OverflowError)


def _summarise(points, heights, source, laps):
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


def terrain_batch(routes):
    """routes 是 (座標, 圈數) 清單；所有取樣點合併查詢，整批使用同一種高程資料。"""
    samples = [sample_path(coordinates) for coordinates, _ in routes]
    samples = [points if len(points) >= 2 else [] for points in samples]
    everything = tuple((lon, lat) for points in samples for lon, lat, _ in points)
    if not everything:
        return [None] * len(routes)
    try:
        heights, source = elevation_profile(everything)
        result, offset = [], 0
        for points, (_, laps) in zip(samples, routes):
            own = heights[offset:offset + len(points)]
            offset += len(points)
            result.append(_summarise(points, own, source, laps) if points else None)
        return result
    except ELEVATION_ERRORS:
        return [None] * len(routes)


def terrain(coordinates, laps):
    return terrain_batch([(coordinates, laps)])[0]


def facilities_batch(routes, external=True):
    return route_facilities(routes, external=external)


def enrich_candidates(candidates, timing=None):
    """同時查海拔與設施；超過時間上限就用已取得的資料。"""
    count = len(candidates)
    elapsed = {}

    def run(name, function, argument):
        start = perf_counter()
        try:
            return function(argument)
        finally:
            elapsed[name] = round(perf_counter() - start, 2)

    jobs = {
        "elevation": (terrain_batch, [(c["geojson"].coordinates, c["laps"]) for c in candidates]),
        "facilities": (facilities_batch, [c["geojson"].coordinates for c in candidates]),
    }
    # 不用 with：離開 with 會等所有工作結束，逾時就失去作用。
    pool = ThreadPoolExecutor(max_workers=2)
    futures = {name: pool.submit(run, name, *job) for name, job in jobs.items()}
    wait(futures.values(), timeout=ENRICH_TIME_BUDGET_S)
    results = {}
    for name, future in futures.items():
        if future.done():
            results[name] = future.result()
        elif name == "facilities":  # 外部服務逾時：仍使用本機已有的公廁資料
            results[name] = facilities_batch(jobs[name][1], external=False)
        else:
            results[name] = [None] * count
    pool.shutdown(wait=False, cancel_futures=True)
    for candidate, height, amenities in zip(candidates, results["elevation"], results["facilities"]):
        candidate["terrain"] = height
        candidate["facilities"] = amenities
    if timing is not None:
        timing.update({name: elapsed.get(name, float(ENRICH_TIME_BUDGET_S)) for name in jobs})
    return candidates


# 路線加權評分（多準則決策）。每個準則先換算成 0 到 1（越大越差），再乘權重相加；總分越低越好。
CRITERIA = ("distance", "ascent", "grade", "toilets", "shops")
# 各準則換算值達到 1 的原始值，沿用原公式的上限。
DISTANCE_ERROR_CAP_PCT = 25          # 距離誤差超過 25% 的路線在產生候選時已淘汰
ASCENT_CAP_M_PER_KM = 100            # 原式：min(20, 每公里爬升 × 0.2)
GRADE_CAP_PCT = 12 / 0.7             # 原式：min(12, 最大坡度 × 0.7)
MISSING_TERRAIN_VALUE = 0.5          # 整批候選都沒有海拔資料時使用的中間值
MISSING_TERRAIN_NOTE = "海拔資料不足"
MISSING_FACILITY_NOTE = "設施資料不足"
# 依數量計分的偏好：公廁與商店越多分數越好，到 FACILITY_FULL 處為止。其他偏好只看有沒有。
GRADED_PREFERENCES = {"supply"}
FACILITY_FULL = 3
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


def _facility_value(count, graded):
    """沒有資料 (None) 與沒有設施 (0) 的換算值都是 1；整批同時缺資料，不影響排序。"""
    if not count:
        return 1
    return 1 - min(count, FACILITY_FULL) / FACILITY_FULL if graded else 0


def score_breakdown(candidate, target_km, weights=BALANCED_WEIGHTS, fill=None, graded=False):
    """回傳各準則的原始值、換算值、加權分數與總分。"""
    terrain_data, amenities = candidate.get("terrain"), candidate.get("facilities")
    error = abs(candidate["distance_km"] / target_km - 1) * 100
    raw = {"distance": error, "ascent": None, "grade": None,
           "toilets": amenities["toilets"] if amenities else None,
           "shops": amenities["shops"] if amenities else None}
    notes = [] if terrain_data else [MISSING_TERRAIN_NOTE]
    if raw["toilets"] is None or raw["shops"] is None:
        notes.append(MISSING_FACILITY_NOTE)
    values = {"distance": min(1, error / DISTANCE_ERROR_CAP_PCT),
              "toilets": _facility_value(raw["toilets"], graded),
              "shops": _facility_value(raw["shops"], graded)}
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
        "note": "、".join(notes) or None,
    }


def candidate_score(candidate, target_km, preference="balanced", fill=None):
    """Prefer distance accuracy, gentler sampled terrain and available facilities."""
    return score_breakdown(candidate, target_km, ROUTE_WEIGHTS[preference], fill,
                           preference in GRADED_PREFERENCES)["total"]


def rank_candidates(candidates, target_km, preference="balanced"):
    """替每條候選加上 score 欄位，回傳由好到差排序的清單。"""
    weights, fill = ROUTE_WEIGHTS[preference], terrain_fill(candidates)
    for candidate in candidates:
        candidate["score"] = {"preference": preference,
                              **score_breakdown(candidate, target_km, weights, fill, preference in GRADED_PREFERENCES)}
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
    label = "公廁" if name == "toilets" else "便利商店"
    if a and b:
        return f"沿線{label}較多（{a:.0f} 處對 {b:.0f} 處）"
    return f"沿線有{label}"


def explain(ranked):
    """一兩句中文說明第一名比第二名好在哪裡。"""
    if not ranked:
        return None
    first = ranked[0]["score"]
    notes = [c["score"]["note"] or "" for c in ranked]
    note = "部分路線海拔資料不足，以同批中位數或固定值推估。" if any(MISSING_TERRAIN_NOTE in n for n in notes) else ""
    if any(MISSING_FACILITY_NOTE in n for n in notes):
        note += "設施資料不足，公廁或便利商店未列入比較。"
    if len(ranked) == 1:
        return "只找到一條符合距離的路線，沒有其他候選可比較。" + (first["note"] + "。" if first["note"] else "")
    second = ranked[1]["score"]
    gains = sorted(
        ((second["criteria"][n]["weighted"] - first["criteria"][n]["weighted"], n) for n in CRITERIA),
        reverse=True,
    )
    reasons = [_describe(n, first["criteria"][n], second["criteria"][n]) for gain, n in gains[:2] if gain > 0.001]
    if not reasons:
        return f"比較了 {len(ranked)} 條路線，前兩名條件幾乎相同。" + note
    return f"比較了 {len(ranked)} 條路線，推薦這條是因為和第二名相比" + "、".join(reasons) + "。" + note
