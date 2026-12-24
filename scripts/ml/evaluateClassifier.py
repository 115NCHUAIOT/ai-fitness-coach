"""用訓練＋驗證集重新訓練選好的參數，在官方測試集評估一次，並存下模型與結果。

執行：python scripts/ml/evaluateClassifier.py [--limit 20]
"""
from __future__ import annotations

import argparse
import json
import time

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support, roc_auc_score

from common import DATA, RESULTS, ROOT, SEED, environment, plotting, save_figure, save_json
from food101 import CLASSES, FEATURES_DIR
from trainClassifier import TARGET_FALSE_REJECT, build_from, load
from backend.foodCaleries.integrations.foodClassifier import BACKBONE, ML_DIR, classes, rejection_score

MODEL_LIMIT_MB = 20
EXAMPLES = 3


def classify_ms(model, X) -> float:
    """一次一筆的平均分類時間。"""
    rows = np.random.default_rng(SEED).choice(len(X), min(200, len(X)), replace=False)
    start = time.perf_counter()
    for i in rows:
        model.predict(X[i:i + 1])
    return (time.perf_counter() - start) * 1000 / len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int)
    limit = parser.parse_args().limit
    suffix = f"_limit{limit}" if limit else ""
    state = joblib.load(DATA / f"trainState{suffix}.joblib")
    info = json.loads((FEATURES_DIR / f"info{suffix}.json").read_text(encoding="utf-8"))
    X_train, y_train, _ = load("train", suffix)
    X_val, y_val, _ = load("val", suffix)
    X_test, y_test, test = load("test", suffix)
    X_unknown, _, unknown = load("unknown_test", suffix)
    X_full, y_full = np.r_[X_train, X_val], np.r_[y_train, y_val]
    names = {c["class"]: c["name_zh"] for c in classes()}
    labels = list(range(len(CLASSES)))

    models, fitted, predictions = [], {}, {}
    for name in ("SVM", "KNN"):
        best = state[name.lower()]["best"]
        start = time.perf_counter()
        model = build_from(name, best["params"]).fit(X_full, y_full)
        fit_seconds = time.perf_counter() - start
        predicted = model.predict(X_test)
        path = DATA / f"model{name}{suffix}.joblib"
        joblib.dump(model, path, compress=3)
        precision, recall, f1, support = precision_recall_fscore_support(y_test, predicted, labels=labels, zero_division=0)
        models.append({
            "name": name, "best_params": best["params"], "val_macro_f1": best["val_macro_f1"],
            "test_accuracy": float(accuracy_score(y_test, predicted)), "test_macro_f1": float(f1.mean()),
            "ms_per_image": classify_ms(model, X_test), "size_mb": path.stat().st_size / 1024 / 1024,
            "fit_seconds": fit_seconds,
            "per_class": [{"class": c, "name_zh": names[c], "precision": float(precision[i]),
                           "recall": float(recall[i]), "f1": float(f1[i]), "support": int(support[i])}
                          for i, c in enumerate(CLASSES)],
        })
        fitted[name], predictions[name] = model, predicted
        print(name, models[-1]["test_accuracy"], models[-1]["test_macro_f1"], models[-1]["size_mb"], flush=True)

    # 用驗證集 Macro-F1 決定上線模型，不看測試結果。
    selected = max(models, key=lambda m: m["val_macro_f1"])["name"]
    predicted = predictions[selected]
    matrix = confusion_matrix(y_test, predicted, labels=labels)
    pairs = sorted(((int(matrix[i, j]), i, j) for i in labels for j in labels if i != j), reverse=True)[:3]

    rejection = state["rejection"]
    name, scorer, threshold = rejection["selected"], rejection["scorer"], rejection["threshold"]
    known = np.array([rejection_score(name, scorer, X_test[i:i + 1]) for i in range(len(X_test))])
    other = np.array([rejection_score(name, scorer, X_unknown[i:i + 1]) for i in range(len(X_unknown))])
    test_auroc = float(roc_auc_score(np.r_[np.ones(len(known)), np.zeros(len(other))], np.r_[known, other]))

    version = f"mobilenetv3-large+{selected.lower()}-food15-v1"
    bundle_path = (ML_DIR if not limit else DATA) / "foodClassifier.joblib"
    bundle = {"classifier": fitted[selected], "labels": CLASSES, "rejection_name": name,
              "rejection_scorer": scorer, "threshold": threshold,
              "high_threshold": rejection["high_threshold"], "model_version": version}
    joblib.dump(bundle, bundle_path, compress=("lzma", 3))
    bundle_mb = bundle_path.stat().st_size / 1024 / 1024

    examples = {"correct": [], "wrong": [], "unknown": []}
    rng = np.random.default_rng(SEED)

    def record(kind, path, truth, pred, score):
        examples[kind].append({"path": f"app/data/ml/food101/food-101/images/{path}.jpg", "true": truth,
                               "predicted": pred, "score": float(score),
                               "confidence": "low" if score < threshold else
                               ("high" if score >= rejection["high_threshold"] else "medium")})

    for kind, mask in (("correct", predicted == y_test), ("wrong", predicted != y_test)):
        for i in rng.choice(np.flatnonzero(mask), min(EXAMPLES, int(mask.sum())), replace=False):
            record(kind, str(test["paths"][i]), CLASSES[y_test[i]], CLASSES[predicted[i]], known[i])
    unknown_pred = fitted[selected].predict(X_unknown)
    for i in rng.choice(len(X_unknown), EXAMPLES, replace=False):
        record("unknown", str(unknown["paths"][i]), str(unknown["classes"][unknown["y"][i]]),
               CLASSES[unknown_pred[i]], other[i])

    result = {
        "environment": {**environment(), "gpu": info.get("gpu"), "device_used": info["device"]},
        "parameters": {"random_state": SEED, "backbone": BACKBONE, "feature_dim": int(X_test.shape[1]),
                       "batch_size": info["batch_size"], "dtype": info["dtype"]},
        "dataset": {"name": "Food-101", "classes": CLASSES, "train": len(y_train), "val": len(y_val),
                    "test": len(y_test), "per_class": {"train": len(y_train) // 15, "val": len(y_val) // 15,
                                                      "test": len(y_test) // 15},
                    "official_split": info["official_split"],
                    "unknown_val_classes": list(np.load(FEATURES_DIR / f"unknown_val{suffix}.npz")["classes"]),
                    "unknown_test_classes": list(unknown["classes"])},
        "search": {k: state[k]["search"] for k in ("knn", "svm", "logreg")},
        "models": models,
        "feature_ms_per_image": info.get("single_image_ms"),
        "random_baseline": 1 / len(CLASSES),
        "selected": selected,
        "selection_rule": "以驗證集 Macro-F1 選擇",
        "confusion_matrix": {"labels": CLASSES, "matrix": matrix},
        "top_confusions": [{"true": CLASSES[i], "predicted": CLASSES[j], "count": n} for n, i, j in pairs],
        "unknown_rejection": {
            "scores_compared": rejection["comparison"], "selected": name, "threshold": threshold,
            "target_false_reject_rate": TARGET_FALSE_REJECT,
            "val_false_reject_rate": rejection["val_false_reject_rate"],
            "val_correct_reject_rate": rejection["val_correct_reject_rate"],
            "test_auroc": test_auroc,
            "correct_reject_rate": float((other < threshold).mean()),
            "false_reject_rate": float((known < threshold).mean()),
            "scorer_trained_on": "train（不含驗證集），讓驗證集選出的門檻可直接使用",
        },
        "bundle": {"path": bundle_path.relative_to(ROOT).as_posix(), "size_mb": bundle_mb,
                   "committed": bundle_mb <= MODEL_LIMIT_MB},
        "examples": examples,
    }
    if limit:
        print("流程測試完成（不寫入結果檔）")
        return
    save_json(RESULTS / "classification.json", result)
    (ML_DIR / "modelInfo.json").write_text(json.dumps(
        {"model_version": version, "classifier": selected, "backbone": BACKBONE, "size_mb": round(bundle_mb, 4)},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    draw(result, names)
    print("selected", selected, "bundle MB", bundle_mb, "test_auroc", test_auroc)


def draw(result, names) -> None:
    plt = plotting()
    matrix = np.array(result["confusion_matrix"]["matrix"])
    ticks = [names[c] for c in CLASSES]
    plt.figure(figsize=(11, 9))
    plt.imshow(matrix, cmap="Blues")
    plt.colorbar(label="張數")
    plt.xticks(range(len(ticks)), ticks, rotation=45, ha="right")
    plt.yticks(range(len(ticks)), ticks)
    for i in range(len(ticks)):
        for j in range(len(ticks)):
            if matrix[i, j]:
                plt.text(j, i, matrix[i, j], ha="center", va="center", fontsize=8,
                         color="white" if matrix[i, j] > matrix.max() / 2 else "black")
    plt.xlabel("預測類別")
    plt.ylabel("實際類別")
    plt.title(f'測試集混淆矩陣（{result["selected"]}）')
    save_figure(plt, "confusionMatrix.png")

    svm, knn = result["models"]
    positions = np.arange(len(CLASSES))
    plt.figure(figsize=(13, 9))
    plt.subplot(2, 1, 1)
    for offset, model in enumerate((svm, knn)):
        values = [model["test_accuracy"], model["test_macro_f1"]]
        bars = plt.bar(np.arange(2) + (offset - 0.5) * 0.35, values, 0.35, label=model["name"])
        plt.bar_label(bars, fmt="%.4f")
    plt.axhline(result["random_baseline"], color="gray", linestyle="--", label="隨機猜 1/15")
    plt.xticks(range(2), ["Accuracy", "Macro-F1"])
    plt.ylim(0, 1.1)
    plt.legend(loc="center")
    plt.title("SVM 與 KNN 的測試集比較")
    plt.subplot(2, 1, 2)
    for offset, model in enumerate((svm, knn)):
        plt.bar(positions + (offset - 0.5) * 0.4, [c["f1"] for c in model["per_class"]], 0.4, label=model["name"])
    plt.xticks(positions, ticks, rotation=45, ha="right")
    plt.ylim(0, 1)
    plt.ylabel("F1")
    plt.title("各類別 F1")
    plt.legend()
    plt.tight_layout()
    save_figure(plt, "svmKnnComparison.png")


if __name__ == "__main__":
    main()
