"""Coach Tool Gateway implementation for food analysis & confirmed meal queries."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.foodCaleries.repositories.foodDb import connect, utc_iso
from backend.foodCaleries.services.foodCalories import summarize_nutrients

ANALYSIS_ID_RE = re.compile(r"^fa_[a-f0-9]{32}$")


class CoachToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def get_food_analysis_tool(
    analysis_id: str,
    auth_user_id: str,
    db_file: Path | None = None,
) -> dict[str, Any]:
    """
    Tool `get_food_analysis` for FitnessCoachAgent.
    Strictly uses server-verified `auth_user_id`; never accepts another user_id.
    """
    if not auth_user_id:
        raise CoachToolError("UNAUTHORIZED", "缺少已驗證的使用者身分。")
    if not ANALYSIS_ID_RE.match(analysis_id):
        raise CoachToolError("INVALID_ANALYSIS_ID", "analysis_id 格式無效。")

    with connect(db_file) as conn:
        row = conn.execute(
            "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, auth_user_id),
        ).fetchone()
        if not row:
            raise CoachToolError("ANALYSIS_NOT_FOUND", "找不到屬於您的食物分析紀錄。")

        item_rows = conn.execute(
            "SELECT * FROM food_analysis_items WHERE analysis_id = ? ORDER BY sort_order ASC",
            (analysis_id,),
        ).fetchall()

    items_out = []
    raw_dicts = []
    for r in item_rows:
        d = dict(r)
        raw_dicts.append(d)
        items_out.append(
            {
                "name": d["name"],
                "grams": d["corrected_grams"] or d["estimated_grams"],
                "unit": d["corrected_unit"] or d["estimated_unit"],
                "kcal": d["kcal"],
                "protein_g": d["protein_g"],
                "carbs_g": d["carbs_g"],
                "fat_g": d["fat_g"],
                "is_missing_nutrition": bool(d["is_missing_nutrition"]),
                "nutrient_source": d["nutrient_source"],
            }
        )

    return {
        "analysis_id": row["id"],
        "status": row["status"],
        "source": row["source"],
        "is_demo": bool(row["is_demo"]),
        "uncertainty_note": row["uncertainty_note"],
        "retrieved_at": utc_iso(),
        "items": items_out,
        "totals": summarize_nutrients(raw_dicts),
    }
