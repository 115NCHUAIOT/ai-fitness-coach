#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)/app/icon"
MODEL_DIR="${AVATAR_MUSETALK_MODEL_DIR:-$ROOT/.runtime/models/musetalk}"
PY="${AVATAR_PYTHON:-$HOME/.venvs/musetalk/bin/python}"
mkdir -p "$MODEL_DIR"
# Hugging Face Hub verifies repository object hashes when downloading.
"$PY" - "$MODEL_DIR" <<'PY'
import sys
from pathlib import Path
from huggingface_hub import hf_hub_download
root = Path(sys.argv[1])
for repo, target, files in [
    ('TMElyralab/MuseTalk', '', ['musetalkV15/musetalk.json', 'musetalkV15/unet.pth']),
    ('stabilityai/sd-vae-ft-mse', 'sd-vae', ['config.json', 'diffusion_pytorch_model.bin']),
    ('openai/whisper-tiny', 'whisper', ['config.json', 'pytorch_model.bin', 'preprocessor_config.json']),
    ('yzd-v/DWPose', 'dwpose', ['dw-ll_ucoco_384.pth']),
]:
    for name in files:
        path = Path(hf_hub_download(repo, name, local_dir=root / target))
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f'Empty download: {path}')
PY
mkdir -p "$MODEL_DIR/face-parse-bisent" "$MODEL_DIR/face-detection"
# The downloader additionally requires gdown; it is not an inference dependency.
"$PY" -m gdown 'https://drive.google.com/uc?id=154JgKpzCPW82qINcVieuPH3fZ2e0P812' -O "$MODEL_DIR/face-parse-bisent/79999_iter.pth"
curl -fL --retry 3 'https://download.pytorch.org/models/resnet18-5c106cde.pth' -o "$MODEL_DIR/face-parse-bisent/resnet18-5c106cde.pth"
curl -fL --retry 3 'https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth' -o "$MODEL_DIR/face-detection/s3fd-619a316812.pth"
"$PY" - "$MODEL_DIR" <<'PY'
import hashlib, sys
from pathlib import Path
root = Path(sys.argv[1])
for name, prefix in [('face-parse-bisent/resnet18-5c106cde.pth', '5c106cde'), ('face-detection/s3fd-619a316812.pth', '619a316812')]:
    digest = hashlib.sha256((root / name).read_bytes()).hexdigest()
    if not digest.startswith(prefix):
        raise SystemExit(f'SHA256 mismatch for {name}: {digest}')
if not (root / 'face-parse-bisent/79999_iter.pth').stat().st_size:
    raise SystemExit('Empty face parsing weight')
PY
