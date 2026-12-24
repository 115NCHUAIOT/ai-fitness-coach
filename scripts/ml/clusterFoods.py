"""非監督式分群：依每 100 g 的蛋白質、脂肪、碳水，用 K-means 把食物分組。

執行：app/.venv/Scripts/python.exe scripts/ml/clusterFoods.py
"""
from __future__ import annotations

import csv
from datetime import date
import json

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from common import RESULTS, ROOT, SEED, environment, plotting, save_figure, save_json
from foodData import EXCLUDED_CATEGORIES, FDA_DIR, FEATURES, NUTRIENTS, SOURCE_URL, load_foods, load_long

PRODUCTS = ROOT / "app" / "backend" / "nutrtion" / "seeds" / "products.csv"
CLUSTER_SEED = ROOT / "app" / "backend" / "nutrtion" / "seeds" / "foodClusters.json"
K_RANGE = range(2, 11)
N_INIT = 10
SELECTED_K = 5
SELECTION_REASON = (
    "K=5 的輪廓係數在 2 到 10 之中最高，inertia 在 K=4、5 之後下降幅度明顯變小；"
    "五群的營養中心彼此可以解讀，也足以支援跑前與跑後推薦，因此不需要在分數與用途之間取捨。"
)
# 群名稱是看過群中心與代表食物後才命名；程式依群中心的特徵指派名稱（見 name_clusters）。
NAMES = {
    "low": "低熱量高水分（蔬果為主）",
    "protein": "高蛋白（魚肉為主）",
    "carb": "高碳水低脂（穀物為主）",
    "fat": "高脂（堅果與加工食品為主）",
    "dense": "濃縮高蛋白（乾製品為主）",
}
LABELS = {"protein_g": "蛋白質", "fat_g": "脂肪", "carbs_g": "碳水化合物"}


def name_clusters(centers: list[dict]) -> list[str]:
    """依群中心指派 NAMES 的鍵；中心若和觀察到的型態不符會直接報錯，避免硬套名稱。"""
    remaining = set(range(len(centers)))
    result: dict[int, str] = {}
    for key, rank in (
        ("carb", lambda c: c["carbs_g"]),
        ("fat", lambda c: c["fat_g"]),
        ("dense", lambda c: c["protein_g"]),
        ("protein", lambda c: c["protein_g"]),
        ("low", lambda c: -c["kcal"]),
    ):
        chosen = max(remaining, key=lambda i: rank(centers[i]))
        result[chosen] = key
        remaining.remove(chosen)
    by_key = {key: centers[i] for i, key in result.items()}
    assert by_key["carb"]["carbs_g"] > 50 and by_key["carb"]["fat_g"] < 10
    assert by_key["fat"]["fat_g"] > 25 and by_key["dense"]["protein_g"] > 30
    assert by_key["protein"]["protein_g"] > 15 and by_key["low"]["kcal"] < 100
    return [result[i] for i in range(len(centers))]


def read_products() -> list[dict]:
    with PRODUCTS.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        serving = float(row["serving_g"])
        for field in ("kcal", *FEATURES):
            row[f"{field}_100g"] = float(row[field]) * 100 / serving
    return rows


