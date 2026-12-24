"""比較加入分群偏好前後的菜單推薦（跑前、跑後 × 3、10、21 公里）。

執行：app/.venv/Scripts/python.exe scripts/ml/menuComparison.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from common import RESULTS, ROOT, environment, save_json

sys.path.insert(0, str(ROOT / "app"))
from backend.nutrtion.nutritionCore import service  # noqa: E402
from backend.nutrtion.nutritionCore.db import initialize_local  # noqa: E402

OCCASIONS = ("before_run", "after_run")
DISTANCES = (3, 10, 21)


def gap(plan) -> dict:
    """菜單與目標的差距（公克）；脂肪只有跑前有上限，gap 為超出量。"""
    goal, got = plan["targets"], plan["nutrients"]
    return {
        "carbs_g": got["carbs_g"] - goal["carbs_g"],
        "protein_g": got["protein_g"] - goal["protein_g"],
        "fat_over_g": None if goal["fat_max_g"] is None else max(0.0, got["fat_g"] - goal["fat_max_g"]),
        "fat_g": got["fat_g"],
    }


def mean_gap(plans) -> dict:
    result = {}
    for key in ("carbs_g", "protein_g", "fat_over_g", "fat_g"):
        values = [abs(p["gap"][key]) for p in plans if p["gap"][key] is not None]
        result[key] = sum(values) / len(values) if values else None
    return result


def top(preferences) -> list[dict]:
    clusters = service.food_clusters()
    plans = []
    for plan in service.recommend(preferences):
        plans.append({
            "name": plan["name"], "gap": gap(plan), "nutrients": plan["nutrients"],
            "score": service.score(plan, plan["targets"]),
            "preferred_cluster": bool(service.cluster_bonus(preferences.occasion, plan["items"], clusters)),
        })
    return plans


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "NUTRITION_DB": "sqlite", "NUTRITION_SQLITE_PATH": folder + "/menu.db"}):
        initialize_local()
        rows = []
        for occasion in OCCASIONS:
            for distance in DISTANCES:
                preferences = service.Preferences(occasion=occasion, distance_km=distance)
                with patch.object(service, "CLUSTER_FILE", Path(folder) / "missing.json"):
                    before = top(preferences)
                after = top(preferences)
                # before 清單本身讀不到分群檔，這裡補標是否含偏好群，方便比較。
                clusters = service.food_clusters()
                products = service.eligible_products(preferences)
                by_name = {p["name"]: p for p in products.values()}
                for plan in before:
                    items = [by_name[n] for n in plan["name"].split(" + ")]
                    plan["preferred_cluster"] = bool(service.cluster_bonus(occasion, items, clusters))
                rows.append({
                    "occasion": occasion, "distance_km": distance,
                    "targets": service.targets(preferences),
                    "before": before, "after": after,
                    "gap_before": mean_gap(before), "gap_after": mean_gap(after),
                    "changed": [p["name"] for p in before] != [p["name"] for p in after],
                    "preferred_before": sum(p["preferred_cluster"] for p in before),
                    "preferred_after": sum(p["preferred_cluster"] for p in after),
                })
                print(occasion, distance, "有變化" if rows[-1]["changed"] else "相同",
                      rows[-1]["preferred_before"], "->", rows[-1]["preferred_after"],
                      {k: v and round(v, 2) for k, v in rows[-1]["gap_before"].items()},
                      {k: v and round(v, 2) for k, v in rows[-1]["gap_after"].items()})
    save_json(RESULTS / "menuComparison.json", {
        "environment": environment(), "cluster_bonus": service.CLUSTER_BONUS,
        "gap_definition": "前 5 組菜單與目標差距絕對值的平均（公克）", "comparisons": rows,
    })


if __name__ == "__main__":
    main()
