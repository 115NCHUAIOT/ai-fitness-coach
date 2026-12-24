"""用 MobileNetV3-Large 把 Food-101 圖片轉成特徵，快取成 app/data/ml/features/*.npz。

先小量跑通：python scripts/ml/extractFeatures.py --limit 20
全部：      python scripts/ml/extractFeatures.py
"""
from __future__ import annotations

import argparse
import json
import time

import numpy as np
import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset

from food101 import CLASSES, FEATURES_DIR, image_path, splits
from backend.foodCaleries.integrations.foodClassifier import BACKBONE, load_extractor


class Images(Dataset):
    def __init__(self, paths, transform):
        self.paths, self.transform = paths, transform

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, index):
        with Image.open(image_path(self.paths[index])) as image:
            return self.transform(image.convert("RGB"))


def run(paths, device, batch_size):
    model, transform, device = load_extractor(device)
    outputs = []
    with torch.no_grad():
        for batch in DataLoader(Images(paths, transform), batch_size=batch_size, num_workers=4):
            outputs.append(model(batch.to(device)).cpu().numpy())
    return np.concatenate(outputs)


def run_with_fallback(paths):
    """GPU 記憶體不足就把批次減半，仍不行改用 CPU。"""
    attempts = [("cuda", 32), ("cuda", 16), ("cuda", 8)] if torch.cuda.is_available() else []
    for device, batch_size in [*attempts, ("cpu", 32)]:
        try:
            return run(paths, device, batch_size), device, batch_size
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
    raise RuntimeError("無法取得特徵")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="每類只取前 N 張（流程測試）")
    args = parser.parse_args()
    data, official = splits()
    FEATURES_DIR.mkdir(parents=True, exist_ok=True)
    suffix = f"_limit{args.limit}" if args.limit else ""
    info = {"backbone": BACKBONE, "official_split": official, "dtype": "float32", "splits": {}}
    for split, by_class in data.items():
        names = CLASSES if split in ("train", "val", "test") else sorted(by_class)
        paths = [p for name in names for p in by_class[name][: args.limit]]
        labels = [i for i, name in enumerate(names) for _ in by_class[name][: args.limit]]
        start = time.perf_counter()
        features, device, batch_size = run_with_fallback(paths)
        seconds = time.perf_counter() - start
        assert np.isfinite(features).all(), f"{split} 特徵含 NaN 或無限值"
        np.savez(FEATURES_DIR / f"{split}{suffix}.npz", X=features.astype(np.float32),
                 y=np.array(labels), paths=np.array(paths), classes=np.array(names))
        info["splits"][split] = {"images": len(paths), "classes": names}
        info.update({"device": device, "batch_size": batch_size})
        print(f"{split}: {len(paths)} 張, 維度 {features.shape[1]}, {seconds:.1f} 秒, {device} batch={batch_size}", flush=True)

    if not args.limit:
        info["single_image_ms"] = single_image_timing(np.load(FEATURES_DIR / "test.npz")["paths"])
        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
    (FEATURES_DIR / f"info{suffix}.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")


def single_image_timing(paths, count: int = 200) -> float:
    """實際使用是一次一張：量「讀圖、前處理、取特徵」的平均毫秒數（先暖機）。"""
    model, transform, device = load_extractor()
    chosen = [paths[i] for i in np.random.default_rng(42).choice(len(paths), count + 5, replace=False)]
    times = []
    with torch.no_grad():
        for path in chosen:
            start = time.perf_counter()
            with Image.open(image_path(str(path))) as image:
                tensor = transform(image.convert("RGB")).unsqueeze(0).to(device)
            model(tensor).cpu()
            times.append((time.perf_counter() - start) * 1000)
    return float(np.mean(times[5:]))


if __name__ == "__main__":
    main()
