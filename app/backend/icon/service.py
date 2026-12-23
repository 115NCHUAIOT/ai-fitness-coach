"""本機數位人服務（CUDA 版）。

架構沿用 qinsg/ai-girlfriend 的設計，但把 Apple MLX 換成 NVIDIA CUDA：
  - 待機畫面：角色立繪 → ffmpeg 產生無縫「呼吸」循環 mp4（持續播放，不中斷）
  - 口型：MuseTalk(CUDA 版，由 avatar/lipsyncCuda.py 提供) 接收 ~1 秒 24kHz PCM WAV
          → 只重繪下半臉 → 輸出帶聲音的短片
瀏覽器把短片疊在待機影片上連續播放；某段在播時，服務同時算下一段。

對外契約（與 ai-girlfriend 相同，前端 ui/avatar.js 直接可用）：
  GET  /health
  POST /warmup?character=xiaoqing
  GET  /idle/{character}                    → 可循環播放的靜音 mp4
  POST /lipsync?character=&start_frame=     → 帶聲音的短口型 mp4
       回應標頭 X-Avatar-{Render-Seconds,Start-Frame,Next-Frame,Frame-Count}
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.responses import Response
from starlette.background import BackgroundTask

from lipsyncPath import require_lipsync_module

APP_ROOT = Path(__file__).resolve().parents[2]
ICON_ROOT = APP_ROOT / "icon"
AVATAR_IMAGES = APP_ROOT / "webUI" / "icon" / "public" / "assets" / "avatars"
JOB_ROOT = Path(os.environ.get("AVATAR_JOB_DIR", ICON_ROOT / ".runtime" / "avatar-jobs"))
IDLE_DIR = Path(os.environ.get("AVATAR_IDLE_DIR", ICON_ROOT / ".runtime" / "avatar-idle"))
MAX_AUDIO_BYTES = int(os.environ.get("AVATAR_MAX_AUDIO_BYTES", str(4 * 1024 * 1024)))
IDLE_SECONDS = float(os.environ.get("AVATAR_IDLE_SECONDS", "8"))
IDLE_FPS = 25
IDLE_WIDTH = 720

# --- 待機動作的來源 ---------------------------------------------------
# 三個環境變數都設好且檔案齊全 → 用 LivePortrait 產生「會眨眼、視線會移動」的待機影片；
# 否則（預設）用下面的 ffmpeg 呼吸循環。LivePortrait 失敗會自動退回，服務不會因此掛掉。
LIVEPORTRAIT_PY = os.environ.get("AVATAR_LIVEPORTRAIT_PY", "")
LIVEPORTRAIT_REPO = os.environ.get("AVATAR_LIVEPORTRAIT_REPO", "")
IDLE_DRIVER = os.environ.get("AVATAR_IDLE_DRIVER", "")
RENDER_IDLE_SCRIPT = Path(__file__).with_name("renderIdle.py")


def _liveportrait_ready() -> bool:
    if not (LIVEPORTRAIT_PY and LIVEPORTRAIT_REPO and IDLE_DRIVER):
        return False
    return (Path(LIVEPORTRAIT_PY).is_file()
            and (Path(LIVEPORTRAIT_REPO) / "inference.py").is_file()
            and Path(IDLE_DRIVER).is_file()
            and RENDER_IDLE_SCRIPT.is_file())


def _render_idle_liveportrait(character: str, source: Path,
                              idle_path: Path, meta_path: Path) -> bool:
    """跑 renderIdle.py 產生有眨眼/視線的待機影片；成功回 True。"""
    cmd = [LIVEPORTRAIT_PY, str(RENDER_IDLE_SCRIPT),
           "--source", str(source), "--driver", IDLE_DRIVER,
           "--out", str(idle_path), "--meta", str(meta_path),
           "--repo", LIVEPORTRAIT_REPO, "--width", str(IDLE_WIDTH)]
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=int(os.environ.get("AVATAR_LIVEPORTRAIT_TIMEOUT", "1800")))
    except subprocess.TimeoutExpired:
        print(f"[idle] LivePortrait 逾時：{character}", flush=True)
        return False
    if proc.returncode != 0:
        print(f"[idle] LivePortrait 失敗（exit {proc.returncode}）："
              f"{(proc.stderr or '')[-800:]}", flush=True)
        return False
    print(f"[idle] {character} 待機影片（眨眼/視線）完成 "
          f"{proc.stdout.strip()[-260:]}｜共 {time.perf_counter() - started:.1f}s", flush=True)
    return idle_path.is_file() and meta_path.is_file()


PORTRAITS = {
    "xiaoqing": AVATAR_IMAGES / "xiaoqing.png",
    "xiaoye": AVATAR_IMAGES / "xiaoye.png",
    "xiaorou": AVATAR_IMAGES / "xiaorou.png",
    "zian": AVATAR_IMAGES / "zian.png",
    "bohan": AVATAR_IMAGES / "bohan.png",
    "chengyuan": AVATAR_IMAGES / "chengyuan.png",
}

app = FastAPI(title="CyborAssistant local avatar (CUDA)")
lipsync_pipeline = None
_lipsync_lock = threading.Lock()
_idle_cache: dict[str, tuple[Path, Path]] = {}
_idle_locks_guard = threading.Lock()
_idle_locks: dict[str, threading.Lock] = {}


def _image_size(path: Path) -> tuple[int, int]:
    """用 ffprobe 取圖片尺寸（避免為了讀尺寸而引入 cv2）。"""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v",
         "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    width, height = out.split(",")[:2]
    return int(width), int(height)


# --- 待機影片：立繪 → 無縫呼吸循環 ------------------------------------
def _ensure_idle(character: str) -> tuple[Path, Path]:
    source = PORTRAITS.get(character)
    if source is None or not source.is_file():
        raise HTTPException(status_code=404, detail=f"Unknown character: {character}")
    with _idle_locks_guard:
        character_lock = _idle_locks.setdefault(character, threading.Lock())
    with character_lock:
        return _ensure_idle_locked(character, source)


def _ensure_idle_locked(character: str, source: Path) -> tuple[Path, Path]:
    cached = _idle_cache.get(character)
    if cached and cached[0].is_file() and cached[1].is_file():
        return cached

    IDLE_DIR.mkdir(parents=True, exist_ok=True)
    idle_path = IDLE_DIR / f"{character}-idle.mp4"
    meta_path = IDLE_DIR / f"{character}-idle.json"
    if idle_path.is_file() and meta_path.is_file():
        _idle_cache[character] = (idle_path, meta_path)
        return idle_path, meta_path

    # 優先：LivePortrait（眨眼 + 視線游移）；失敗就往下走 ffmpeg 呼吸循環
    if _liveportrait_ready() and _render_idle_liveportrait(character, source, idle_path, meta_path):
        _idle_cache[character] = (idle_path, meta_path)
        return idle_path, meta_path

    try:
        src_width, src_height = _image_size(source)
    except Exception as exc:                        # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Cannot read portrait: {source}") from exc

    frames = int(IDLE_SECONDS * IDLE_FPS)
    out_height = int(IDLE_WIDTH * src_height / src_width) // 2 * 2
    # 餘弦呼吸（首尾同相位 → 無縫循環）+ 極輕微的垂直浮動，讓畫面看得出「活著」。
    # 純 CSS 做不到，這裡用 zoompan 的縮放與位移一起做掉（0 GPU 成本）。
    zoom = f"1.0+0.028*(1-cos(2*PI*on/{frames}))/2"
    ydrift = f"ih/2-(ih/zoom/2)+ih*0.005*(1-cos(2*PI*on/{frames}))/2"
    vf = (
        f"scale={IDLE_WIDTH}:{out_height},"
        f"zoompan=z='{zoom}':d={frames}:"
        f"x='iw/2-(iw/zoom/2)':y='{ydrift}':s={IDLE_WIDTH}x{out_height}:fps={IDLE_FPS},"
        "format=yuv420p"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(source),
         "-vf", vf, "-frames:v", str(frames),
         "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-movflags", "+faststart", str(idle_path)],
        check=True,
    )
    # 刻意不寫 faceBox：交由 lipsync 模組的 detect_face_box 決定（它的框法才符合
    # MuseTalk 的裁切慣例：向上擴額頭、下緣停在下巴）。先前自製的 1.6x 正方形框
    # 會框到胸口，導致重繪位置偏低。
    meta_path.write_text(json.dumps({"fps": IDLE_FPS}))
    _idle_cache[character] = (idle_path, meta_path)
    return idle_path, meta_path


# --- 顯存回收 ---------------------------------------------------------
def _free_cuda_cache() -> None:
    """把 PyTorch 快取配置器佔的顯存還給驅動程式。

    MuseTalk 的權重其實只有約 1.9 GiB，但 warmup 與渲染過程會讓快取膨脹到約 8.4 GiB，
    而且 PyTorch 不會主動歸還（實測空閒後仍佔 8.4 GiB）。這在同一張卡還要跑兩個語音助理
    時是致命的：顯存見底 → GPU 100% 空轉 → 口型渲染從 1 秒變成 47 秒甚至逾時。
    實測 empty_cache() 後降到約 2.4 GiB（省 ~5.9 GiB），渲染速度不受影響。
    """
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:                                   # noqa: BLE001
        pass


# --- 口型引擎（延遲載入，介面同 ai-girlfriend 的 MuseTalkLipSync） --------
def _load_lipsync():
    global lipsync_pipeline
    if lipsync_pipeline is not None:
        return lipsync_pipeline
    with _lipsync_lock:
        if lipsync_pipeline is not None:
            return lipsync_pipeline
        module_path = require_lipsync_module()
        spec = importlib.util.spec_from_file_location("lipsync_cuda", module_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        # 必須先註冊到 sys.modules，否則模組內的 @dataclass 解析型別時會找不到自己
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        engine_class = getattr(module, "LipSyncEngine", None) or module.MuseTalkLipSync
        lipsync_pipeline = engine_class(
            batch_size=int(os.environ.get("AVATAR_BATCH_SIZE", "16")))
    return lipsync_pipeline


def _render_chunk(character: str, audio: bytes, start_frame: int) -> tuple[bytes, int, int, float]:
    started = time.perf_counter()
    idle_path, meta_path = _ensure_idle(character)
    lip = _load_lipsync()
    JOB_ROOT.mkdir(parents=True, exist_ok=True)
    job_dir = Path(tempfile.mkdtemp(prefix=f"{character}-lip-", dir=JOB_ROOT))
    output = job_dir / "chunk.mp4"
    try:
        next_frame, frame_count = lip.render_chunk(
            character, idle_path, meta_path, audio, start_frame, output)
        data = output.read_bytes()
    finally:
        for child in job_dir.glob("*"):
            child.unlink(missing_ok=True)
        job_dir.rmdir()
        _free_cuda_cache()
    return data, next_frame, frame_count, time.perf_counter() - started


# --- 啟動預載 ---------------------------------------------------------
@app.on_event("startup")
async def _warmup_lipsync() -> None:
    """啟動時就把口型模型載好，並預處理每個角色的待機畫面。

    為什麼要預載：MuseTalk 是延遲載入的，第一次說話才載意味著「當下」要向 GPU 要 ~5GB；
    如果那時顯存已被其他模型（LM Studio、whisper、TTS）占滿，載入會失敗，之後每次請求都
    立刻 500（症狀：人像完全不會動嘴），必須重啟服務才會好。啟動時載入成功率高得多。
    """

    require_lipsync_module()

    def _run() -> None:
        try:
            lip = _load_lipsync()
        except Exception:                               # noqa: BLE001
            traceback.print_exc()
            return
        # The Wav2Lip adapter keeps one character's decoded frames in memory;
        # leave the UI's default character warm after the startup sweep.
        for character in sorted(PORTRAITS, key=lambda name: name == "xiaoqing"):
            try:
                idle_path, meta_path = _ensure_idle(character)
                lip.warmup(character, idle_path, meta_path)
                print(f"[warmup] {character} 口型預處理完成", flush=True)
            except Exception:                           # noqa: BLE001
                traceback.print_exc()
        _free_cuda_cache()
        print(f"[warmup] {getattr(lip, 'engine_name', 'MuseTalk')} 預載完成", flush=True)

    asyncio.create_task(asyncio.to_thread(_run))


# --- 端點 -------------------------------------------------------------
async def _read_audio_body(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_AUDIO_BYTES:
                raise HTTPException(status_code=413, detail="WAV body is too large")
        except ValueError:
            # The streamed byte count remains authoritative for malformed/missing headers.
            pass

    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="WAV body is too large")
        chunks.extend(chunk)
    return bytes(chunks)


@app.get("/health")
def health() -> dict:
    module_path = require_lipsync_module()
    engine_name = getattr(lipsync_pipeline, "engine_name", None) if lipsync_pipeline else None
    engine_name = engine_name or ("Wav2Lip" if module_path.name == "lipsyncWav2lip.py" else "MuseTalk")
    idle_name = "LivePortrait idle (eyes)" if _liveportrait_ready() else "ffmpeg idle loop"
    return {
        "status": "ready",
        "engine": f"{idle_name} + {engine_name} (lower face)",
        "profile": os.environ.get("AVATAR_PROFILE", "cuda"),
        "streamingChunks": True,
        "idleVideo": True,
        "museTalkLoaded": lipsync_pipeline is not None and engine_name == "MuseTalk",
        "characters": sorted(PORTRAITS),
        "lipsyncModule": str(module_path),
        "lipsyncModulePresent": True,
    }


@app.post("/warmup")
async def warmup(character: str = Query("xiaoqing")) -> dict:
    started = time.perf_counter()
    idle_path, meta_path = await asyncio.to_thread(_ensure_idle, character)
    lip = await asyncio.to_thread(_load_lipsync)
    await asyncio.to_thread(lip.warmup, character, idle_path, meta_path)
    module_path = require_lipsync_module()
    return {
        "status": "ready",
        "character": character,
        "idle": idle_path.name,
        "seconds": round(time.perf_counter() - started, 3),
    }


@app.get("/idle/{character}")
async def idle(character: str) -> FileResponse:
    try:
        idle_path, _meta = await asyncio.to_thread(_ensure_idle, character)
    except HTTPException:
        raise
    except Exception as exc:                       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Idle video failed: {exc}") from exc
    return FileResponse(idle_path, media_type="video/mp4", filename=f"{character}-idle.mp4")


@app.post("/lipsync")
async def lipsync(request: Request, character: str = Query("xiaoqing"),
                  start_frame: int = Query(0, ge=0)) -> Response:
    audio = await _read_audio_body(request)
    if not audio:
        raise HTTPException(status_code=400, detail="WAV body is empty")
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise HTTPException(status_code=415, detail="Expected a PCM WAV request body")
    try:
        data, next_frame, frame_count, seconds = await asyncio.to_thread(
            _render_chunk, character, audio, start_frame)
    except HTTPException:
        raise
    except Exception as exc:                       # noqa: BLE001
        # 完整 traceback 進日誌：這個錯誤以前只回 500 訊息，無法從日誌追原因
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Lip-sync failed: {exc}") from exc
    return Response(
        content=data,
        media_type="video/mp4",
        headers={
            "X-Avatar-Render-Seconds": f"{seconds:.3f}",
            "X-Avatar-Start-Frame": str(start_frame),
            "X-Avatar-Next-Frame": str(next_frame),
            "X-Avatar-Frame-Count": str(frame_count),
        },
    )
