"""補畫模型比較圖：參數曲線、學習曲線、KNN 混淆矩陣、不認得食物的 ROC 曲線。

只使用已選好的參數與已存的特徵、模型，不重新選參數、不改 classification.json。
參數曲線與學習曲線看驗證集；混淆矩陣與 ROC 用測試集，只供報告，不拿來選模型。
執行：python scripts/ml/modelCurves.py
"""
from __future__ import annotations

import json
import sys
import time

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, roc_auc_score, roc_curve

from common import DATA, RESULTS, SEED, environment, plotting, save_figure, save_json
from food101 import CLASSES
from trainClassifier import build_from, load
from backend.foodCaleries.integrations.foodClassifier import classes, rejection_score

SIZES = (25, 50, 100, 200, 400, 600)  # 每類訓練張數
REPEATS = 3  # 每種張數重複抽樣次數；用全部資料時只有一種抽法
TOLERANCE = 0.0002
SCORE_NAMES = {"logreg_probability": "Logistic Regression 最大機率（採用）",
               "svm_decision_max": "SVM 決策值", "knn_distance": "KNN 平均距離"}


def check(name: str, value: float, expected: float) -> None:
    """重算值必須和已報告的數字相同，否則停止、不寫任何檔案。"""
    if abs(value - expected) > TOLERANCE:
        sys.exit(f"{name} 重算為 {value:.4f}，和報告的 {expected:.4f} 不同，停止。")
    print(f"{name} 重算 {value:.4f}，和報告相同", flush=True)


def learning_curve(best: dict) -> list[dict]:
    X, y, _ = load("train", "")
    X_val, y_val, _ = load("val", "")
    rows = {c: np.flatnonzero(y == c) for c in range(len(CLASSES))}
    points = []
    for size in SIZES:
        repeats = 1 if size >= min(len(r) for r in rows.values()) else REPEATS
        for name, params in best.items():
            scores = []
            for repeat in range(repeats):
                rng = np.random.default_rng([SEED, size, repeat])  # 兩個模型抽到相同的照片
                chosen = np.concatenate([rng.choice(r, min(size, len(r)), replace=False) for r in rows.values()])
                model = build_from(name, params).fit(X[chosen], y[chosen])
                scores.append(float(f1_score(y_val, model.predict(X_val), average="macro")))
            points.append({"model": name, "per_class": size, "train_images": size * len(CLASSES), "repeats": repeats,
                           "val_macro_f1_mean": float(np.mean(scores)), "val_macro_f1_min": min(scores),
                           "val_macro_f1_max": max(scores)})
            print(name, f"每類 {size} 張", f"驗證 Macro-F1 {np.mean(scores):.4f}", flush=True)
    return points


def roc_points(state: dict, best: dict) -> list[dict]:
    X, y, _ = load("train", "")
    X_test, _, _ = load("test", "")
    X_unknown, _, _ = load("unknown_test", "")
    rejection = state["rejection"]
    scorers = {rejection["selected"]: rejection["scorer"]}
    for name, model in (("svm_decision_max", "SVM"), ("knn_distance", "KNN")):
        if name not in scorers:
            scorers[name] = build_from(model, best[model]).fit(X, y)
    truth = np.r_[np.ones(len(X_test)), np.zeros(len(X_unknown))]
    curves = []
    for name, scorer in scorers.items():
        values = np.array([rejection_score(name, scorer, row[None]) for row in np.r_[X_test, X_unknown]])
        # 認得的食物當正類：橫軸是「不認得卻放行」，縱軸是「認得且放行」。
        false_accept, true_accept, _ = roc_curve(truth, values)
        grid = np.linspace(0, 1, 101)
        curve = {"score": name, "selected": name == rejection["selected"],
                 "test_auroc": float(roc_auc_score(truth, values)),
                 "false_accept_rate": grid, "true_accept_rate": np.interp(grid, false_accept, true_accept)}
        if curve["selected"]:
            known, unknown = values[truth == 1], values[truth == 0]
            curve["operating_point"] = {"threshold": rejection["threshold"],
                                        "false_accept_rate": float((unknown >= rejection["threshold"]).mean()),
                                        "true_accept_rate": float((known >= rejection["threshold"]).mean())}
        curves.append(curve)
        print(name, f"測試 AUROC {curve['test_auroc']:.4f}", flush=True)
    return curves


