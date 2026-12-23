"""Image byte validation, decode limits, and EXIF stripping before vision inference."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from backend.foodCaleries.integrations.storage import MAX_IMAGE_BYTES

MAX_DIMENSION_PX = 8192
MAX_TOTAL_PIXELS = 40_000_000
TARGET_MAX_EDGE_PX = 1600

FORMAT_TO_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


class InvalidImageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SanitizedImage:
    content_type: str
    width_px: int
    height_px: int
    data: bytes


def validate_and_strip_exif(raw_bytes: bytes) -> SanitizedImage:
    """Verify actual image bytes, enforce decode dimensions, transpose orientation, and drop EXIF."""
    if not raw_bytes:
        raise InvalidImageError("EMPTY_IMAGE", "上傳的照片內容為空。")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise InvalidImageError("FILE_TOO_LARGE", "照片大小超過 10 MB 上限。")

    prev_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_TOTAL_PIXELS
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            if fmt not in FORMAT_TO_MIME:
                raise InvalidImageError(
                    "UNSUPPORTED_IMAGE_CONTENT",
                    "檔案實際內容並非有效的 JPEG、PNG 或 WebP 圖片。",
                )
            width, height = img.size
            if width <= 0 or height <= 0 or width > MAX_DIMENSION_PX or height > MAX_DIMENSION_PX:
                raise InvalidImageError(
                    "IMAGE_DIMENSIONS_OUT_OF_RANGE",
                    f"圖片尺寸不可超過 {MAX_DIMENSION_PX}x{MAX_DIMENSION_PX} 像素。",
                )
            img.load()
            clean = ImageOps.exif_transpose(img)
            if max(clean.size) > TARGET_MAX_EDGE_PX:
                clean.thumbnail((TARGET_MAX_EDGE_PX, TARGET_MAX_EDGE_PX), Image.Resampling.LANCZOS)

            if fmt == "JPEG" and clean.mode not in ("RGB", "L"):
                clean = clean.convert("RGB")

            out = io.BytesIO()
            save_kwargs = {"quality": 88} if fmt in ("JPEG", "WEBP") else {}
            # Re-encoding without exif=... strips GPS/camera EXIF metadata.
            clean.save(out, format=fmt, **save_kwargs)
            sanitized_bytes = out.getvalue()
            return SanitizedImage(
                content_type=FORMAT_TO_MIME[fmt],
                width_px=clean.size[0],
                height_px=clean.size[1],
                data=sanitized_bytes,
            )
    except InvalidImageError:
        raise
    except Image.DecompressionBombError as exc:
        raise InvalidImageError("IMAGE_TOO_LARGE_PIXELS", "圖片解析度過高，請縮小後再試。") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise InvalidImageError("CORRUPTED_IMAGE", "無法解碼圖片，請確認檔案未損壞。") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max
