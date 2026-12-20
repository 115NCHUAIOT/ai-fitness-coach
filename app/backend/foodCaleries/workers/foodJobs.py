"""Async food analysis job runner with lease, heartbeat, retry, and retention cleanup."""

from __future__ import annotations

import os
import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.foodCaleries.integrations.foodVision import VisionProviderError, analyze_food_image
from backend.foodCaleries.integrations.storage import StorageError, get_storage_adapter
from backend.foodCaleries.repositories.foodDb import (
    connect,
    settle_vision_budget,
    transaction,
    utc_iso,
    utc_now,
)
from backend.foodCaleries.services.foodCalories import compute_item_nutrients, lookup_food_reference
from backend.foodCaleries.services.foodImage import InvalidImageError, validate_and_strip_exif

DEFAULT_LEASE_SECONDS = 60


def claim_next_job(
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    target_analysis_id: str | None = None,
    db_file: Path | None = None,
) -> dict[str, Any] | None:
    """Atomically claim one pending or lease-expired running job."""
    now = utc_now()
    now_iso = utc_iso(now)
    lease_until = utc_iso(now + timedelta(seconds=lease_seconds))

    with connect(db_file) as conn, transaction(conn):
        if target_analysis_id:
            row = conn.execute(
                """
                SELECT * FROM food_analyses
                WHERE id = ?
                  AND (
                    status = 'pending'
                    OR (status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?)
                  )
                  AND attempt < max_attempts
                """,
                (target_analysis_id, now_iso),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM food_analyses
                WHERE (
                    status = 'pending'
                    OR (status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?)
                )
                  AND attempt < max_attempts
                ORDER BY created_at ASC
                LIMIT 1
                """,
                (now_iso,),
            ).fetchone()

        if not row:
            return None

        cur = conn.execute(
            """
            UPDATE food_analyses
            SET status = 'running',
                attempt = attempt + 1,
                lease_owner = ?,
                lease_expires_at = ?,
                heartbeat_at = ?,
                updated_at = ?
            WHERE id = ? AND status = ?
            """,
            (worker_id, lease_until, now_iso, now_iso, row["id"], row["status"]),
        )
        if cur.rowcount == 0:
            return None
        claimed = conn.execute("SELECT * FROM food_analyses WHERE id = ?", (row["id"],)).fetchone()
        return dict(claimed) if claimed else None


def heartbeat_job(
    analysis_id: str,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    db_file: Path | None = None,
) -> bool:
    now = utc_now()
    now_iso = utc_iso(now)
    lease_until = utc_iso(now + timedelta(seconds=lease_seconds))
    with connect(db_file) as conn, transaction(conn):
        cur = conn.execute(
            """
            UPDATE food_analyses
            SET heartbeat_at = ?, lease_expires_at = ?, updated_at = ?
            WHERE id = ? AND status = 'running' AND lease_owner = ?
            """,
            (now_iso, lease_until, now_iso, analysis_id, worker_id),
        )
        return cur.rowcount > 0


def _mark_failed(
    conn: sqlite3.Connection,
    analysis_id: str,
    worker_id: str,
    error_code: str,
    error_message: str,
) -> None:
    now_iso = utc_iso()
    row = conn.execute(
        "SELECT user_id, budget_day_taipei FROM food_analyses WHERE id = ?",
        (analysis_id,),
    ).fetchone()
    conn.execute(
        """
        UPDATE food_analyses
        SET status = 'failed',
            error_code = ?,
            error_message = ?,
            lease_owner = NULL,
            lease_expires_at = NULL,
            updated_at = ?
        WHERE id = ? AND lease_owner = ?
        """,
        (error_code, error_message, now_iso, analysis_id, worker_id),
    )
    if row and row["budget_day_taipei"]:
        settle_vision_budget(conn, row["user_id"], row["budget_day_taipei"])


def _persist_completed_analysis(
    conn: sqlite3.Connection,
    analysis_id: str,
    worker_id: str,
    upload_row: sqlite3.Row,
    width_px: int,
    height_px: int,
    sanitized_size: int,
    sanitized_mime: str,
    provider: str,
    model_version: str,
    source: str,
    is_demo: bool,
    uncertainty_note: str,
    resolved_items: list[dict[str, Any]],
) -> None:
    now_iso = utc_iso()
    conn.execute(
        """
        UPDATE food_uploads
        SET actual_content_type = ?, actual_size_bytes = ?, width_px = ?, height_px = ?, status = 'committed'
        WHERE image_ref = ?
        """,
        (sanitized_mime, sanitized_size, width_px, height_px, upload_row["image_ref"]),
    )
    conn.execute("DELETE FROM food_analysis_items WHERE analysis_id = ?", (analysis_id,))
    for idx, item in enumerate(resolved_items):
        conn.execute(
            """
            INSERT INTO food_analysis_items (
                id, analysis_id, food_code, name,
                estimated_grams, estimated_unit, estimated_quantity,
                corrected_grams, corrected_unit, corrected_quantity,
                kcal, protein_g, carbs_g, fat_g,
                kcal_per_100g, protein_per_100g, carbs_per_100g, fat_per_100g,
                confidence, nutrient_source, nutrient_version, is_missing_nutrition, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"fai_{uuid4().hex}",
                analysis_id,
                item["food_code"],
                item["name"],
                item["estimated_grams"],
                item["estimated_unit"],
                item["estimated_quantity"],
                item["estimated_grams"],
                item["estimated_unit"],
                item["estimated_quantity"],
                item["kcal"],
                item["protein_g"],
                item["carbs_g"],
                item["fat_g"],
                item["kcal_per_100g"],
                item["protein_per_100g"],
                item["carbs_per_100g"],
                item["fat_per_100g"],
                item["confidence"],
                item["nutrient_source"],
                item["nutrient_version"],
                1 if item["is_missing_nutrition"] else 0,
                idx,
            ),
        )
    conn.execute(
        """
        UPDATE food_analyses
        SET status = 'completed',
            provider = ?,
            model_version = ?,
            source = ?,
            is_demo = ?,
            uncertainty_note = ?,
            error_code = NULL,
            error_message = NULL,
            lease_owner = NULL,
            lease_expires_at = NULL,
            completed_at = ?,
            updated_at = ?
        WHERE id = ? AND lease_owner = ?
        """,
        (
            provider,
            model_version,
            source,
            1 if is_demo else 0,
            uncertainty_note,
            now_iso,
            now_iso,
            analysis_id,
            worker_id,
        ),
    )


