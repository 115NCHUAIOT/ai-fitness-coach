"""從結果 JSON 產生 Markdown 表格，並填入文件中的 <!-- results:名稱 --> 區塊。

執行：app/.venv/Scripts/python.exe scripts/ml/resultTables.py
"""
from __future__ import annotations

import json
import re

from common import RESULTS, ROOT

DOCUMENTS = ["docs/algorithm/report.md", "README.md", "docs/design.md", "docs/proposal.md"]
CRITERIA = {"distance": "距離誤差", "ascent": "平均爬升", "grade": "最大坡度", "toilets": "公廁", "shops": "便利商店"}
PREFERENCES = {"balanced": "均衡", "easy": "新手", "supply": "長跑補給"}
CLUSTERINGS = {"energy_share": "新（熱量占比）", "per_100g": "舊（每 100 g）"}
GROUPS = {"same_cluster": "同群同角色", "other_cluster": "不同群同角色"}


def load(name: str) -> dict:
    return json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))


def cell(value) -> str:
    if value is None:
        return "—"
    return f"{value:.4f}" if isinstance(value, float) else str(value)


def table(headers, rows) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def blocks() -> dict[str, str]:
    cls, clu, route, menu = (load(n) for n in ("classification", "clustering", "routeScoring", "substitution"))
    zh = {p["class"]: p["name_zh"] for p in cls["models"][0]["per_class"]}
    rejection = cls["unknown_rejection"]
    selected = next(m for m in cls["models"] if m["name"] == cls["selected"])
    out = {}
    out["models"] = table(
        ["模型", "最佳參數", "驗證 Macro-F1", "測試 Accuracy", "測試 Macro-F1", "分類毫秒／張", "模型 MB"],
        [[m["name"], "，".join(f"{k}={v}" for k, v in m["best_params"].items()), m["val_macro_f1"],
          m["test_accuracy"], m["test_macro_f1"], m["ms_per_image"], m["size_mb"]] for m in cls["models"]]
        + [["隨機猜", "—", None, cls["random_baseline"], None, None, None]])
    out["perClass"] = table(["類別", "中文", "Precision", "Recall", "F1"],
                            [[r["class"], r["name_zh"], r["precision"], r["recall"], r["f1"]]
                             for r in selected["per_class"]])
    out["confusions"] = table(["實際", "被判成", "張數"],
                              [[zh[r["true"]], zh[r["predicted"]], r["count"]] for r in cls["top_confusions"]])
    out["rejectionScores"] = table(["分數", "驗證 AUROC"],
                                   [[r["name"], r["val_auroc"]] for r in rejection["scores_compared"]])
    out["rejection"] = table(
        ["選用分數", "門檻", "測試 AUROC", "正確拒絕率", "誤拒率"],
        [[rejection["selected"], rejection["threshold"], rejection["test_auroc"],
          rejection["correct_reject_rate"], rejection["false_reject_rate"]]])
    out["clusterK"] = table(["K", "inertia", "輪廓係數"],
                            [[r["k"], r["inertia"], r["silhouette"]] for r in clu["k_scores"]])
    out["clusters"] = table(
        ["群", "名稱", "數量", "蛋白質熱量占比", "脂肪熱量占比", "碳水熱量占比", "平均熱量 kcal/100 g", "代表食物"],
        [[c["id"], c["name"], c["size"], *(c["center_share"][k] for k in ("protein_g", "fat_g", "carbs_g")),
          c["center_per_100g"]["kcal"], "、".join(c["examples"][:3])] for c in clu["clusters"]])
    weights = {**{PREFERENCES[k]: v for k, v in route["weights"].items()}, "AHP 草案": route["ahp"]["weights"]}
    out["weights"] = table(["準則", *weights],
                           [[label, *(w[key] for w in weights.values())] for key, label in CRITERIA.items()])
    rates = {(r["criterion"], r["change_pct"]): r["top1_unchanged_rate"]
             for r in route["sensitivity"] if r["preference"] == "balanced"}
    out["sensitivity"] = table(["均衡權重中調整的準則", "-50%", "-20%", "+20%", "+50%"],
                               [[label, *(rates[key, c] for c in (-50, -20, 20, 50))]
                                for key, label in CRITERIA.items()])
    for name, key in (("sensitivityReal", "sensitivity_real"), ("sensitivitySimulated", "sensitivity_simulated")):
        part = {(r["criterion"], r["change_pct"]): r["top1_unchanged_rate"]
                for r in route[key] if r["preference"] == "balanced"}
        out[name] = table(["均衡權重中調整的準則", "-50%", "-20%", "+20%", "+50%"],
                          [[label, *(part[k, c] for c in (-50, -20, 20, 50))] for k, label in CRITERIA.items()])
    out["timing"] = table(
        ["版本", "起點", "候選秒", "海拔秒", "設施秒", "總秒"],
        [[stage, r["origin"], *(f'{r[k]:.2f}' for k in ("candidates", "elevation", "facilities", "total"))]
         for stage, key in (("修改前", "before"), ("第 4 版", "previous"), ("第 5 版", "after")) for r in route["timing_s"][key]])
    usda = load("foodReferenceAdded")["items"]
    out["usda"] = table(["品項", "FDC ID", "英文名稱", "kcal", "蛋白質 g", "脂肪 g", "碳水 g"],
                        [[i["name"], str(i["fdc_id"]), i["description"],
                          *(f'{i[k]:g}' for k in ("kcal_per_100g", "protein_g", "fat_g", "carbs_g"))] for i in usda])
    out["preferences"] = table(
        ["偏好", "與均衡同一第一名", "每公里爬升 m", "最大坡度 %", "有公廁比率", "有商店比率", "距離誤差 %"],
        [[PREFERENCES[k], v["same_as_balanced_rate"], v["mean_ascent_m_per_km"], v["mean_max_grade_pct"],
          v["with_toilet_rate"], v["with_shop_rate"], v["mean_distance_error_pct"]]
         for k, v in route["preference_comparison"].items()])
    out["productClusters"] = table(
        ["商品", "舊方法（每 100 g）", "新方法（熱量占比）"],
        [[p["name"], p["baseline_cluster_name"], p["cluster_name"]] for p in clu["products"]])
    out["substitution"] = table(
        ["分群方法", "換成", "替換次數", "score 增加（平均）", "score 增加（中位數）", "有得換的品項比例"],
        [[CLUSTERINGS[g["clustering"]], GROUPS[g["group"]], g["n"], g["mean_score_increase"],
          g["median_score_increase"], g["items_with_option_rate"]] for g in menu["groups"]])
    out["substitutionPaired"] = table(
        ["分群方法", "兩組都有得換的品項", "同群平均增加", "不同群平均增加"],
        [[CLUSTERINGS[g["clustering"]], g["items"], g["mean_same"], g["mean_other"]] for g in menu["paired"]])
    return out


def main() -> None:
    generated = blocks()
    for name in DOCUMENTS:
        path = ROOT / name
        if not path.is_file():
            continue

        def fill(match):
            return f"<!-- results:{match[1]} -->\n{generated[match[1]]}<!-- /results -->"

        text = path.read_text(encoding="utf-8")
        updated = re.sub(r"<!-- results:(\w+) -->\n.*?<!-- /results -->", fill, text, flags=re.S)
        path.write_text(updated, encoding="utf-8", newline="\n")
        print("已更新", name)


if __name__ == "__main__":
    main()