def draw(reported: dict, points: list[dict], matrices: dict, curves: list[dict]) -> None:
    plt = plotting()
    search = reported["search"]

    plt.figure(figsize=(9, 6))
    for metric, label in (("euclidean", "歐氏距離"), ("cosine", "餘弦距離")):
        rows = [r for r in search["knn"] if r["params"]["metric"] == metric]
        plt.plot([r["params"]["k"] for r in rows], [r["val_macro_f1"] for r in rows], marker="o", label=label)
    plt.xticks([r["params"]["k"] for r in rows])
    plt.xlabel("鄰居數 K")
    plt.ylabel("驗證集 Macro-F1")
    plt.title("KNN：不同 K 值的驗證表現")
    plt.legend()
    save_figure(plt, "knnKCurve.png")

    plt.figure(figsize=(9, 6))
    for kernel, gamma, label in (("linear", None, "線性"), ("rbf", "scale", "RBF，gamma=scale"),
                                 ("rbf", 0.001, "RBF，gamma=0.001")):
        rows = [r for r in search["svm"] if r["params"]["kernel"] == kernel and r["params"].get("gamma") == gamma]
        plt.plot([r["params"]["C"] for r in rows], [r["val_macro_f1"] for r in rows], marker="o", label=label)
    plt.xscale("log")
    plt.xticks([0.1, 1, 10], ["0.1", "1", "10"])  # 預設的 10⁻¹ 在中文字型缺負號
    plt.xlabel("C（對數刻度）")
    plt.ylabel("驗證集 Macro-F1")
    plt.title("SVM：不同 C 值的驗證表現")
    plt.legend()
    save_figure(plt, "svmCCurve.png")

    plt.figure(figsize=(9, 6))
    for name in ("SVM", "KNN"):
        rows = [p for p in points if p["model"] == name]
        x = [p["per_class"] for p in rows]
        plt.plot(x, [p["val_macro_f1_mean"] for p in rows], marker="o", label=name)
        plt.fill_between(x, [p["val_macro_f1_min"] for p in rows], [p["val_macro_f1_max"] for p in rows], alpha=0.2)
    plt.xticks(SIZES)
    plt.xlabel("每類訓練照片張數")
    plt.ylabel("驗證集 Macro-F1")
    plt.title("學習曲線：訓練照片越多，表現如何變化")
    plt.legend()
    save_figure(plt, "learningCurve.png")

    names = {c["class"]: c["name_zh"] for c in classes()}
    ticks = [names[c] for c in CLASSES]
    top = max(m.max() for m in matrices.values())
    figure, axes = plt.subplots(1, 2, figsize=(22, 10))
    for axis, (name, matrix) in zip(axes, matrices.items()):
        axis.imshow(matrix, cmap="Blues", vmin=0, vmax=top)
        axis.set_xticks(range(len(ticks)), ticks, rotation=45, ha="right")
        axis.set_yticks(range(len(ticks)), ticks)
        for i, j in zip(*np.nonzero(matrix)):
            axis.text(j, i, matrix[i, j], ha="center", va="center", fontsize=9,
                      color="white" if matrix[i, j] > top / 2 else "black")
        axis.set_xlabel("預測類別")
        axis.set_ylabel("實際類別")
        axis.set_title(f"{name}（測試集，每類 250 張）")
    figure.tight_layout()
    save_figure(plt, "confusionMatrixSvmKnn.png")

    plt.figure(figsize=(8, 7))
    for curve in curves:
        plt.plot(curve["false_accept_rate"], curve["true_accept_rate"],
                 label=f'{SCORE_NAMES.get(curve["score"], curve["score"])}  AUC {curve["test_auroc"]:.3f}')
        if curve["selected"]:
            point = curve["operating_point"]
            plt.plot(point["false_accept_rate"], point["true_accept_rate"], "ko", label="目前門檻")
    plt.plot([0, 1], [0, 1], color="gray", linestyle="--", label="亂猜")
    plt.xlabel("不認得的食物被放行的比率")
    plt.ylabel("認得的食物被放行的比率")
    plt.title("分辨「不認得的食物」的 ROC 曲線（測試集）")
    plt.legend(loc="lower right", title="AUC（ROC 曲線下面積）")
    save_figure(plt, "unknownRoc.png")


def main() -> None:
    start = time.perf_counter()
    reported = json.loads((RESULTS / "classification.json").read_text(encoding="utf-8"))
    models = {m["name"]: m for m in reported["models"]}
    best = {name: m["best_params"] for name, m in models.items()}
    X_test, y_test, _ = load("test", "")
    matrices = {}
    for name in ("SVM", "KNN"):
        predicted = joblib.load(DATA / f"model{name}.joblib").predict(X_test)
        check(f"{name} 測試 Accuracy", float(accuracy_score(y_test, predicted)), models[name]["test_accuracy"])
        matrices[name] = confusion_matrix(y_test, predicted, labels=range(len(CLASSES)))
    if not np.array_equal(matrices["SVM"], np.array(reported["confusion_matrix"]["matrix"])):
        sys.exit("SVM 混淆矩陣和報告不同，停止。")

    curves = roc_points(joblib.load(DATA / "trainState.joblib"), best)
    chosen = next(c for c in curves if c["selected"])
    expected = reported["unknown_rejection"]
    check("拒絕分數 AUROC", chosen["test_auroc"], expected["test_auroc"])
    check("正確拒絕率", 1 - chosen["operating_point"]["false_accept_rate"], expected["correct_reject_rate"])
    points = learning_curve(best)
    for name in ("SVM", "KNN"):
        last = next(p for p in points if p["model"] == name and p["per_class"] == SIZES[-1])
        check(f"{name} 用全部訓練資料的驗證 Macro-F1", last["val_macro_f1_mean"], models[name]["val_macro_f1"])

    knn = matrices["KNN"]
    pairs = sorted(((int(knn[i, j]), i, j) for i in range(len(CLASSES)) for j in range(len(CLASSES)) if i != j),
                   reverse=True)[:3]
    save_json(RESULTS / "modelCurves.json", {
        "environment": environment(), "random_state": SEED,
        "parameter_curves": {"evaluated_on": "驗證集", "knn": reported["search"]["knn"], "svm": reported["search"]["svm"]},
        "learning_curve": {"evaluated_on": "驗證集", "params": best, "points": points},
        "confusion_matrices": {"evaluated_on": "測試集", "labels": CLASSES, **matrices},
        "knn_top_confusions": [{"true": CLASSES[i], "predicted": CLASSES[j], "count": n} for n, i, j in pairs],
        "unknown_roc": {"evaluated_on": "測試集", "positive": "認得的食物", "curves": curves},
    })
    draw(reported, points, matrices, curves)
    print(f"完成，{time.perf_counter() - start:.0f} 秒")


if __name__ == "__main__":
    main()