def main() -> None:
    long = load_long()
    foods = load_foods(long)
    excluded = foods[foods["食品分類"].isin(EXCLUDED_CATEGORIES)]["食品分類"].value_counts()
    kept = foods[~foods["食品分類"].isin(EXCLUDED_CATEGORIES)]
    missing = {name: int(kept[name].isna().sum()) for name in NUTRIENTS.values()}
    used = kept.dropna(subset=list(NUTRIENTS.values()))
    water = long[long["分析項"] == "水分"].set_index("整合編號")["每100克含量"].str.strip()
    water = pd.to_numeric(water, errors="coerce").reindex(used.index)

    scaler = StandardScaler().fit(used[FEATURES].to_numpy())
    X = scaler.transform(used[FEATURES].to_numpy())
    models, scores = {}, []
    for k in K_RANGE:
        model = KMeans(n_clusters=k, n_init=N_INIT, random_state=SEED).fit(X)
        models[k] = model
        scores.append({"k": k, "inertia": float(model.inertia_),
                       "silhouette": float(silhouette_score(X, model.labels_))})
    model = models[SELECTED_K]

    raw_centers = scaler.inverse_transform(model.cluster_centers_)
    centers = []
    for i in range(SELECTED_K):
        center = {"kcal": float(used["kcal"].to_numpy()[model.labels_ == i].mean())}
        center.update({f: float(raw_centers[i][j]) for j, f in enumerate(FEATURES)})
        centers.append(center)
    keys = name_clusters(centers)
    # 固定輸出順序，讓群編號不受 K-means 內部編號影響。
    order = sorted(range(SELECTED_K), key=lambda i: list(NAMES).index(keys[i]))
    new_id = {old: new for new, old in enumerate(order)}
    labels = np.array([new_id[label] for label in model.labels_])

    clusters = []
    for new, old in enumerate(order):
        members = used[labels == new]
        distance = np.linalg.norm(X[labels == new] - model.cluster_centers_[old], axis=1)
        clusters.append({
            "id": new, "key": keys[old], "name": NAMES[keys[old]], "size": int(len(members)),
            "center_per_100g": centers[old],
            "mean_water_g": float(water[labels == new].mean()),
            "examples": members["樣品名稱"].iloc[np.argsort(distance, kind="stable")[:6]].tolist(),
            "top_categories": members["食品分類"].value_counts().head(3).to_dict(),
        })

    products = read_products()
    product_X = scaler.transform(np.array([[p[f"{f}_100g"] for f in FEATURES] for p in products]))
    product_rows = []
    for product, old in zip(products, model.predict(product_X)):
        cluster = clusters[new_id[int(old)]]
        product_rows.append({
            "id": product["id"], "name": product["name"], "role": product["role"],
            **{f"{f}_100g": product[f"{f}_100g"] for f in ("kcal", *FEATURES)},
            "cluster_id": cluster["id"], "cluster_name": cluster["name"],
        })

    by_key = {c["key"]: c["id"] for c in clusters}
    save_json(CLUSTER_SEED, {
        "schema_version": 1,
        "clusters": [{"id": c["id"], "name": c["name"]} for c in clusters],
        "pre_run_cluster_ids": [by_key["carb"]],
        "post_run_cluster_ids": [by_key["protein"], by_key["dense"]],
        "products": {p["id"]: p["cluster_id"] for p in product_rows},
    })

    downloaded = date.fromtimestamp((FDA_DIR / "fda20.bin").stat().st_mtime).isoformat()
    save_json(RESULTS / "clustering.json", {
        "environment": environment(),
        "parameters": {"random_state": SEED, "n_init": N_INIT, "features": FEATURES, "k_range": list(K_RANGE)},
        "dataset": {
            "source": "衛生福利部食品藥物管理署「食品營養成分資料集」（data.gov.tw/dataset/8543，政府資料開放授權條款第 1 版）",
            "url": SOURCE_URL, "downloaded_at": downloaded, "rows_long": int(len(long)),
            "foods_raw": int(len(foods)), "foods_used": int(len(used)),
            "excluded": {name: {"count": int(excluded.get(name, 0)), "reason": reason}
                         for name, reason in EXCLUDED_CATEGORIES.items()},
            "dropped_missing": int(len(kept) - len(used)), "missing_by_field": missing,
            "nutrient_items": list(NUTRIENTS),
        },
        "k_scores": scores, "selected_k": SELECTED_K, "selection_reason": SELECTION_REASON,
        "clusters": clusters, "products": product_rows,
        "pca_explained_variance_ratio": PCA(n_components=2).fit(X).explained_variance_ratio_,
    })
    draw(X, labels, scores, clusters)
    for c in clusters:
        print(c["id"], c["name"], c["size"], {k: round(v, 1) for k, v in c["center_per_100g"].items()}, c["examples"][:4])
    for p in product_rows:
        print(f'{p["name"]}: {p["cluster_name"]}')


def draw(X, labels, scores, clusters) -> None:
    plt = plotting()
    ks = [s["k"] for s in scores]
    for field, title, ylabel, name in (
        ("inertia", "手肘法：各 K 的群內平方和", "inertia（越低越緊密）", "clusterElbow.png"),
        ("silhouette", "各 K 的輪廓係數", "輪廓係數（越高越分得開）", "clusterSilhouette.png"),
    ):
        plt.figure(figsize=(9, 5))
        plt.plot(ks, [s[field] for s in scores], marker="o")
        plt.axvline(SELECTED_K, color="gray", linestyle="--", label=f"選定 K={SELECTED_K}")
        plt.title(title)
        plt.xlabel("群數 K")
        plt.ylabel(ylabel)
        plt.legend()
        save_figure(plt, name)

    pca = PCA(n_components=2).fit(X)
    points, ratio = pca.transform(X), pca.explained_variance_ratio_
    plt.figure(figsize=(10, 7))
    for c in clusters:
        mask = labels == c["id"]
        plt.scatter(points[mask, 0], points[mask, 1], s=10, alpha=0.6, label=c["name"])
    plt.title("食物分群的 PCA 二維投影")
    plt.xlabel(f"主成分 1（解釋變異量 {ratio[0]:.1%}）")
    plt.ylabel(f"主成分 2（解釋變異量 {ratio[1]:.1%}）")
    plt.legend()
    save_figure(plt, "clusterPca.png")

    plt.figure(figsize=(11, 6))
    width = 0.26
    positions = np.arange(len(clusters))
    for offset, field in enumerate(FEATURES):
        plt.bar(positions + (offset - 1) * width, [c["center_per_100g"][field] for c in clusters], width, label=LABELS[field])
    plt.xticks(positions, [f'{c["name"]}\n平均 {c["center_per_100g"]["kcal"]:.0f} kcal' for c in clusters], fontsize=9)
    plt.ylabel("每 100 g 的公克數")
    plt.title("各群平均營養")
    plt.legend()
    save_figure(plt, "clusterNutrients.png")


if __name__ == "__main__":
    main()
