"""本機食物影像分類：MobileNetV3-Large 取特徵，再交給 scikit-learn 分類器。

torch、scikit-learn 與模型檔都在第一次使用時才載入；沒裝選用套件的環境仍可正常啟動。
"""
from __future__ import annotations

import io
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

ML_DIR = Path(__file__).resolve().parents[1] / "ml"
BACKBONE = "mobilenet_v3_large(IMAGENET1K_V2)"


class ClassifierUnavailable(Exception):
    """缺少套件或模型檔。"""


def classes() -> list[dict[str, Any]]:
    return json.loads((ML_DIR / "classes.json").read_text(encoding="utf-8"))


def model_path() -> Path:
    raw = os.getenv("FOOD_CLASSIFIER_MODEL", "").strip()
    return Path(raw) if raw else ML_DIR / "foodClassifier.joblib"


@lru_cache(maxsize=2)
def load_extractor(device: str | None = None):
    """回傳 (model, transform, device)。一律使用 float32；GTX 16 系列半精度可能算出 NaN。"""
    try:
        import torch
        from torchvision.models import MobileNet_V3_Large_Weights, mobilenet_v3_large
    except ImportError as exc:
        raise ClassifierUnavailable(
            "本機食物辨識需要選用套件，請執行 pip install -r config/requirements-ml.txt。"
        ) from exc
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    weights = MobileNet_V3_Large_Weights.IMAGENET1K_V2
    try:
        model = mobilenet_v3_large(weights=weights)
    except Exception as exc:
        raise ClassifierUnavailable("無法載入 MobileNetV3 預訓練權重，請確認網路後重試。") from exc
    # 拿掉整個分類層，輸出 960 維的池化特徵。
    model.classifier = torch.nn.Identity()
    return model.float().eval().to(device), weights.transforms(), device


def extract_one(image_bytes: bytes):
    import torch
    from PIL import Image

    model, transform, device = load_extractor()
    with Image.open(io.BytesIO(image_bytes)) as image:
        tensor = transform(image.convert("RGB")).unsqueeze(0).to(device)
    with torch.no_grad():
        features = model(tensor).cpu().numpy()
    import numpy as np

    if not np.isfinite(features).all():
        raise ClassifierUnavailable("特徵計算出現無效數值，請改用 CPU 執行。")
    return features


@lru_cache(maxsize=1)
def _load_bundle(path: str) -> dict[str, Any]:
    try:
        import joblib
        import sklearn  # noqa: F401
    except ImportError as exc:
        raise ClassifierUnavailable(
            "本機食物辨識需要選用套件，請執行 pip install -r config/requirements-ml.txt。"
        ) from exc
    if not Path(path).is_file():
        raise ClassifierUnavailable(
            "找不到食物分類模型檔，請依 docs/algorithm/report.md 的重現步驟建立。"
        )
    # joblib 檔是 pickle 格式，只載入本專案訓練腳本自己產生的檔案。
    return joblib.load(path)


def model_version() -> str:
    """不載入模型也能取得版本字串。"""
    info = ML_DIR / "modelInfo.json"
    if info.is_file():
        return json.loads(info.read_text(encoding="utf-8"))["model_version"]
    return "local-mobilenetv3-unknown"


def rejection_score(name: str, scorer, features) -> float:
    """分數越高代表越像已知類別。訓練腳本與上線推論共用。"""
    import numpy as np

    if name == "svm_probability" or name == "logreg_probability":
        return float(scorer.predict_proba(features).max())
    if name == "svm_decision_max":
        return float(scorer.decision_function(features).max())
    if name == "svm_decision_margin":
        top = np.sort(scorer.decision_function(features), axis=1)[0]
        return float(top[-1] - top[-2])
    if name == "knn_distance":
        distances, _ = scorer[-1].kneighbors(scorer[:-1].transform(features) if len(scorer) > 1 else features)
        return float(-distances.mean())
    raise ValueError(name)


def classify(image_bytes: bytes) -> dict[str, Any]:
    """回傳前三名、信心等級與模型版本。"""
    import numpy as np

    bundle = _load_bundle(str(model_path()))
    features = extract_one(image_bytes)
    classifier = bundle["classifier"]
    labels = bundle["labels"]
    best = int(classifier.predict(features)[0])
    if hasattr(classifier, "decision_function"):
        ranking = classifier.decision_function(features)[0]
    else:
        ranking = classifier.predict_proba(features)[0]
    others = [int(i) for i in np.argsort(ranking)[::-1] if int(i) != best]
    score = rejection_score(bundle["rejection_name"], bundle["rejection_scorer"], features)
    if score < bundle["threshold"]:
        confidence = "low"
    else:
        confidence = "high" if score >= bundle["high_threshold"] else "medium"
    return {
        "top": [labels[i] for i in (best, *others[:2])],
        "confidence": confidence,
        "model_version": bundle["model_version"],
    }
