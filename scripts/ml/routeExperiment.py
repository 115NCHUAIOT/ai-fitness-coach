"""路線加權評分實驗：權重比較、AHP 一致性、敏感度分析。

真實候選路線只查詢一次並存成 tests/data/routeCandidates.json；之後重跑不再連外部服務。
執行：app/.venv/Scripts/python.exe scripts/ml/routeExperiment.py
"""
from __future__ import annotations

from datetime import date
import json
import random
import statistics
import sys
import time

import numpy as np

from common import RESULTS, ROOT, SEED, environment, plotting, save_figure, save_json

sys.path.insert(0, str(ROOT / "app"))
from backend.openStreet.services.dynamic import RunRequest, Strategy, plan_pedestrian_route  # noqa: E402
from backend.openStreet.services.routeProfile import (  # noqa: E402
    CRITERIA, GRADED_PREFERENCES, ROUTE_WEIGHTS, rank_candidates, score_breakdown, terrain_fill)

CANDIDATES = ROOT / "tests" / "data" / "routeCandidates.json"
# 第一版程式在本機量到的分段秒數（修改前），只供比較
TIMING_BEFORE = RESULTS / "routeTimingBefore.json"
TARGET_KM = 5
# 公開地標（不是任何人的所在位置）
LANDMARKS = [
    ("臺北大安森林公園", 25.0297, 121.5357),
    ("臺北國父紀念館", 25.0400, 121.5603),
    ("臺北象山公園", 25.0276, 121.5707),
    ("臺中公園", 24.1447, 120.6841),
    ("國立中興大學", 24.1230, 120.6750),
    ("臺中都會公園", 24.2070, 120.5960),
    ("臺南公園", 23.0005, 120.2115),
    ("高雄中央公園", 22.6245, 120.3007),
]
SIMULATED_SETS = 20
CHANGES = (-50, -20, 20, 50)
LABELS = {"distance": "距離誤差", "ascent": "平均爬升", "grade": "最大坡度", "toilets": "公廁", "shops": "便利商店"}
PREFERENCE_LABELS = {"balanced": "均衡", "easy": "新手", "supply": "長跑補給"}

# AHP 兩兩比較矩陣（列比欄重要幾倍）。這是草案，需由組員討論後確認，不是專家意見。
AHP_MATRIX = [
    # 距離  爬升  坡度  公廁  商店
    [1,     2,    2,    5,    5],    # 距離誤差
    [1 / 2, 1,    2,    4,    4],    # 平均爬升
    [1 / 2, 1 / 2, 1,   3,    3],    # 最大坡度
    [1 / 5, 1 / 4, 1 / 3, 1,  1],    # 公廁
    [1 / 5, 1 / 4, 1 / 3, 1,  1],    # 便利商店
]
RANDOM_INDEX_5 = 1.12


def ahp() -> dict:
    matrix = np.array(AHP_MATRIX, dtype=float)
    values, vectors = np.linalg.eig(matrix)
    top = int(np.argmax(values.real))
    weights = np.abs(vectors[:, top].real)
    weights /= weights.sum()
    ci = (values.real[top] - len(matrix)) / (len(matrix) - 1)
    return {"matrix": matrix.tolist(), "criteria": list(CRITERIA), "weights": dict(zip(CRITERIA, weights.tolist())),
            "lambda_max": float(values.real[top]), "cr": float(ci / RANDOM_INDEX_5), "status": "草案，需組員確認"}


