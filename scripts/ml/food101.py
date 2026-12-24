"""Food-101 的類別、切分與路徑。"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

from common import DATA, ROOT, SEED

sys.path.insert(0, str(ROOT / "app"))
from backend.foodCaleries.integrations.foodClassifier import classes  # noqa: E402

FOOD_ROOT = DATA / "food101" / "food-101"
FEATURES_DIR = DATA / "features"
CLASSES = [c["class"] for c in classes()]
VAL_PER_CLASS = 150
UNKNOWN_GROUP = 5


def official_split(name: str) -> dict[str, list[str]] | None:
    """讀取壓縮檔附的官方清單（meta/*.json 或 *.txt）；沒有則回傳 None。"""
    for base in (FOOD_ROOT / "meta", FOOD_ROOT):
        if (base / f"{name}.json").is_file():
            return json.loads((base / f"{name}.json").read_text(encoding="utf-8"))
        if (base / f"{name}.txt").is_file():
            grouped: dict[str, list[str]] = {}
            for line in (base / f"{name}.txt").read_text(encoding="utf-8").split():
                grouped.setdefault(line.split("/")[0], []).append(line)
            return grouped
    return None


def splits() -> tuple[dict[str, dict[str, list[str]]], bool]:
    """回傳 {split: {class: [相對路徑]}} 與是否為官方切分。

    train／val／test 是 15 類；unknown_val／unknown_test 是另外各 5 類。
    """
    train_all, test_all = official_split("train"), official_split("test")
    official = train_all is not None and test_all is not None
    all_classes = sorted(p.name for p in (FOOD_ROOT / "images").iterdir() if p.is_dir())
    if not official:
        train_all, test_all = {}, {}
        for name in all_classes:
            files = sorted(f"{name}/{p.stem}" for p in (FOOD_ROOT / "images" / name).glob("*.jpg"))
            random.Random(f"{SEED}-{name}").shuffle(files)
            train_all[name], test_all[name] = files[:750], files[750:1000]
    result: dict[str, dict[str, list[str]]] = {k: {} for k in ("train", "val", "test", "unknown_val", "unknown_test")}
    for name in CLASSES:
        files = sorted(train_all[name])
        random.Random(f"{SEED}-{name}").shuffle(files)
        result["val"][name], result["train"][name] = files[:VAL_PER_CLASS], files[VAL_PER_CLASS:]
        result["test"][name] = sorted(test_all[name])
    others = sorted(set(all_classes) - set(CLASSES))
    unknown = random.Random(SEED).sample(others, UNKNOWN_GROUP * 2)
    for name in unknown[:UNKNOWN_GROUP]:
        files = sorted(train_all[name])
        random.Random(f"{SEED}-{name}").shuffle(files)
        result["unknown_val"][name] = files[:VAL_PER_CLASS]
    for name in unknown[UNKNOWN_GROUP:]:
        result["unknown_test"][name] = sorted(test_all[name])
    return result, official


def image_path(relative: str) -> Path:
    return FOOD_ROOT / "images" / f"{relative}.jpg"