def process_claimed_job(job: dict[str, Any], worker_id: str, db_file: Path | None = None) -> str:
    analysis_id = job["id"]
    storage = get_storage_adapter()

    with connect(db_file) as conn:
        latest = conn.execute("SELECT * FROM food_analyses WHERE id = ?", (analysis_id,)).fetchone()
        if not latest or latest["image_deleted"] == 1:
            with transaction(conn):
                _mark_failed(conn, analysis_id, worker_id, "IMAGE_DELETED", "原圖已刪除，取消本次辨識。")
            return "failed"
        upload_row = conn.execute(
            "SELECT * FROM food_uploads WHERE image_ref = ?", (latest["image_ref"],)
        ).fetchone()
        if not upload_row or upload_row["status"] == "deleted":
            with transaction(conn):
                _mark_failed(conn, analysis_id, worker_id, "IMAGE_NOT_FOUND", "找不到已上傳的圖片。")
            return "failed"

    try:
        raw_bytes = storage.read_bytes(upload_row["object_key"])
        sanitized = validate_and_strip_exif(raw_bytes)
        # Replace stored bytes with EXIF-stripped image so camera GPS metadata is not retained.
        storage.put_bytes(upload_row["object_key"], sanitized.data, sanitized.content_type)
        heartbeat_job(analysis_id, worker_id, db_file=db_file)

        vision = analyze_food_image(
            sanitized.data, sanitized.content_type, hint_seed=upload_row["image_ref"]
        )
    except (StorageError, InvalidImageError) as exc:
        with connect(db_file) as conn, transaction(conn):
            _mark_failed(conn, analysis_id, worker_id, exc.code, str(exc))
        return "failed"
    except VisionProviderError as exc:
        with connect(db_file) as conn, transaction(conn):
            _mark_failed(conn, analysis_id, worker_id, exc.code, str(exc))
        return "failed"
    except Exception:
        with connect(db_file) as conn, transaction(conn):
            _mark_failed(
                conn,
                analysis_id,
                worker_id,
                "WORKER_UNEXPECTED_ERROR",
                "食物辨識發生未預期錯誤，請稍後重試。",
            )
        return "failed"

    with connect(db_file) as conn, transaction(conn):
        fresh = conn.execute("SELECT * FROM food_analyses WHERE id = ?", (analysis_id,)).fetchone()
        if not fresh or fresh["lease_owner"] != worker_id or fresh["image_deleted"] == 1:
            return "aborted"

        resolved_items: list[dict[str, Any]] = []
        for cand in vision.items:
            ref = lookup_food_reference(conn, cand.name)
            if ref is not None:
                kcal_100 = ref["kcal_per_100g"]
                pro_100 = ref["protein_per_100g"]
                carb_100 = ref["carbs_per_100g"]
                fat_100 = ref["fat_per_100g"]
                food_code = ref["code"]
                nutrient_source = ref["source_name"]
                nutrient_version = ref["source_version"]
            else:
                kcal_100 = cand.kcal_per_100g
                pro_100 = cand.protein_per_100g
                carb_100 = cand.carbs_per_100g
                fat_100 = cand.fat_per_100g
                food_code = None
                nutrient_source = "模型估計（未對應標準食材表）" if kcal_100 is not None else "未查得資料"
                nutrient_version = vision.model_version if kcal_100 is not None else "missing"

            scaled = compute_item_nutrients(
                cand.estimated_grams, kcal_100, pro_100, carb_100, fat_100
            )
            resolved_items.append(
                {
                    "food_code": food_code,
                    "name": cand.name,
                    "estimated_grams": cand.estimated_grams,
                    "estimated_unit": cand.estimated_unit,
                    "estimated_quantity": cand.estimated_quantity,
                    "kcal_per_100g": kcal_100,
                    "protein_per_100g": pro_100,
                    "carbs_per_100g": carb_100,
                    "fat_per_100g": fat_100,
                    "confidence": cand.confidence,
                    "nutrient_source": nutrient_source,
                    "nutrient_version": nutrient_version,
                    **scaled,
                }
            )

        _persist_completed_analysis(
            conn=conn,
            analysis_id=analysis_id,
            worker_id=worker_id,
            upload_row=upload_row,
            width_px=sanitized.width_px,
            height_px=sanitized.height_px,
            sanitized_size=len(sanitized.data),
            sanitized_mime=sanitized.content_type,
            provider=vision.provider,
            model_version=vision.model_version,
            source=vision.source,
            is_demo=vision.is_demo,
            uncertainty_note=vision.uncertainty_note,
            resolved_items=resolved_items,
        )
        if fresh["budget_day_taipei"]:
            settle_vision_budget(conn, fresh["user_id"], fresh["budget_day_taipei"])
    return "completed"


