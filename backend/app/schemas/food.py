"""Pydantic schemas for food photo uploads, analyses, meals, and unified envelopes."""

from __future__ import annotations

from datetime import datetime
from typing import Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Result(BaseModel, Generic[T]):
    data: T
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class Problem(BaseModel):
    code: str
    message: str
    retryable: bool = False
    retry_after_seconds: int | None = None


class ErrorResult(BaseModel):
    error: Problem
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserInfo(BaseModel):
    user_id: str
    username: str
    display_name: str
    timezone: str = "Asia/Taipei"


class FoodUploadDeclareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_type: str = Field(min_length=3, max_length=80)
    size_bytes: int = Field(ge=1)
    filename: str | None = Field(default=None, max_length=160)


class SignedUploadInstruction(BaseModel):
    method: str
    upload_url: str
    headers: dict[str, str]
    expires_in_seconds: int


class FoodUploadDeclareResponse(BaseModel):
    image_ref: str
    expires_at: str
    upload: SignedUploadInstruction


class FoodAnalysisCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_ref: str = Field(min_length=4, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    run_inline: bool = Field(
        default=True,
        description="本機/展示模式可由背景任務自動執行；設為 false 可交由排程執行器領取。",
    )


class FoodAnalysisAcceptedResponse(BaseModel):
    analysis_id: str
    status: Literal["pending", "running", "completed", "failed"]
    status_url: str


class FoodAnalysisItemOut(BaseModel):
    id: str
    food_code: str | None = None
    name: str
    estimated_grams: float | None = None
    estimated_unit: str
    estimated_quantity: float | None = None
    corrected_grams: float | None = None
    corrected_unit: str
    corrected_quantity: float | None = None
    kcal: float | None = None
    protein_g: float | None = None
    carbs_g: float | None = None
    fat_g: float | None = None
    kcal_per_100g: float | None = None
    protein_per_100g: float | None = None
    carbs_per_100g: float | None = None
    fat_per_100g: float | None = None
    confidence: str
    nutrient_source: str
    nutrient_version: str
    is_missing_nutrition: bool


class NutritionTotals(BaseModel):
    total_kcal: float | None = None
    total_protein_g: float | None = None
    total_carbs_g: float | None = None
    total_fat_g: float | None = None
    has_missing_nutrients: bool


class FoodAnalysisDetail(BaseModel):
    analysis_id: str
    status: Literal["pending", "running", "completed", "failed"]
    image_ref: str
    image_deleted: bool
    provider: str
    model_version: str
    source: str
    is_demo: bool
    version: int
    attempt: int
    max_attempts: int
    can_retry: bool
    uncertainty_note: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    items: list[FoodAnalysisItemOut]
    totals: NutritionTotals
    created_at: str
    updated_at: str
    completed_at: str | None = None


class FoodItemCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=80)
    food_code: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    corrected_grams: float = Field(gt=0, le=10000, allow_inf_nan=False)
    corrected_unit: str = Field(default="g", min_length=1, max_length=16)
    corrected_quantity: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    # Optional explicit per-100g overrides when user fills in missing nutrition manually.
    kcal_per_100g: float | None = Field(default=None, ge=0, le=2000, allow_inf_nan=False)
    protein_per_100g: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    carbs_per_100g: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    fat_per_100g: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


class FoodAnalysisPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    items: list[FoodItemCorrection] = Field(min_length=1, max_length=30)


class ManualMealItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    food_code: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    confirmed_grams: float = Field(gt=0, le=10000, allow_inf_nan=False)
    confirmed_unit: str = Field(default="g", min_length=1, max_length=16)
    confirmed_quantity: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    kcal: float | None = Field(default=None, ge=0, le=20000, allow_inf_nan=False)
    protein_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    carbs_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    fat_g: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)


class CreateMealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    analysis_id: str | None = Field(default=None, max_length=80)
    eaten_at: datetime | None = None
    meal_type: Literal["breakfast", "lunch", "dinner", "snack", "meal"] = "meal"
    note: str | None = Field(default=None, max_length=300)
    manual_items: list[ManualMealItemInput] | None = Field(default=None, max_length=30)


class MealItemOut(BaseModel):
    id: str
    name: str
    confirmed_grams: float | None = None
    confirmed_unit: str
    confirmed_quantity: float | None = None
    kcal: float | None = None
    protein_g: float | None = None
    carbs_g: float | None = None
    fat_g: float | None = None
    is_missing_nutrition: bool
    nutrient_source: str
    nutrient_version: str


class MealOut(BaseModel):
    meal_id: str
    analysis_id: str | None = None
    eaten_at: str
    local_day: str
    meal_type: str
    note: str | None = None
    source: str
    totals: NutritionTotals
    items: list[MealItemOut]
    formula_metadata: dict
    nutrition_sync_status: str
    nutrition_sync_detail: str | None = None
    created_at: str


class MealListResponse(BaseModel):
    items: list[MealOut]
    next_cursor: int | None = None


class FoodReferenceItemOut(BaseModel):
    code: str
    name: str
    default_serving_g: float
    default_unit: str
    kcal_per_100g: float | None = None
    protein_per_100g: float | None = None
    carbs_per_100g: float | None = None
    fat_per_100g: float | None = None
    source_name: str
    source_version: str
