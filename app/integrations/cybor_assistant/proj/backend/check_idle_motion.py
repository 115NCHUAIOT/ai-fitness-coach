#!/usr/bin/env python
"""檢查待機影片的動作品質（客觀量測，不靠肉眼）。

判準（物理上很明確）：
- **LivePortrait 只重繪眼睛區** → 大部分畫面（臉頰、嘴巴、頭髮、背景）逐帧應該幾乎不變。
- **ffmpeg 呼吸循環是整張圖縮放** → 所有像素都在動，沒有靜止區。
另外量：眼睛帶的動作強度 vs 嘴巴帶（眼睛動作應該明顯大於嘴巴），以及跳格率（重複帧）。

需要 cv2 與 numpy（用 musetalk venv 跑）：
    ~/.venvs/musetalk/bin/python check_idle_motion.py <idle.mp4> [<idle2.mp4> …]
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

from lipsync_path import require_lipsync_module

STATIC_STD = 2.0          # 逐像素時間標準差低於此值視為「靜止」


def _detect_face_box(image_bgr: np.ndarray) -> tuple[int, int, int, int]:
    spec = importlib.util.spec_from_file_location("lipsync_cuda", require_lipsync_module())
    module = importlib.util.module_from_spec(spec)
    sys.modules["lipsync_cuda"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.detect_face_box(image_bgr)


def frames_of(video: Path, limit: int = 150) -> list[np.ndarray]:
    with tempfile.TemporaryDirectory() as tmp:
        pattern = str(Path(tmp) / "f%04d.png")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video),
                        "-frames:v", str(limit), pattern], check=True)
        out = []
        for path in sorted(Path(tmp).glob("f*.png")):
            img = cv2.imread(str(path))
            if img is not None:
                out.append(img)
        return out


def report(video: Path, source: Path | None = None) -> None:
    frames = frames_of(video)
    if len(frames) < 5:
        print(f"{video.name}: frames 不足（{len(frames)}）")
        return
    height, width = frames[0].shape[:2]
    gray = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames])
    temporal_std = gray.std(axis=0)

    static_ratio = float((temporal_std < STATIC_STD).mean())

    def sharpness(img: np.ndarray, box: tuple[int, int, int, int], low: float, high: float) -> float:
        x1, y1, x2, y2 = box
        face_h = y2 - y1
        band = cv2.cvtColor(
            img[y1 + int(face_h * low):y1 + int(face_h * high), x1:x2],
            cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(band, cv2.CV_64F).var())

    try:
        box = _detect_face_box(frames[0])
        face_h = box[3] - box[1]
        # 這張立繪的眼睛大約在臉框高度的 45% 處（實測校正），帶太窄會只量到眉毛
        eye = temporal_std[box[1] + int(face_h * 0.32):box[1] + int(face_h * 0.58), box[0]:box[2]]
        mouth = temporal_std[box[1] + int(face_h * 0.68):box[1] + int(face_h * 0.95), box[0]:box[2]]
        mouth_sharp = sharpness(frames[len(frames) // 2], box, 0.60, 0.95)
        source_sharp = None
        if source is not None and source.is_file():
            ref = cv2.imread(str(source))
            ref = cv2.resize(ref, (width, height))
            source_sharp = sharpness(ref, _detect_face_box(ref), 0.60, 0.95)
    except Exception as exc:                            # noqa: BLE001
        print(f"  臉框偵測失敗（{exc}），改用畫面比例")
        eye = temporal_std[int(height * 0.35):int(height * 0.52), :]
        mouth = temporal_std[int(height * 0.72):int(height * 0.95), :]
        mouth_sharp = float(cv2.Laplacian(cv2.cvtColor(frames[0], cv2.COLOR_BGR2GRAY),
                                          cv2.CV_64F).var())
        source_sharp = None

    eye_std, mouth_std = float(np.mean(eye)), float(np.mean(mouth))
    diffs = np.abs(np.diff(gray, axis=0)).mean(axis=(1, 2))
    stutter = float((diffs < 0.05).mean())

    soft = source_sharp is not None and mouth_sharp < source_sharp * 0.5
    only_eyes = static_ratio > 0.50 and eye_std > max(mouth_std * 2.0, 1.5) and not soft
    print(f"{video.name}")
    print(f"  frames={len(frames)}  尺寸={width}x{height}")
    print(f"  靜止像素比例={static_ratio * 100:5.1f}%   （整張圖縮放 → 接近 0；只動眼睛 → 高）")
    print(f"  眼睛帶動作={eye_std:6.3f}  嘴巴帶動作={mouth_std:6.3f}  比值={eye_std / max(mouth_std, 1e-6):5.2f}")
    print(f"  嘴巴清晰度={mouth_sharp:7.1f}"
          + (f"  原始立繪={source_sharp:7.1f}  比值={mouth_sharp / source_sharp:4.2f}"
             + ("  ⚠️ 糊掉" if soft else "") if source_sharp else ""))
    print(f"  跳格率（相鄰帧完全相同）={stutter * 100:5.1f}%")
    verdict = ("✅ 只有眼睛在動（LivePortrait 式：眨眼/視線）" if only_eyes
               else "⚠️ 糊掉／不是只有眼睛在動" )
    print(f"  → {verdict}\n")


if __name__ == "__main__":
    args = sys.argv[1:]
    source_path = None
    if "--source" in args:
        index = args.index("--source")
        source_path = Path(args[index + 1])
        args = args[:index] + args[index + 2:]
    if not args:
        raise SystemExit(__doc__)
    for arg in args:
        report(Path(arg), source_path)
