"""非監督式分群：依蛋白質、脂肪、碳水的熱量占比，用 K-means 把食物分組。

舊方法（每 100 g 的公克數，標準化後分群）保留為對照組。
執行：app/.venv/Scripts/python.exe scripts/ml/clusterFoods.py
"""
from __future__ import annotations

import csv
from datetime import date

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from common import RESULTS, ROOT, SEED, environment, plotting, save_figure, save_json
from foodData import EXCLUDED_CATEGORIES, FDA_DIR, FEATURES, NUTRIENTS, SOURCE_URL, load_foods, load_long

PRODUCTS = ROOT / "app" / "backend" / "nutrtion" / "seeds" / "products.csv"
CLUSTER_SEED = ROOT / "app" / "backend" / "nutrtion" / "seeds" / "foodClusters.json"
K_RANGE = range(2, 11)
N_INIT = 10
SELECTED_K = 3
SELECTION_REASON = (
    "K=3 的輪廓係數在 2 到 10 之中最高，三群分別以蛋白質、脂肪、碳水為主，容易解讀。"
    "K=5 會另外分出混合型（例如水餃、三明治），但輪廓係數較低，本次不採用。"
)
KCAL_PER_GRAM = {"protein_g": 4, "fat_g": 9, "carbs_g": 4}
MIN_ENERGY_KCAL = 10          # 每 100 g 換算熱量低於此值的品項不分群，避免比例被四捨五入放大
STABILITY_SEEDS = range(1, 11)
SUBSAMPLES = 20
SUBSAMPLE_RATE = 0.8
# 群名稱是看過群中心與代表食物後才命名，只描述熱量來源。
NAMES = {"protein_g": "蛋白質為主", "fat_g": "脂肪為主", "carbs_g": "碳水為主"}
LABELS = {"protein_g": "蛋白質", "fat_g": "脂肪", "carbs_g": "碳水化合物"}
BASELINE_K = 5