def process_pending_jobs(
    batch_limit: int = 5,
    target_analysis_id: str | None = None,
    db_file: Path | None = None,
) -> dict[str, Any]:
    worker_id = f"worker_{uuid4().hex[:12]}"
    processed = 0
    completed = 0
    failed = 0
    for _ in range(batch_limit):
        job = claim_next_job(
            worker_id=worker_id,
            target_analysis_id=target_analysis_id if processed == 0 else None,
            db_file=db_file,
        )
        if not job:
            break
        processed += 1
        outcome = process_claimed_job(job, worker_id, db_file=db_file)
        if outcome == "completed":
            completed += 1
        elif outcome == "failed":
            failed += 1
        if target_analysis_id:
            break
    return {"processed": processed, "completed": completed, "failed": failed}


def cleanup_expired_images(batch_limit: int = 50, db_file: Path | None = None) -> dict[str, int]:
    """Delete expired photos and orphaned un-committed uploads while keeping meal snapshots."""
    now_iso = utc_iso()
    retention_days = int(os.getenv("IMAGE_RETENTION_DAYS", "7"))
    storage = get_storage_adapter()
    deleted_count = 0

    with connect(db_file) as conn:
        # 1. Expired uploads (retention window elapsed or orphan pending upload expired)
        rows = conn.execute(
            """
            SELECT u.image_ref, u.object_key
            FROM food_uploads u
            WHERE u.status != 'deleted'
              AND (
                u.expires_at < ?
                OR (u.status = 'pending' AND u.created_at < ?)
              )
              AND NOT EXISTS (
                SELECT 1 FROM food_analyses a
                WHERE a.image_ref = u.image_ref AND a.status = 'running'
              )
            LIMIT ?
            """,
            (
                now_iso,
                utc_iso(utc_now() - timedelta(hours=1)),
                batch_limit,
            ),
        ).fetchall()

        for row in rows:
            storage.delete_object(row["object_key"])
            with transaction(conn):
                conn.execute(
                    "UPDATE food_uploads SET status = 'deleted', deleted_at = ? WHERE image_ref = ?",
                    (now_iso, row["image_ref"]),
                )
                conn.execute(
                    "UPDATE food_analyses SET image_deleted = 1, updated_at = ? WHERE image_ref = ?",
                    (now_iso, row["image_ref"]),
                )
            deleted_count += 1

    return {"deleted_images": deleted_count, "retention_days": retention_days}
