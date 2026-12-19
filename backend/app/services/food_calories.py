"""Calorie & macronutrient calculation, TFDA lookup, and immutable snapshot helpers."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

FORMULA_METADATA = {
    "formula": "nutrient_value = round(per_100g_value * confirmed_grams / 100.0, 1)",
    "formula_source": "TFDA 食品營養成分資料庫標準每 100 公克可食部位基準量換算",
    "coefficients": {
        "protein_kcal_per_g": 4.0,
        "carbs_kcal_per_g": 4.0,
        "fat_kcal_per_g": 9.0,
        "source": "Atwater general factors (used only for sanity reference; stored values follow food table or explicit user input)",
    },
    "applicability": "僅供一般飲食與運動營養估算參考，照片估計非精確秤重，亦非醫療或臨床處方。",
}


def lookup_food_reference(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    needle = name.strip().lower()
    if not needle:
        return None
    rows = conn.execute("SELECT * FROM food_reference_items").fetchall()
    # Exact name match first
    for row in rows:
        if row["name"].strip().lower() == needle:
            return dict(row)
    # Alias exact match
    for row in rows:
        aliases = [a.strip().lower() for a in json.loads(row["aliases_json"])]
        if needle in aliases:
            return dict(row)
    # Partial substring match
    for row in rows:
        row_name = row["name"].strip().lower()
        if needle in row_name or row_name in needle:
            return dict(row)
    return None


def compute_item_nutrients(
    grams: float,
    kcal_per_100g: float | None,
    protein_per_100g: float | None,
    carbs_per_100g: float | None,
    fat_per_100g: float | None,
) -> dict[str, Any]:
    """Scale per-100g nutrients to grams. Missing values stay None (never replaced with 0)."""
    ratio = grams / 100.0

    def scale(val: float | None) -> float | None:
        if val is None:
            return None
        return round(float(val) * ratio, 1)

    kcal = scale(kcal_per_100g)
    protein = scale(protein_per_100g)
    carbs = scale(carbs_per_100g)
    fat = scale(fat_per_100g)
    missing = any(v is None for v in (kcal, protein, carbs, fat))
    return {
        "kcal": kcal,
        "protein_g": protein,
        "carbs_g": carbs,
        "fat_g": fat,
        "is_missing_nutrition": missing,
    }


def summarize_nutrients(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate nutrient totals across items, preserving missing-value flag."""
    keys = ("kcal", "protein_g", "carbs_g", "fat_g")
    totals: dict[str, float | None] = {}
    has_missing = False
    for key in keys:
        present = [float(it[key]) for it in items if it.get(key) is not None]
        if len(present) < len(items) or not items:
            has_missing = True
        totals[f"total_{key}"] = round(sum(present), 1) if present else None
    totals["has_missing_nutrients"] = has_missing
    return totals


def build_meal_item_snapshot(
    name: str,
    confirmed_grams: float | None,
    confirmed_unit: str,
    confirmed_quantity: float | None,
    kcal: float | None,
    protein_g: float | None,
    carbs_g: float | None,
    fat_g: float | None,
    nutrient_source: str,
    nutrient_version: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "confirmed_grams": confirmed_grams,
        "confirmed_unit": confirmed_unit,
        "confirmed_quantity": confirmed_quantity,
        "kcal": kcal,
        "protein_g": protein_g,
        "carbs_g": carbs_g,
        "fat_g": fat_g,
        "is_missing_nutrition": any(v is None for v in (kcal, protein_g, carbs_g, fat_g)),
        "nutrient_source": nutrient_source,
        "nutrient_version": nutrient_version,
        "formula_source": FORMULA_METADATA["formula_source"],
    }
