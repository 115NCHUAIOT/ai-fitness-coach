"""Resolve the external lip-sync engine without loading it."""
import os
from pathlib import Path


def require_lipsync_module() -> Path:
    configured = os.environ.get("AVATAR_LIPSYNC_MODULE")
    path = Path(configured).expanduser().resolve() if configured else Path(__file__).with_name("lipsync_cuda.py").resolve()
    if not path.is_file():
        raise RuntimeError(f"AVATAR_LIPSYNC_MODULE does not point to a file: {path}")
    return path
