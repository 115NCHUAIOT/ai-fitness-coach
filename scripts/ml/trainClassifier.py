"""在訓練／驗證集上選 KNN、SVM 參數與「不認得的食物」分數。本程式完全不讀測試集。

執行：python scripts/ml/trainClassifier.py [--limit 20]
"""
from __future__ import annotations

import argparse
import time

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, roc_auc_score
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import Normalizer, StandardScaler
from sklearn.svm import SVC

from common import DATA, SEED
from food101 import FEATURES_DIR
from backend.foodCaleries.integrations.foodClassifier import rejection_score

KNN_K = (1, 3, 5, 7, 11, 15)
KNN_METRICS = ("euclidean", "cosine")
SVM_C = (0.1, 1, 10)
RBF_GAMMA = ("scale", 0.001)
LOGREG_C = (0.01, 0.1, 1)
TARGET_FALSE_REJECT = 0.10


def load(split: str, suffix: str):
    data = np.load(FEATURES_DIR / f"{split}{suffix}.npz")
    return data["X"], data["y"], data


def make_knn(k: int, metric: str):
    """euclidean 先做標準化；cosine 只看方向，改用長度正規化。"""
    scale = StandardScaler() if metric == "euclidean" else Normalizer()
    return make_pipeline(scale, KNeighborsClassifier(n_neighbors=k, metric=metric))


def make_svm(kernel: str, C: float, gamma="scale"):
    return make_pipeline(StandardScaler(), SVC(kernel=kernel, C=C, gamma=gamma, random_state=SEED, cache_size=1000))


def search(candidates, X, y, X_val, y_val):
    results = []
    for params, build in candidates:
        start = time.perf_counter()
        model = build().fit(X, y)
        score = float(f1_score(y_val, model.predict(X_val), average="macro"))
        results.append({"params": params, "val_macro_f1": score})
        print(params, f"val Macro-F1 {score:.4f} ({time.perf_counter() - start:.1f}s)", flush=True)
    return results, max(results, key=lambda r: r["val_macro_f1"])


def build_from(name: str, params: dict):
    if name == "KNN":
        return make_knn(params["k"], params["metric"])
    return make_svm(params["kernel"], params["C"], params.get("gamma", "scale"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int)
    suffix = f"_limit{p}" if (p := parser.parse_args().limit) else ""
    X, y, _ = load("train", suffix)
    X_val, y_val, _ = load("val", suffix)
    X_unknown, _, _ = load("unknown_val", suffix)

    knn = [({"k": k, "metric": m}, lambda k=k, m=m: make_knn(k, m)) for m in KNN_METRICS for k in KNN_K]
    svm = [({"kernel": "linear", "C": C}, lambda C=C: make_svm("linear", C)) for C in SVM_C]
    svm += [({"kernel": "rbf", "C": C, "gamma": g}, lambda C=C, g=g: make_svm("rbf", C, g))
            for C in SVM_C for g in RBF_GAMMA]
    knn_results, knn_best = search(knn, X, y, X_val, y_val)
    svm_results, svm_best = search(svm, X, y, X_val, y_val)
    logreg = [({"C": C}, lambda C=C: make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=3000)))
              for C in LOGREG_C]
    logreg_results, logreg_best = search(logreg, X, y, X_val, y_val)

    # 不認得的食物：所有分數器都只用訓練集建立，門檻只看驗證資料。
    svm_model = build_from("SVM", svm_best["params"]).fit(X, y)
    calibrated = CalibratedClassifierCV(build_from("SVM", svm_best["params"]), cv=5, ensemble=False).fit(X, y)
    neighbours = build_from("KNN", knn_best["params"]).fit(X, y)
    logistic = make_pipeline(StandardScaler(), LogisticRegression(C=logreg_best["params"]["C"], max_iter=3000)).fit(X, y)
    scorers = {
        "svm_probability": calibrated,
        "svm_decision_max": svm_model,
        "svm_decision_margin": svm_model,
        "knn_distance": neighbours,
        "logreg_probability": logistic,
    }

    def batch_scores(name, model, data):
        return np.array([rejection_score(name, model, data[i:i + 1]) for i in range(len(data))])

    comparison, validation = [], {}
    truth = np.r_[np.ones(len(X_val)), np.zeros(len(X_unknown))]
    for name, model in scorers.items():
        known, unknown = batch_scores(name, model, X_val), batch_scores(name, model, X_unknown)
        auroc = float(roc_auc_score(truth, np.r_[known, unknown]))
        comparison.append({"name": name, "val_auroc": auroc})
        validation[name] = (known, unknown)
        print(name, f"val AUROC {auroc:.4f}", flush=True)
    chosen = max(comparison, key=lambda r: r["val_auroc"])["name"]
    known = validation[chosen][0]
    threshold = float(np.quantile(known, TARGET_FALSE_REJECT))

    joblib.dump({
        "knn": {"search": knn_results, "best": knn_best},
        "svm": {"search": svm_results, "best": svm_best},
        "logreg": {"search": logreg_results, "best": logreg_best},
        "rejection": {
            "comparison": comparison, "selected": chosen, "scorer": scorers[chosen], "threshold": threshold,
            "high_threshold": float(np.median(known)),
            "val_false_reject_rate": float((known < threshold).mean()),
            "val_correct_reject_rate": float((validation[chosen][1] < threshold).mean()),
        },
    }, DATA / f"trainState{suffix}.joblib", compress=3)
    print("KNN", knn_best, "\nSVM", svm_best, "\n拒絕分數", chosen, "門檻", threshold)


if __name__ == "__main__":
    main()
