"""演算法實驗共用的路徑、隨機種子、結果輸出與繪圖設定。"""
from __future__ import annotations

from datetime import datetime
import json
import platform
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "app" / "data" / "ml"
RESULTS = ROOT / "docs" / "algorithm" / "results"
FIGURES = ROOT / "docs" / "algorithm" / "figures"
SEED = 42
PACKAGES = ("torch", "torchvision", "numpy", "scipy", "scikit-learn", "pandas", "matplotlib", "joblib")


def package_versions() -> dict[str, str]:
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "未安裝"
    return versions


def environment() -> dict:
    return {"os": platform.platform(), "python": platform.python_version(), "packages": package_versions()}


def _plain(value):
    """numpy 型別轉成 JSON 可寫入的型別，浮點數保留四位小數。"""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if hasattr(value, "tolist"):
        return _plain(value.tolist())
    if isinstance(value, float):
        return round(value, 4)
    return value


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"generated_at": datetime.now().astimezone().isoformat(timespec="seconds"), **payload}
    path.write_text(json.dumps(_plain(body), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def plotting():
    """回傳已設定中文字型的 pyplot。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.sans-serif": ["Microsoft JhengHei", "PingFang TC", "Noto Sans CJK TC", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "figure.facecolor": "white",
        "savefig.dpi": 200,
    })
    return plt


def save_figure(plt, name: str) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.savefig(FIGURES / name, bbox_inches="tight", facecolor="white")
    plt.close("all")
