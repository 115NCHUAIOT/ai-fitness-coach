"""Storage adapter for food photos (local directory in dev, Supabase private bucket in prod)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx

ALLOWED_IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB per design.md section 9.3
UPLOAD_URL_TTL_SECONDS = 600


class StorageError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def validate_declared_upload(content_type: str, size_bytes: int) -> str:
    normalized = content_type.split(";")[0].strip().lower()
    if normalized in ("image/heic", "image/heif"):
        raise StorageError(
            "UNSUPPORTED_HEIC",
            "目前尚未支援 HEIC/HEIF 格式，請先轉為 JPEG、PNG 或 WebP 後再上傳。",
            status_code=422,
        )
    if normalized not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise StorageError(
            "UNSUPPORTED_MEDIA_TYPE",
            "僅支援 JPEG、PNG 或 WebP 格式的照片。",
            status_code=422,
        )
    if size_bytes <= 0:
        raise StorageError("INVALID_FILE_SIZE", "檔案大小必須大於 0。", status_code=422)
    if size_bytes > MAX_IMAGE_BYTES:
        raise StorageError(
            "FILE_TOO_LARGE",
            "單張照片不可超過 10 MB。",
            status_code=413,
        )
    return normalized


class StorageAdapter(ABC):
    @abstractmethod
    def create_signed_upload(
        self, user_id: str, image_ref: str, object_key: str, content_type: str
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def read_bytes(self, object_key: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def exists(self, object_key: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def delete_object(self, object_key: str) -> None:
        raise NotImplementedError


def _signing_secret() -> bytes:
    return os.getenv("STORAGE_SIGNING_SECRET", "dev-local-storage-secret").encode("utf-8")


def sign_local_upload_token(image_ref: str, user_id: str, object_key: str, content_type: str) -> str:
    exp = int(time.time()) + UPLOAD_URL_TTL_SECONDS
    payload = json.dumps(
        {
            "image_ref": image_ref,
            "user_id": user_id,
            "object_key": object_key,
            "content_type": content_type,
            "exp": exp,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    sig = hmac.new(_signing_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    import base64

    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{b64}.{sig}"


def verify_local_upload_token(token: str) -> dict[str, Any]:
    import base64

    try:
        b64, sig = token.split(".", 1)
        padded = b64 + "=" * (-len(b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        expected_sig = hmac.new(_signing_secret(), payload_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("signature mismatch")
        data = json.loads(payload_bytes.decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            raise StorageError("UPLOAD_URL_EXPIRED", "上傳連結已過期，請重新取得。", status_code=403)
        return data
    except StorageError:
        raise
    except Exception as exc:
        raise StorageError("INVALID_UPLOAD_TOKEN", "無效的上傳憑證。", status_code=403) from exc


class LocalStorageAdapter(StorageAdapter):
    """Stores private uploaded photos inside DATA_DIR/food_uploads (ignored by git)."""

    def __init__(self, root_dir: Path | None = None):
        if root_dir is None:
            data_dir = os.getenv("DATA_DIR", "data").strip() or "data"
            root_dir = Path(__file__).resolve().parents[3] / data_dir / "food_uploads"
        self.root_dir = root_dir

    def _safe_path(self, object_key: str) -> Path:
        base = self.root_dir.resolve()
        target = (base / object_key).resolve()
        if target != base and base not in target.parents:
            raise StorageError("INVALID_OBJECT_KEY", "無效的檔案路徑。", status_code=400)
        return target

    def create_signed_upload(
        self, user_id: str, image_ref: str, object_key: str, content_type: str
    ) -> dict[str, Any]:
        token = sign_local_upload_token(image_ref, user_id, object_key, content_type)
        return {
            "method": "PUT",
            "upload_url": f"/api/v1/food/uploads/local/{token}",
            "headers": {"Content-Type": content_type},
            "expires_in_seconds": UPLOAD_URL_TTL_SECONDS,
        }

    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        if len(data) > MAX_IMAGE_BYTES:
            raise StorageError("FILE_TOO_LARGE", "單張照片不可超過 10 MB。", status_code=413)
        path = self._safe_path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def read_bytes(self, object_key: str) -> bytes:
        path = self._safe_path(object_key)
        if not path.is_file():
            raise StorageError("OBJECT_NOT_FOUND", "找不到對應的照片檔案。", status_code=404)
        return path.read_bytes()

    def exists(self, object_key: str) -> bool:
        return self._safe_path(object_key).is_file()

    def delete_object(self, object_key: str) -> None:
        path = self._safe_path(object_key)
        if path.is_file():
            path.unlink()


class SupabaseStorageAdapter(StorageAdapter):
    """Supabase Storage private bucket adapter using server key (never exposed to browser)."""

    def __init__(self, url: str, server_key: str, bucket: str):
        self.url = url.rstrip("/")
        self.server_key = server_key
        self.bucket = bucket

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.server_key}",
            "apikey": self.server_key,
        }

    def create_signed_upload(
        self, user_id: str, image_ref: str, object_key: str, content_type: str
    ) -> dict[str, Any]:
        encoded_key = quote(object_key, safe="/")
        resp = httpx.post(
            f"{self.url}/storage/v1/object/upload/sign/{self.bucket}/{encoded_key}",
            headers=self._headers(),
            timeout=10,
        )
        if resp.status_code >= 400:
            raise StorageError("STORAGE_SIGN_FAILED", "無法簽發雲端上傳連結。", status_code=503)
        body = resp.json()
        signed_path = body.get("url") or body.get("signedURL") or ""
        upload_url = signed_path if signed_path.startswith("http") else f"{self.url}/storage/v1{signed_path}"
        return {
            "method": "PUT",
            "upload_url": upload_url,
            "headers": {"Content-Type": content_type},
            "expires_in_seconds": UPLOAD_URL_TTL_SECONDS,
        }

    def put_bytes(self, object_key: str, data: bytes, content_type: str) -> None:
        encoded_key = quote(object_key, safe="/")
        resp = httpx.post(
            f"{self.url}/storage/v1/object/{self.bucket}/{encoded_key}",
            headers={**self._headers(), "Content-Type": content_type, "x-upsert": "true"},
            content=data,
            timeout=20,
        )
        if resp.status_code >= 400:
            raise StorageError("STORAGE_UPLOAD_FAILED", "照片寫入雲端失敗。", status_code=503)

    def read_bytes(self, object_key: str) -> bytes:
        encoded_key = quote(object_key, safe="/")
        resp = httpx.get(
            f"{self.url}/storage/v1/object/{self.bucket}/{encoded_key}",
            headers=self._headers(),
            timeout=20,
        )
        if resp.status_code == 404:
            raise StorageError("OBJECT_NOT_FOUND", "找不到對應的照片檔案。", status_code=404)
        if resp.status_code >= 400:
            raise StorageError("STORAGE_READ_FAILED", "無法讀取雲端照片。", status_code=503)
        return resp.content

    def exists(self, object_key: str) -> bool:
        encoded_key = quote(object_key, safe="/")
        resp = httpx.head(
            f"{self.url}/storage/v1/object/{self.bucket}/{encoded_key}",
            headers=self._headers(),
            timeout=10,
        )
        return resp.status_code == 200

    def delete_object(self, object_key: str) -> None:
        resp = httpx.delete(
            f"{self.url}/storage/v1/object/{self.bucket}",
            headers=self._headers(),
            json={"prefixes": [object_key]},
            timeout=10,
        )
        if resp.status_code >= 400 and resp.status_code != 404:
            raise StorageError("STORAGE_DELETE_FAILED", "刪除雲端照片失敗。", status_code=503)


def get_storage_adapter() -> StorageAdapter:
    backend = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    if backend == "supabase":
        url = os.getenv("SUPABASE_URL", "").strip()
        key = os.getenv("SUPABASE_SERVER_KEY", "").strip()
        bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "food-images").strip()
        if not url or not key:
            raise StorageError(
                "STORAGE_NOT_CONFIGURED",
                "Supabase 儲存設定不完整。",
                status_code=503,
            )
        return SupabaseStorageAdapter(url=url, server_key=key, bucket=bucket)
    return LocalStorageAdapter()


def generate_image_ref_and_key(user_id: str, content_type: str) -> tuple[str, str]:
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[content_type]
    image_ref = f"img_{uuid4().hex}"
    object_key = f"{user_id}/{image_ref}.{ext}"
    return image_ref, object_key