def energy_shares(grams: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """grams 的欄位順序同 FEATURES；回傳熱量占比與每 100 g 換算熱量。"""
    energy = grams * np.array([KCAL_PER_GRAM[f] for f in FEATURES])
    total = energy.sum(axis=1)
    return energy / np.where(total > 0, total, 1)[:, None], total


def name_clusters(centers: np.ndarray) -> list[str]:
    """每群以占比最高的營養素命名；若兩群主要來源相同就報錯，需人工重新命名。"""
    keys = [FEATURES[int(np.argmax(center))] for center in centers]
    assert len(set(keys)) == len(keys), "群的主要熱量來源重複，請檢查命名"
    return keys


def read_products() -> list[dict]:
    with PRODUCTS.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        serving = float(row["serving_g"])
        for field in ("kcal", *FEATURES):
            row[f"{field}_100g"] = float(row[field]) * 100 / serving
    return rows


def name_baseline(centers: np.ndarray, kcal: list[float]) -> list[str]:
    """舊方法的五個群名（第一版的命名規則）。"""
    column = {f: i for i, f in enumerate(FEATURES)}
    ranks = (
        ("高碳水低脂（穀物為主）", lambda i: centers[i][column["carbs_g"]]),
        ("高脂（堅果與加工食品為主）", lambda i: centers[i][column["fat_g"]]),
        ("濃縮高蛋白（乾製品為主）", lambda i: centers[i][column["protein_g"]]),
        ("高蛋白（魚肉為主）", lambda i: centers[i][column["protein_g"]]),
        ("低熱量高水分（蔬果為主）", lambda i: -kcal[i]),
    )
    remaining, names = set(range(len(centers))), {}
    for name, rank in ranks:
        chosen = max(remaining, key=rank)
        names[chosen] = name
        remaining.remove(chosen)
    return [names[i] for i in range(len(centers))]


def baseline(used: pd.DataFrame, products: list[dict]) -> tuple[dict, list[str]]:
    """舊方法：每 100 g 公克數標準化後 K=5。回傳摘要與各商品的群名。"""
    grams = used[FEATURES].to_numpy()
    scaler = StandardScaler().fit(grams)
    X = scaler.transform(grams)
    model = KMeans(n_clusters=BASELINE_K, n_init=N_INIT, random_state=SEED).fit(X)
    kcal = [float(used["kcal"].to_numpy()[model.labels_ == i].mean()) for i in range(BASELINE_K)]
    names = name_baseline(scaler.inverse_transform(model.cluster_centers_), kcal)
    predicted = model.predict(scaler.transform(np.array([[p[f"{f}_100g"] for f in FEATURES] for p in products])))
    summary = {
        "features": "grams_per_100g_standardized", "selected_k": BASELINE_K,
        "silhouette": float(silhouette_score(X, model.labels_)),
        "clusters": [{"name": names[i], "size": int((model.labels_ == i).sum())} for i in range(BASELINE_K)],
    }
    return summary, [names[int(i)] for i in predicted]


def stability(X: np.ndarray, labels: np.ndarray) -> dict:
    seeds = [adjusted_rand_score(labels, KMeans(SELECTED_K, n_init=N_INIT, random_state=s).fit_predict(X))
             for s in STABILITY_SEEDS]
    rng = np.random.default_rng(SEED)
    subsamples = []
    for _ in range(SUBSAMPLES):
        index = rng.choice(len(X), int(len(X) * SUBSAMPLE_RATE), replace=False)
        subsamples.append(adjusted_rand_score(
            labels[index], KMeans(SELECTED_K, n_init=N_INIT, random_state=SEED).fit_predict(X[index])))
    return {
        "seed_ari_mean": float(np.mean(seeds)), "seed_ari_min": float(np.min(seeds)),
        "subsample_ari_mean": float(np.mean(subsamples)), "subsample_ari_min": float(np.min(subsamples)),
        "seeds": list(STABILITY_SEEDS), "subsamples": SUBSAMPLES, "subsample_rate": SUBSAMPLE_RATE,
    }


def main() -> None:
    long = load_long()
    foods = load_foods(long)
    excluded = foods[foods["食品分類"].isin(EXCLUDED_CATEGORIES)]["食品分類"].value_counts()
    kept = foods[~foods["食品分類"].isin(EXCLUDED_CATEGORIES)]
    missing = {name: int(kept[name].isna().sum()) for name in NUTRIENTS.values()}
    complete = kept.dropna(subset=list(NUTRIENTS.values()))
    X, energy = energy_shares(complete[FEATURES].to_numpy())
    enough = energy >= MIN_ENERGY_KCAL
    used, X = complete[enough], X[enough]

    models, scores = {}, []
    for k in K_RANGE:
        model = KMeans(n_clusters=k, n_init=N_INIT, random_state=SEED).fit(X)
        models[k] = model
        scores.append({"k": k, "inertia": float(model.inertia_),
                       "silhouette": float(silhouette_score(X, model.labels_))})
    model = models[SELECTED_K]
    keys = name_clusters(model.cluster_centers_)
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
            "center_share": {f: float(model.cluster_centers_[old][j]) for j, f in enumerate(FEATURES)},
            "center_per_100g": {f: float(members[f].mean()) for f in ("kcal", *FEATURES)},
            "examples": members["樣品名稱"].iloc[np.argsort(distance, kind="stable")[:6]].tolist(),
            "top_categories": members["食品分類"].value_counts().head(3).to_dict(),
        })

    products = read_products()
    old_summary, old_names = baseline(complete, products)
    shares, product_energy = energy_shares(np.array([[p[f"{f}_100g"] for f in FEATURES] for p in products]))
    product_rows = []
    for product, share, total, old_name in zip(products, shares, product_energy, old_names):
        row = {
            "id": product["id"], "name": product["name"], "role": product["role"],
            **{f"{f}_100g": product[f"{f}_100g"] for f in ("kcal", *FEATURES)},
            **{f"{f.removesuffix('_g')}_share": float(share[j]) for j, f in enumerate(FEATURES)},
            "cluster_id": None, "cluster_name": None, "baseline_cluster_name": old_name,
        }
        if total >= MIN_ENERGY_KCAL:
            cluster = clusters[new_id[int(model.predict(share[None])[0])]]
            row.update(cluster_id=cluster["id"], cluster_name=cluster["name"])
        product_rows.append(row)

    save_json(CLUSTER_SEED, {
        "schema_version": 2,
        "features": "energy_share",
        "clusters": [{"id": c["id"], "name": c["name"]} for c in clusters],
        "products": {p["id"]: p["cluster_id"] for p in product_rows if p["cluster_id"] is not None},
    })

    downloaded = date.fromtimestamp((FDA_DIR / "fda20.bin").stat().st_mtime).isoformat()
    ratio = PCA(n_components=2).fit(X).explained_variance_ratio_
    save_json(RESULTS / "clustering.json", {
        "environment": environment(),
        "parameters": {"random_state": SEED, "n_init": N_INIT, "features": "energy_share",
                       "kcal_per_gram": KCAL_PER_GRAM, "min_energy_kcal": MIN_ENERGY_KCAL, "k_range": list(K_RANGE)},
        "dataset": {
            "source": "衛生福利部食品藥物管理署「食品營養成分資料集」（data.gov.tw/dataset/8543，政府資料開放授權條款第 1 版）",
            "url": SOURCE_URL, "downloaded_at": downloaded, "rows_long": int(len(long)),
            "foods_raw": int(len(foods)), "foods_used": int(len(used)),
            "excluded": {name: {"count": int(excluded.get(name, 0)), "reason": reason}
                         for name, reason in EXCLUDED_CATEGORIES.items()},
            "dropped_missing": int(len(kept) - len(complete)), "missing_by_field": missing,
            "dropped_low_energy": int((~enough).sum()), "nutrient_items": list(NUTRIENTS),
        },
        "k_scores": scores, "selected_k": SELECTED_K, "selection_reason": SELECTION_REASON,
        "stability": stability(X, labels),
        "clusters": clusters, "products": product_rows, "baseline_per_100g": old_summary,
        "pca_explained_variance_ratio": ratio,
    })
    draw(X, labels, scores, clusters)
    for c in clusters:
        print(c["id"], c["name"], c["size"], {k: round(v, 2) for k, v in c["center_share"].items()}, c["examples"][:4])
    for p in product_rows:
        print(f'{p["name"]}: {p["baseline_cluster_name"]} → {p["cluster_name"]}')


