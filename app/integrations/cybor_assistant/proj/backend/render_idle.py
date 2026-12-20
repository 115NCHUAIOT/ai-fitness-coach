#!/usr/bin/env python
"""用 LivePortrait（CUDA）產生「會眨眼、視線會移動」的待機循環影片。

**為什麼要合成**：LivePortrait 的生成器固定用 512×512 重繪整張臉，我們的立繪臉部有 ~800px，
被放大 3.5 倍後**整張臉會糊掉**（實測嘴巴帶清晰度 424 → 33）。所以這裡只取「會動的眼睛區」，
貼回**原始銳利的立繪**上（實測合成後嘴巴清晰度 419，幾乎等於原圖），再正+倒放拼成無縫循環。

流程：
    立繪 + 驅動影片(眼睛動作) → LivePortrait(CUDA) → 取眼睛動態遮罩（時間變異）→ 合成回原圖
    → ffmpeg 正+倒放 → 待機 mp4（8 秒、25fps）+ 同名 .json（{"fps": 25}）

用法：
    <liveportrait venv python> render_idle.py \
        --source proj/webUI/public/assets/avatars/xiaoqing.png \
        --driver /home/user/dev/liveportrait/assets/examples/driving/d14.mp4 \
        --out .../xiaoqing-idle.mp4 --repo /home/user/dev/liveportrait

成功時 stdout 印一行 JSON 摘要；失敗以非 0 結束（呼叫端會退回 ffmpeg 呼吸循環）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

CLIP_SECONDS = 4          # 取驅動影片前幾秒
FPS = 25
CRF = "18"
EYE_MOTION_STD = 6.0      # 逐像素時間標準差門檻（判定「這裡有在動」）
MASK_DILATE = 17
MASK_FEATHER = 7
UNSHARP_AMOUNT = 0.9      # 補償生成器天生的柔化


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 1800) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        raise RuntimeError(f"指令失敗（exit {proc.returncode}）：{' '.join(cmd[:4])} …\n{tail}")


def read_frames(video: Path, limit: int = 400) -> list[np.ndarray]:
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


def face_box(image_bgr: np.ndarray) -> tuple[int, int, int, int] | None:
    """用 OpenCV 內建的 Haar 分類器找臉框（只要夠準到框出眼睛帶即可）。"""
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5,
                                     minSize=(80, 80))
    if len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
    return int(x), int(y), int(x + w), int(y + h)


def eye_alpha(frames: list[np.ndarray], base: np.ndarray) -> tuple[np.ndarray, float]:
    """回傳眼睛動態遮罩（0~1）與覆蓋率。

    做法：對整段影片算逐像素時間標準差 → 只有會動的眼睛區會亮起來；
    再用臉框限制在眼睛帶，避免把頭髮或嘴巴的抖動算進去。
    """
    gray = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames])
    std = gray.std(axis=0)
    height, width = std.shape
    mask = np.zeros((height, width), np.uint8)
    box = face_box(base)
    if box is None:
        return mask.astype(np.float32), 0.0
    x1, y1, x2, y2 = box
    face_h = y2 - y1
    y0, y1r = max(0, y1 + int(face_h * 0.12)), min(height, y1 + int(face_h * 0.58))
    x0, x1r = max(0, x1 - int((x2 - x1) * 0.05)), min(width, x2 + int((x2 - x1) * 0.05))
    region = std[y0:y1r, x0:x1r] > EYE_MOTION_STD
    mask[y0:y1r, x0:x1r] = region.astype(np.uint8) * 255
    mask = cv2.dilate(mask, np.ones((MASK_DILATE, MASK_DILATE), np.uint8))
    alpha = cv2.GaussianBlur(mask, (0, 0), MASK_FEATHER).astype(np.float32) / 255.0
    return alpha, float((alpha > 0.02).mean())


def composite(base: np.ndarray, animated: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    blur = cv2.GaussianBlur(animated, (0, 0), 1.0)
    crisp = cv2.addWeighted(animated, 1 + UNSHARP_AMOUNT, blur, -UNSHARP_AMOUNT, 0)
    a = alpha[..., None]
    return (base * (1 - a) + crisp * a).astype(np.uint8)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="角色立繪")
    parser.add_argument("--driver", required=True, help="驅動影片（眨眼/視線）")
    parser.add_argument("--out", required=True, help="輸出待機 mp4")
    parser.add_argument("--repo", default=os.environ.get("AVATAR_LIVEPORTRAIT_REPO", ""))
    parser.add_argument("--meta", default="", help="輸出的 meta json（預設與 --out 同名）")
    parser.add_argument("--width", type=int, default=720)
    parser.add_argument("--seconds", type=float, default=CLIP_SECONDS)
    parser.add_argument("--driving-multiplier", type=float, default=0.9)
    parser.add_argument("--animation-region", default="eyes",
                        choices=["all", "exp", "pose", "lip", "eyes"])
    parser.add_argument("--no-composite", action="store_true",
                        help="不做眼睛合成（保留 LivePortrait 全臉輸出，僅供除錯比對）")
    args = parser.parse_args()

    repo = Path(args.repo).expanduser()
    inference = repo / "inference.py"
    source, driver, out = Path(args.source), Path(args.driver), Path(args.out)
    meta = Path(args.meta) if args.meta else out.with_suffix(".json")

    for path, label in ((inference, "LivePortrait inference.py"), (source, "source 立繪"),
                        (driver, "driving 影片")):
        if not path.is_file():
            print(f"[render_idle] 找不到 {label}：{path}", file=sys.stderr)
            return 2
    if shutil.which("ffmpeg") is None:
        print("[render_idle] 找不到 ffmpeg", file=sys.stderr)
        return 2

    started = time.perf_counter()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="liveportrait-idle-"))
    try:
        clip = work / "driver.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-i", str(driver), "-t", str(args.seconds),
             "-an", "-vf", f"fps={FPS}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)])

        result_dir = work / "out"
        result_dir.mkdir()
        # 官方 inference.py 需要以 repo 為工作目錄（會讀 configs/ 與 pretrained_weights/）
        run([sys.executable, "inference.py",
             "-s", str(source), "-d", str(clip), "-o", str(result_dir),
             "--flag_relative_motion",
             "--flag_do_crop", "--flag_pasteback", "--flag_stitching",
             "--flag_crop_driving_video",
             "--driving_multiplier", str(args.driving_multiplier),
             "--animation_region", args.animation_region], cwd=repo)

        produced = sorted(result_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
        if not produced:
            raise RuntimeError(f"LivePortrait 沒有輸出 mp4：{result_dir}")

        frames = read_frames(produced[-1])
        if not frames:
            raise RuntimeError(f"讀不到 LivePortrait 輸出影格：{produced[-1]}")
        height, width = frames[0].shape[:2]
        out_size = (args.width, int(round(args.width * height / width / 2)) * 2)
        base = cv2.resize(cv2.imread(str(source)), out_size)
        frames = [cv2.resize(f, out_size) for f in frames]

        coverage = 0.0
        if not args.no_composite:
            alpha, coverage = eye_alpha(frames, base)
            if coverage <= 0.001:
                print("[render_idle] 眼睛遮罩是空的（LivePortrait 沒產生眼睛動作？）",
                      file=sys.stderr)
            elif coverage > 0.30:
                print(f"[render_idle] 遮罩異常大（{coverage * 100:.1f}%），放棄合成改用原輸出",
                      file=sys.stderr)
                coverage = 0.0
            else:
                frames = [composite(base, f, alpha) for f in frames]

        seq = work / "seq"
        seq.mkdir()
        for index, frame in enumerate(frames):
            cv2.imwrite(str(seq / f"f{index:04d}.png"), frame)

        # 正放 + 倒放 → 無縫循環；yuv420p、faststart
        vf = (f"fps={FPS},scale={args.width}:-2,split[a][b];"
              f"[b]reverse[r];[a][r]concat=n=2:v=1:a=0[v]")
        tmp_out = out.with_suffix(".building.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-framerate", str(FPS),
             "-i", str(seq / "f%04d.png"), "-filter_complex", vf,
             "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", CRF,
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp_out)])
        tmp_out.replace(out)

        frames_out = int(subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)],
            capture_output=True, text=True).stdout.strip() or 0)
        meta.write_text(json.dumps({"fps": FPS}))
        print(json.dumps({"ok": True, "out": str(out), "frames": frames_out,
                          "seconds": round(frames_out / FPS, 2),
                          "eyeCoverage": round(coverage, 4),
                          "render_seconds": round(time.perf_counter() - started, 2)},
                         ensure_ascii=False))
        return 0
    except Exception as exc:                            # noqa: BLE001
        print(f"[render_idle] 失敗：{exc}", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