def collect_real() -> list[dict]:
    if CANDIDATES.is_file():
        return json.loads(CANDIDATES.read_text(encoding="utf-8"))["sets"]
    sets, failures = [], []
    for name, lat, lon in LANDMARKS:
        start = time.perf_counter()
        try:
            result = plan_pedestrian_route(RunRequest(lat=lat, lon=lon, distance_km=TARGET_KM),
                                           Strategy(layout="circuit", laps=1))
        except Exception as exc:  # 公用服務可能暫時失敗，照實記錄
            failures.append({"origin": name, "error": f"{type(exc).__name__}: {exc}"})
            print(name, "失敗", exc)
            continue
        candidates = []
        for route in [result, *result["alternatives"]]:
            facilities = route.get("facilities")
            candidates.append({
                "distance_km": route["distance_km"], "terrain": route.get("terrain"),
                "facilities": facilities and {k: facilities[k] for k in ("toilets", "shops", "source")},
            })
        sets.append({"origin": name, "lat": lat, "lon": lon, "target_km": TARGET_KM, "source": "real",
                     "elapsed_s": round(time.perf_counter() - start, 1), "timing_s": result["timing_s"],
                     "candidates": candidates})
        print(name, len(candidates), "條", sets[-1]["elapsed_s"], "秒")
        time.sleep(5)
    CANDIDATES.parent.mkdir(parents=True, exist_ok=True)
    CANDIDATES.write_text(json.dumps(
        {"collected_on": date.today().isoformat(), "services": "Valhalla / 海拔與設施公用服務",
         "failures": failures, "sets": sets}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return sets


def simulate() -> list[dict]:
    rng = random.Random(SEED)
    sets = []
    for index in range(SIMULATED_SETS):
        hilliness = rng.choice([5, 15, 40])  # 每公里爬升的量級：平地、緩坡、丘陵
        candidates = []
        for _ in range(5):
            distance = round(TARGET_KM * rng.uniform(0.8, 1.2), 3)
            ascent = round(distance * rng.uniform(0.2, 2) * hilliness, 1)
            candidates.append({
                "distance_km": distance,
                "terrain": None if rng.random() < 0.1 else
                {"ascent_m": ascent, "max_grade_pct": round(rng.uniform(0.5, 1.5) * hilliness / 3 + 1, 1)},
                "facilities": {"toilets": rng.choice([0, 0, 1, 2]), "shops": rng.choice([0, 1, 2, 5])},
            })
        sets.append({"origin": f"模擬{index + 1:02d}", "target_km": TARGET_KM, "source": "simulated",
                     "candidates": candidates})
    return sets


def winner(entry: dict, weights: dict, preference: str) -> int:
    """回傳第一名在原清單中的索引。"""
    fill = terrain_fill(entry["candidates"])
    totals = [score_breakdown(c, entry["target_km"], weights, fill, preference in GRADED_PREFERENCES)["total"]
              for c in entry["candidates"]]
    return totals.index(min(totals))


def sensitivity_of(sets: list[dict], weights: dict) -> list[dict]:
    rows = []
    for preference, preset in weights.items():
        reference = [winner(s, preset, preference) for s in sets]
        for criterion in CRITERIA:
            for change in CHANGES:
                varied = dict(preset)
                varied[criterion] *= 1 + change / 100
                total = sum(varied.values())
                varied = {k: v / total for k, v in varied.items()}
                same = sum(winner(s, varied, preference) == r for s, r in zip(sets, reference))
                rows.append({"preference": preference, "criterion": criterion, "change_pct": change,
                             "top1_unchanged_rate": same / len(sets)})
    return rows


def graded_changes(sets: list[dict], weights: dict) -> int:
    return sum(winner(s, weights, "supply") != winner(s, weights, "balanced") for s in sets)


def facility_lookup(real: list[dict]) -> dict:
    """依設施資料完整度分組。full：每條候選都有線上圖資的公廁與商店；partial：只有部分本機資料。"""
    def level(entry) -> str:
        found = [c["facilities"] for c in entry["candidates"]]
        if not any(found):
            return "none"
        online = all(f and f["shops"] is not None and ("Overpass" in f["source"] or "Geoapify /" in f["source"])
                     for f in found)
        return "full" if online else "partial"

    levels = [level(s) for s in real]
    # 事後補查設施的組，timing_s 是補查前（沒有線上設施）量到的，一律算在沒有資料。
    timed_with_data = [v == "full" and "facility_recheck" not in s for s, v in zip(real, levels)]
    with_data = [s["timing_s"]["total"] for s, ok in zip(real, timed_with_data) if ok]
    without_data = [s["timing_s"]["total"] for s, ok in zip(real, timed_with_data) if not ok]
    rechecked = [s["facility_recheck"]["query_s"] for s in real if "facility_recheck" in s]
    return {
        "diagnosis": json.loads((RESULTS / "facilityDiagnosis.json").read_text(encoding="utf-8")),
        "sets_with_full_data": levels.count("full"),
        "sets_with_partial_data": levels.count("partial"),
        "sets_without_data": levels.count("none"),
        "median_s_with_data": statistics.median(with_data) if with_data else None,
        "median_s_without_data": statistics.median(without_data) if without_data else None,
        "sets_rechecked": len(rechecked),
        "median_recheck_query_s": statistics.median(rechecked) if rechecked else None,
    }


def timing(real: list[dict]) -> dict:
    before = json.loads(TIMING_BEFORE.read_text(encoding="utf-8"))
    after = [{"origin": s["origin"], "candidates_n": len(s["candidates"]), **s["timing_s"]} for s in real]
    previous = json.loads((RESULTS / "routeTimingV4.json").read_text(encoding="utf-8"))
    return {"before": before, "previous": previous, "after": after,
            "median_previous": statistics.median(r["total"] for r in previous),
            "median_before": statistics.median(r["total"] for r in before),
            "median_after": statistics.median(r["total"] for r in after)}


def main() -> None:
    real, simulated = collect_real(), simulate()
    sets = real + simulated
    assert len(sets) >= 20
    comparable = [s for s in sets if len(s["candidates"]) > 1]
    comparable_real = [s for s in real if len(s["candidates"]) > 1]
    comparable_simulated = [s for s in simulated if len(s["candidates"]) > 1]
    weights = {name: dict(value) for name, value in ROUTE_WEIGHTS.items()}
    base = [winner(s, weights["balanced"], "balanced") for s in comparable]
    sensitivity = sensitivity_of(comparable, weights)
    changes_on_real = {
        name: sum(winner(s, weights[name], name) != winner(s, weights["balanced"], "balanced") for s in comparable_real)
        for name in ("easy", "supply")
    }

    chosen = {name: [winner(s, preset, name) for s in comparable] for name, preset in weights.items()}
    ahp_result = ahp()
    ahp_winners = [winner(s, ahp_result["weights"], "ahp") for s in comparable]

    def mean_of(name, getter):
        values = [getter(s["candidates"][i]) for s, i in zip(comparable, chosen[name])]
        values = [v for v in values if v is not None]
        return float(np.mean(values)) if values else None

    preference_comparison = {
        name: {
            "same_as_balanced_rate": sum(a == b for a, b in zip(chosen[name], base)) / len(comparable),
            "mean_ascent_m_per_km": mean_of(name, lambda c: c["terrain"] and c["terrain"]["ascent_m"] / c["distance_km"]),
            "mean_max_grade_pct": mean_of(name, lambda c: c["terrain"] and c["terrain"]["max_grade_pct"]),
            "with_toilet_rate": mean_of(name, lambda c: c["facilities"] and float(c["facilities"]["toilets"] > 0)),
            "with_shop_rate": mean_of(name, lambda c: None if not c["facilities"] or c["facilities"]["shops"] is None else float(c["facilities"]["shops"] > 0)),
            "mean_distance_error_pct": mean_of(name, lambda c: abs(c["distance_km"] / TARGET_KM - 1) * 100),
        }
        for name in weights
    }

    pool = [s for s in real if len(s["candidates"]) > 2] or comparable
    example = max(pool, key=lambda s: len({winner(s, w, n) for n, w in weights.items()}))
    example_ranked = {
        name: rank_candidates([dict(c, label=f"路線{i + 1}") for i, c in enumerate(example["candidates"])],
                              example["target_km"], name)
        for name in weights
    }
    save_json(RESULTS / "routeScoring.json", {
        "environment": environment(),
        "parameters": {"random_state": SEED, "target_km": TARGET_KM, "changes_pct": list(CHANGES),
                       "sensitivity_method": "單一權重乘上 (1±比例) 後，全部權重重新正規化為總和 1"},
        "weights": weights,
        "ahp": ahp_result,
        "ahp_same_as_balanced_rate": sum(a == b for a, b in zip(ahp_winners, base)) / len(comparable),
        "candidate_sets": {
            "real": len(real), "simulated": len(simulated), "comparable": len(comparable),
            "real_candidates": [len(s["candidates"]) for s in real],
            "real_with_terrain": sum(all(c["terrain"] for c in s["candidates"]) for s in real),
            "real_with_facilities": sum(all(c["facilities"] for c in s["candidates"]) for s in real),
            "real_elapsed_s": [s.get("elapsed_s") for s in real],
        },
        "sensitivity": sensitivity,
        "sensitivity_real": sensitivity_of(comparable_real, weights),
        "sensitivity_simulated": sensitivity_of(comparable_simulated, weights),
        "preference_changes_on_real": changes_on_real,
        # 長跑補給的公廁、商店改成依數量給分後，和「有無」給分相比第一名改變幾組
        "supply_graded_changes": {
            "real": graded_changes(comparable_real, weights["supply"]),
            "simulated": graded_changes(comparable_simulated, weights["supply"]),
        },
        "timing_s": timing(real),
        "facility_lookup": facility_lookup(real),
        "preference_comparison": preference_comparison,
        "example": {
            "origin": example["origin"], "source": example["source"], "target_km": example["target_km"],
            "ranking": {name: [{"route": c["label"], "total": c["score"]["total"],
                                "criteria": c["score"]["criteria"]} for c in ranked]
                        for name, ranked in example_ranked.items()},
        },
    })
    draw(weights, ahp_result, sensitivity, example, example_ranked["balanced"])
    print("CR", ahp_result["cr"], ahp_result["weights"])
    print("balanced min rate", min(r["top1_unchanged_rate"] for r in sensitivity if r["preference"] == "balanced"))
    print(json.dumps(preference_comparison, ensure_ascii=False, indent=1))
    print("real changes", changes_on_real, "timing", timing(real)["median_after"])


def draw(weights, ahp_result, sensitivity, example, ranked) -> None:
    plt = plotting()
    positions = np.arange(len(CRITERIA))
    ticks = [LABELS[c] for c in CRITERIA]
    groups = [(PREFERENCE_LABELS[n], w) for n, w in weights.items()] + [("AHP 草案", ahp_result["weights"])]
    plt.figure(figsize=(11, 6))
    for offset, (label, values) in enumerate(groups):
        plt.bar(positions + (offset - 1.5) * 0.2, [values[c] for c in CRITERIA], 0.2, label=label)
    plt.xticks(positions, ticks)
    plt.ylabel("權重")
    plt.title(f'各組權重比較（AHP 一致性比率 CR={ahp_result["cr"]:.4f}）')
    plt.legend()
    save_figure(plt, "routeWeights.png")

    plt.figure(figsize=(11, 6))
    for offset, change in enumerate(CHANGES):
        values = [next(r["top1_unchanged_rate"] for r in sensitivity
                       if (r["preference"], r["criterion"], r["change_pct"]) == ("balanced", c, change))
                  for c in CRITERIA]
        plt.bar(positions + (offset - 1.5) * 0.2, values, 0.2, label=f"{change:+d}%")
    plt.xticks(positions, ticks)
    plt.ylim(0, 1.15)
    plt.ylabel("第一名維持不變的比率")
    plt.title("均衡權重的敏感度分析")
    plt.legend(ncol=4, loc="upper center")
    save_figure(plt, "routeSensitivity.png")

    plt.figure(figsize=(11, 6))
    bottom = np.zeros(len(ranked))
    names = [c["label"] for c in ranked]
    for criterion in CRITERIA:
        values = np.array([c["score"]["criteria"][criterion]["weighted"] for c in ranked])
        plt.bar(names, values, bottom=bottom, label=LABELS[criterion])
        bottom += values
    plt.ylabel("加權分數（越低越好）")
    kind = "真實查詢" if example["source"] == "real" else "模擬"
    plt.title(f'範例：{example["origin"]}（{kind}）各路線的準則分數')
    plt.legend()
    save_figure(plt, "routeExample.png")


if __name__ == "__main__":
    main()