def draw(X, labels, scores, clusters) -> None:
    plt = plotting()
    ks = [s["k"] for s in scores]
    for field, title, ylabel, name in (
        ("inertia", "手肘法：各 K 的群內平方和（熱量占比）", "inertia（越低越緊密）", "clusterElbow.png"),
        ("silhouette", "各 K 的輪廓係數（熱量占比）", "輪廓係數（越高越分得開）", "clusterSilhouette.png"),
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
    plt.title("食物分群的 PCA 二維投影\n（三個占比相加為 1，實際只有兩個維度）")
    plt.xlabel(f"主成分 1（解釋變異量 {ratio[0]:.1%}）")
    plt.ylabel(f"主成分 2（解釋變異量 {ratio[1]:.1%}）")
    plt.legend()
    save_figure(plt, "clusterPca.png")

    plt.figure(figsize=(9, 6))
    bottom = np.zeros(len(clusters))
    names = [f'{c["name"]}\n{c["size"]} 種' for c in clusters]
    for field in FEATURES:
        values = np.array([c["center_share"][field] for c in clusters])
        plt.bar(names, values, bottom=bottom, label=LABELS[field])
        bottom += values
    plt.ylabel("熱量占比（群中心）")
    plt.title("各群的熱量來源")
    plt.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=3)
    save_figure(plt, "clusterNutrients.png")


if __name__ == "__main__":
    main()
