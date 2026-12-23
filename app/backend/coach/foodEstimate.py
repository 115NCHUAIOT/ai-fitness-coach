"""Read-only food estimates using the existing local food reference."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.foodCaleries.repositories.foodDb import connect
from backend.foodCaleries.services.foodCalories import compute_item_nutrients

router = APIRouter(prefix='/api/v1/coach', tags=['資料助理'])


class EstimateRequest(BaseModel):
    food: str = Field(min_length=1, max_length=64)
    grams: float = Field(gt=0, le=10000, allow_inf_nan=False)


@router.post('/food-estimate')
def estimate_food(body: EstimateRequest) -> dict[str, Any]:
    name = body.food.strip().lower()
    with connect() as conn:
        rows = [dict(row) for row in conn.execute('SELECT * FROM food_reference_items ORDER BY code')]
    exact = [row for row in rows if row['name'].strip().lower() == name or
             name in [str(a).strip().lower() for a in json.loads(row['aliases_json'])]]
    candidates = exact or [row for row in rows if name in row['name'].strip().lower()]
    if len(candidates) != 1:
        return {'status': 'ambiguous' if candidates else 'not_found',
                'candidates': [row['name'] for row in candidates[:10]]}
    row = candidates[0]
    nutrients = compute_item_nutrients(body.grams, row['kcal_per_100g'], row['protein_per_100g'],
                                       row['carbs_per_100g'], row['fat_per_100g'])
    return {'status': 'ok', 'food': row['name'], 'grams': body.grams, 'nutrients': nutrients,
            'source': row['source_name'], 'source_version': row['source_version']}
