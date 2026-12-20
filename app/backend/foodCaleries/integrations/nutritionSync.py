"""Optional sync client to Shun-Sheng's nutrition module (PUT/DELETE /api/meals/{meal_id})."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

import httpx
from backend.nutrtion.nutritionCore.service import ConfirmedMeal, remove_confirmed_meal, sync_confirmed_meal


@dataclass(frozen=True)
class SyncOutcome:
    status: str  # not_configured | synced | skipped_missing_nutrients | failed
    detail: str | None = None


def _nutrition_config(user_id: str) -> tuple[str, str]:
    base_url = os.getenv("NUTRITION_API_BASE_URL", "").strip().rstrip("/")
    owner = os.getenv("NUTRITION_SYNC_USER_ID", "user-yunrou").strip()
    if user_id != owner:
        return base_url, ""
    token = os.getenv("NUTRITION_API_TOKEN", "").strip()
    return base_url, token


def _local_sync_enabled() -> bool:
    return os.getenv("NUTRITION_LOCAL_SYNC_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def _sync_local_meal(meal_id, local_day, total_kcal, total_protein_g, total_carbs_g, total_fat_g, user_id):
    if any(v is None for v in (total_kcal, total_protein_g, total_carbs_g, total_fat_g)):
        return SyncOutcome(
            status="skipped_missing_nutrients",
            detail="含有未補齊營養素之項目，暫不自動同步至每日總攝取量。",
        )
    try:
        sync_confirmed_meal(user_id, meal_id, ConfirmedMeal(
            day=date.fromisoformat(local_day),
            kcal=total_kcal,
            protein_g=total_protein_g,
            carbs_g=total_carbs_g,
            fat_g=total_fat_g,
        ))
        return SyncOutcome(status="synced", detail=None)
    except Exception as exc:
        return SyncOutcome(status="failed", detail=f"本機營養同步失敗：{type(exc).__name__}。")


def sync_meal_to_nutrition(
    meal_id: str,
    local_day: str,
    total_kcal: float | None,
    total_protein_g: float | None,
    total_carbs_g: float | None,
    total_fat_g: float | None,
    *,
    user_id: str,
) -> SyncOutcome:
    """Follows nutrition/INTEGRATION.md section 7: PUT /api/meals/{meal_id}."""
    base_url, token = _nutrition_config(user_id)
    if not base_url or not token:
        if _local_sync_enabled():
            return _sync_local_meal(
                meal_id, local_day, total_kcal, total_protein_g, total_carbs_g, total_fat_g, user_id
            )
        return SyncOutcome(status="not_configured", detail="此帳號尚未設定營養模組同步，僅保存於本機飲食模組。")

    if any(v is None for v in (total_kcal, total_protein_g, total_carbs_g, total_fat_g)):
        return SyncOutcome(
            status="skipped_missing_nutrients",
            detail="含有未補齊營養素之項目，暫不自動同步至每日總攝取量。",
        )

    payload = {
        "day": local_day,
        "kcal": float(total_kcal),
        "protein_g": float(total_protein_g),
        "carbs_g": float(total_carbs_g),
        "fat_g": float(total_fat_g),
    }
    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = httpx.put(f"{base_url}/api/meals/{meal_id}", json=payload, headers=headers, timeout=8)
        if resp.status_code in (200, 204):
            return SyncOutcome(status="synced", detail=None)
        return SyncOutcome(status="failed", detail=f"營養模組同步失敗（HTTP {resp.status_code}）。")
    except httpx.HTTPError as exc:
        return SyncOutcome(status="failed", detail=f"營養模組連線失敗：{type(exc).__name__}")


def delete_meal_from_nutrition(meal_id: str, *, user_id: str) -> SyncOutcome:
    """Follows nutrition/INTEGRATION.md section 8: DELETE /api/meals/{meal_id}."""
    base_url, token = _nutrition_config(user_id)
    if not base_url or not token:
        if _local_sync_enabled():
            try:
                remove_confirmed_meal(user_id, meal_id)
                return SyncOutcome(status="synced", detail=None)
            except Exception as exc:
                return SyncOutcome(status="failed", detail=f"本機營養刪除同步失敗：{type(exc).__name__}。")
        return SyncOutcome(status="not_configured", detail=None)

    headers = {"Authorization": f"Bearer {token}"}
    try:
        resp = httpx.delete(f"{base_url}/api/meals/{meal_id}", headers=headers, timeout=8)
        if resp.status_code in (200, 204):
            return SyncOutcome(status="synced", detail=None)
        return SyncOutcome(status="failed", detail=f"營養模組刪除同步失敗（HTTP {resp.status_code}）。")
    except httpx.HTTPError as exc:
        return SyncOutcome(status="failed", detail=f"營養模組連線失敗：{type(exc).__name__}")
