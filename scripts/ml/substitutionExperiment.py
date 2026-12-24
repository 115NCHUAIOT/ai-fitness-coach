"""比較「同群替換」與「不同群替換」讓菜單離營養目標多遠（跑前、跑後 × 3、10、21 公里）。

對推薦前 5 組菜單的每個品項，換成每一個合格、同角色、不在菜單內的商品，
記錄整組菜單 score() 的增加量（越小代表換了之後越接近原本的營養目標）。
分別用新分群（熱量占比）與舊分群（每 100 g 營養值）計算。

執行：app/.venv/Scripts/python.exe scripts/ml/substitutionExperiment.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from statistics import mean, median
from unittest.mock import patch

from common import RESULTS, ROOT, environment, save_json

sys.path.insert(0, str(ROOT / "app"))
from backend.nutrtion.nutritionCore import service  # noqa: E402
from backend.nutrtion.nutritionCore.db import initialize_local  # noqa: E402

OCCASIONS = ("before_run", "after_run")
DISTANCES = (3, 10, 21)
GROUPS = ("same_cluster", "other_cluster")


def clusterings() -> dict[str, dict]:
    """方法名稱 → {商品 id: 群}。"""
    data = json.loads((RESULTS / "clustering.json").read_text(encoding="utf-8"))
    return {"energy_share": {p["id"]: p["cluster_id"] for p in data["products"]},
            "per_100g": {p["id"]: p["baseline_cluster_name"] for p in data["products"]}}


def main() -> None:
    methods = clusterings()
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "NUTRITION_DB": "sqlite", "NUTRITION_SQLITE_PATH": folder + "/menu.db"}):
        initialize_local()
        # 每個「菜單中的品項」一筆：{方法: {組別: [score 增加量]}}
        records, cases = [], []
        for occasion in OCCASIONS:
            for distance in DISTANCES:
                preferences = service.Preferences(occasion=occasion, distance_km=distance)
                products = service.eligible_products(preferences).values()
                plans = service.recommend(preferences)
                cases.append({"occasion": occasion, "distance_km": distance,
                              "menus": [{"name": p["name"], "score": service.score(p, p["targets"])}
                                        for p in plans]})
                for plan in plans:
                    goal, items = plan["targets"], plan["items"]
                    base = service.score(plan, goal)
                    used = {i["id"] for i in items}
                    for item in items:
                        record = {m: {g: [] for g in GROUPS} for m in methods}
                        for other in products:
                            if other["id"] in used or other["role"] != item["role"]:
                                continue
                            changed = service.swap(preferences, items, item, other, goal)
                            if not changed:
                                continue
                            delta = service.score(changed, goal) - base
                            for method, labels in methods.items():
                                same = labels[other["id"]] == labels[item["id"]]
                                record[method][GROUPS[0] if same else GROUPS[1]].append(delta)
                        records.append(record)

    groups, paired = [], []
    for method in methods:
        for group in GROUPS:
            values = [v for r in records for v in r[method][group]]
            groups.append({
                "clustering": method, "group": group, "n": len(values),
                "mean_score_increase": mean(values) if values else None,
                "median_score_increase": median(values) if values else None,
                "items_with_option_rate": sum(bool(r[method][group]) for r in records) / len(records),
            })
            print(groups[-1])
        both = [r[method] for r in records if all(r[method][g] for g in GROUPS)]
        paired.append({"clustering": method, "items": len(both),
                       "mean_same": mean(mean(r[GROUPS[0]]) for r in both) if both else None,
                       "mean_other": mean(mean(r[GROUPS[1]]) for r in both) if both else None})
        print(paired[-1])
    save_json(RESULTS / "substitution.json", {
        "environment": environment(),
        "definition": "score 增加量 = 換掉一個品項後整組菜單的 score() 減原本的 score()；"
                      "n 為（菜單品項, 替代商品）組合數；paired 只計兩組都有得換的品項，先對每個品項取平均。",
        "menu_items": len(records), "cases": cases, "groups": groups, "paired": paired,
    })


if __name__ == "__main__":
    main()
