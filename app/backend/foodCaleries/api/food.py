"""REST endpoints for food photo upload, async calorie analysis, meals, and internal jobs."""

from __future__ import annotations

import hmac
import json
import os
from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from backend.foodCaleries.integrations.nutritionSync import delete_meal_from_nutrition, sync_meal_to_nutrition
from backend.foodCaleries.integrations.storage import (
    MAX_IMAGE_BYTES,
    LocalStorageAdapter,
    StorageError,
    generate_image_ref_and_key,
    get_storage_adapter,
    validate_declared_upload,
    verify_local_upload_token,
)
from backend.foodCaleries.repositories.foodDb import (
    BudgetExceededError,
    IdempotencyConflictError,
    connect,
    get_idempotent_response,
    parse_utc,
    request_digest,
    reserve_vision_budget,
    save_idempotent_response,
    transaction,
    utc_iso,
    utc_now,
)
from backend.foodCaleries.schemas.food import (
    CreateMealRequest,
    ErrorResult,
    FoodAnalysisAcceptedResponse,
    FoodAnalysisCreateRequest,
    FoodAnalysisDetail,
    FoodAnalysisItemOut,
    FoodAnalysisPatchRequest,
    FoodReferenceItemOut,
    FoodUploadDeclareRequest,
    FoodUploadDeclareResponse,
    MealItemOut,
    MealListResponse,
    MealOut,
    NutritionTotals,
    Problem,
    Result,
    SignedUploadInstruction,
    UserInfo,
)
from backend.foodCaleries.services.foodCalories import (
    FORMULA_METADATA,
    build_meal_item_snapshot,
    compute_item_nutrients,
    lookup_food_reference,
    summarize_nutrients,
)
from backend.foodCaleries.workers.foodJobs import cleanup_expired_images, process_pending_jobs
from backend.foodCaleries.api.foodAuth import AuthProblem, get_current_user


class FoodProblem(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        retryable: bool = False,
        retry_after_seconds: int | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class FoodRoute(APIRoute):
    """Wrap all food API errors in the project's ErrorResult envelope."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                prob = FoodProblem("VALIDATION_ERROR", "請檢查欄位格式、數值範圍或必填參數。", status_code=422)
            except HTTPException as exc:
                code = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT"}.get(
                    exc.status_code, "HTTP_ERROR"
                )
                prob = FoodProblem(code, str(exc.detail), status_code=exc.status_code)
            except AuthProblem as exc:
                prob = FoodProblem(exc.code, str(exc), status_code=exc.status_code)
            except StorageError as exc:
                prob = FoodProblem(exc.code, str(exc), status_code=exc.status_code)
            except IdempotencyConflictError as exc:
                prob = FoodProblem("IDEMPOTENCY_CONFLICT", str(exc), status_code=409)
            except BudgetExceededError as exc:
                prob = FoodProblem(
                    "VISION_QUOTA_EXCEEDED",
                    str(exc),
                    status_code=429,
                    retryable=True,
                    retry_after_seconds=exc.retry_after_seconds,
                )
            except FoodProblem as exc:
                prob = exc

            headers = {}
            if prob.retry_after_seconds is not None:
                headers["Retry-After"] = str(prob.retry_after_seconds)
            body = ErrorResult(
                error=Problem(
                    code=prob.code,
                    message=str(prob),
                    retryable=prob.retryable,
                    retry_after_seconds=prob.retry_after_seconds,
                )
            ).model_dump(exclude_none=True)
            return JSONResponse(body, status_code=prob.status_code, headers=headers)

        return handle


router = APIRouter(
    prefix="/api/v1",
    tags=["食物熱量辨識與飲食紀錄"],
    route_class=FoodRoute,
    responses={401: {"model": ErrorResult}, 409: {"model": ErrorResult}, 422: {"model": ErrorResult}},
)

internal_router = APIRouter(
    prefix="/api/internal",
    tags=["內部排程作業"],
    route_class=FoodRoute,
)


def _load_analysis_detail(conn, analysis_id: str, user_id: str) -> FoodAnalysisDetail:
    row = conn.execute(
        "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
        (analysis_id, user_id),
    ).fetchone()
    if not row:
        raise FoodProblem("ANALYSIS_NOT_FOUND", "找不到對應的食物分析紀錄。", status_code=404)

    item_rows = conn.execute(
        "SELECT * FROM food_analysis_items WHERE analysis_id = ? ORDER BY sort_order ASC",
        (analysis_id,),
    ).fetchall()
    items = [
        FoodAnalysisItemOut(
            id=r["id"],
            food_code=r["food_code"],
            name=r["name"],
            estimated_grams=r["estimated_grams"],
            estimated_unit=r["estimated_unit"],
            estimated_quantity=r["estimated_quantity"],
            corrected_grams=r["corrected_grams"],
            corrected_unit=r["corrected_unit"],
            corrected_quantity=r["corrected_quantity"],
            kcal=r["kcal"],
            protein_g=r["protein_g"],
            carbs_g=r["carbs_g"],
            fat_g=r["fat_g"],
            kcal_per_100g=r["kcal_per_100g"],
            protein_per_100g=r["protein_per_100g"],
            carbs_per_100g=r["carbs_per_100g"],
            fat_per_100g=r["fat_per_100g"],
            confidence=r["confidence"],
            nutrient_source=r["nutrient_source"],
            nutrient_version=r["nutrient_version"],
            is_missing_nutrition=bool(r["is_missing_nutrition"]),
        )
        for r in item_rows
    ]
    raw_dicts = [dict(r) for r in item_rows]
    totals = NutritionTotals(**summarize_nutrients(raw_dicts))
    can_retry = (
        row["status"] == "failed"
        and row["attempt"] < row["max_attempts"]
        and row["image_deleted"] == 0
    )
    return FoodAnalysisDetail(
        analysis_id=row["id"],
        status=row["status"],
        image_ref=row["image_ref"],
        image_deleted=bool(row["image_deleted"]),
        provider=row["provider"],
        model_version=row["model_version"],
        source=row["source"],
        is_demo=bool(row["is_demo"]),
        version=row["version"],
        attempt=row["attempt"],
        max_attempts=row["max_attempts"],
        can_retry=can_retry,
        uncertainty_note=row["uncertainty_note"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        items=items,
        totals=totals,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
    )


def _load_meal_out(conn, meal_row) -> MealOut:
    item_rows = conn.execute(
        "SELECT * FROM meal_items WHERE meal_id = ? ORDER BY sort_order ASC",
        (meal_row["id"],),
    ).fetchall()
    items: list[MealItemOut] = []
    for ir in item_rows:
        snap = json.loads(ir["nutrient_snapshot_json"])
        items.append(
            MealItemOut(
                id=ir["id"],
                name=ir["name"],
                confirmed_grams=ir["confirmed_grams"],
                confirmed_unit=ir["confirmed_unit"],
                confirmed_quantity=ir["confirmed_quantity"],
                kcal=snap.get("kcal"),
                protein_g=snap.get("protein_g"),
                carbs_g=snap.get("carbs_g"),
                fat_g=snap.get("fat_g"),
                is_missing_nutrition=bool(snap.get("is_missing_nutrition")),
                nutrient_source=snap.get("nutrient_source", "未知"),
                nutrient_version=snap.get("nutrient_version", "unknown"),
            )
        )
    return MealOut(
        meal_id=meal_row["id"],
        analysis_id=meal_row["analysis_id"],
        eaten_at=meal_row["eaten_at"],
        local_day=meal_row["local_day"],
        meal_type=meal_row["meal_type"],
        note=meal_row["note"],
        source=meal_row["source"],
        totals=NutritionTotals(
            total_kcal=meal_row["total_kcal"],
            total_protein_g=meal_row["total_protein_g"],
            total_carbs_g=meal_row["total_carbs_g"],
            total_fat_g=meal_row["total_fat_g"],
            has_missing_nutrients=bool(meal_row["has_missing_nutrients"]),
        ),
        items=items,
        formula_metadata=json.loads(meal_row["formula_snapshot_json"]),
        nutrition_sync_status=meal_row["nutrition_sync_status"],
        nutrition_sync_detail=meal_row["nutrition_sync_detail"],
        created_at=meal_row["created_at"],
    )


@router.get("/food/reference")
def search_food_reference(
    q: str = Query(default="", max_length=64),
    user: UserInfo = Depends(get_current_user),
) -> Result[list[FoodReferenceItemOut]]:
    del user
    needle = q.strip().lower()
    with connect() as conn:
        rows = conn.execute("SELECT * FROM food_reference_items ORDER BY code").fetchall()
    results = []
    for row in rows:
        if needle and needle not in row["name"].lower() and needle not in row["aliases_json"].lower():
            continue
        results.append(
            FoodReferenceItemOut(
                code=row["code"],
                name=row["name"],
                default_serving_g=row["default_serving_g"],
                default_unit=row["default_unit"],
                kcal_per_100g=row["kcal_per_100g"],
                protein_per_100g=row["protein_per_100g"],
                carbs_per_100g=row["carbs_per_100g"],
                fat_per_100g=row["fat_per_100g"],
                source_name=row["source_name"],
                source_version=row["source_version"],
            )
        )
    return Result(data=results)


@router.post("/food/uploads", status_code=201)
def declare_food_upload(
    body: FoodUploadDeclareRequest,
    user: UserInfo = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=128),
) -> JSONResponse:
    content_type = validate_declared_upload(body.content_type, body.size_bytes)
    req_hash = request_digest(body.model_dump(mode="json"))

    with connect() as conn, transaction(conn):
        if idempotency_key:
            cached = get_idempotent_response(conn, user.user_id, "food_upload_declare", idempotency_key, req_hash)
            if cached:
                return JSONResponse(cached[1], status_code=cached[0])

        image_ref, object_key = generate_image_ref_and_key(user.user_id, content_type)
        retention_days = int(os.getenv("IMAGE_RETENTION_DAYS", "7"))
        now = utc_now()
        expires_at = utc_iso(now + timedelta(days=retention_days))

        storage = get_storage_adapter()
        signed = storage.create_signed_upload(user.user_id, image_ref, object_key, content_type)

        conn.execute(
            """
            INSERT INTO food_uploads (
                image_ref, user_id, object_key, declared_content_type, declared_size_bytes,
                status, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (image_ref, user.user_id, object_key, content_type, body.size_bytes, expires_at, utc_iso(now)),
        )
        payload = Result(
            data=FoodUploadDeclareResponse(
                image_ref=image_ref,
                expires_at=expires_at,
                upload=SignedUploadInstruction(**signed),
            )
        ).model_dump()
        if idempotency_key:
            save_idempotent_response(conn, user.user_id, "food_upload_declare", idempotency_key, req_hash, 201, payload)
        return JSONResponse(payload, status_code=201)


@router.put("/food/uploads/local/{token}", status_code=204)
async def receive_local_signed_upload(token: str, request: Request) -> Response:
    """Local dev counterpart to Supabase signed Storage upload URL."""
    claims = verify_local_upload_token(token)
    storage = get_storage_adapter()
    if not isinstance(storage, LocalStorageAdapter):
        raise FoodProblem("INVALID_STORAGE_MODE", "目前未啟用本機直傳接收端。", status_code=400)

    raw_bytes = await request.body()
    if not raw_bytes:
        raise FoodProblem("EMPTY_UPLOAD", "上傳內容不可為空。", status_code=422)
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise FoodProblem("FILE_TOO_LARGE", "單張照片不可超過 10 MB。", status_code=413)

    req_ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if req_ct and req_ct != claims["content_type"]:
        raise FoodProblem("CONTENT_TYPE_MISMATCH", "上傳格式與宣告格式不一致。", status_code=422)

    with connect() as conn, transaction(conn):
        row = conn.execute(
            "SELECT * FROM food_uploads WHERE image_ref = ? AND user_id = ?",
            (claims["image_ref"], claims["user_id"]),
        ).fetchone()
        if not row or row["status"] == "deleted":
            raise FoodProblem("UPLOAD_NOT_FOUND", "找不到對應的上傳宣告。", status_code=404)
        storage.put_bytes(row["object_key"], raw_bytes, claims["content_type"])
        conn.execute(
            """
            UPDATE food_uploads
            SET status = 'uploaded', actual_size_bytes = ?, uploaded_at = ?
            WHERE image_ref = ?
            """,
            (len(raw_bytes), utc_iso(), claims["image_ref"]),
        )
    return Response(status_code=204)


@router.post("/food/analyses", status_code=202)
def create_food_analysis(
    body: FoodAnalysisCreateRequest,
    background_tasks: BackgroundTasks,
    user: UserInfo = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=128),
) -> JSONResponse:
    req_hash = request_digest(body.model_dump(mode="json"))
    with connect() as conn, transaction(conn):
        if idempotency_key:
            cached = get_idempotent_response(conn, user.user_id, "food_analysis_create", idempotency_key, req_hash)
            if cached:
                return JSONResponse(cached[1], status_code=cached[0])

        upload_row = conn.execute(
            "SELECT * FROM food_uploads WHERE image_ref = ? AND user_id = ?",
            (body.image_ref, user.user_id),
        ).fetchone()
        if not upload_row or upload_row["status"] == "deleted":
            raise FoodProblem("IMAGE_REF_NOT_FOUND", "找不到屬於您的已上傳圖片參照。", status_code=404)
        if upload_row["status"] == "pending":
            raise FoodProblem("IMAGE_NOT_UPLOADED", "照片尚未完成上傳至儲存空間。", status_code=409)

        storage = get_storage_adapter()
        if not storage.exists(upload_row["object_key"]):
            raise FoodProblem("OBJECT_MISSING", "儲存空間內找不到照片檔案，請重新上傳。", status_code=404)

        budget_day = reserve_vision_budget(conn, user.user_id)
        analysis_id = f"fa_{uuid4().hex}"
        now_iso = utc_iso()
        provider = os.getenv("FOOD_VISION_PROVIDER", "mock").strip().lower()
        api_key = os.getenv("FOOD_VISION_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY", "").strip()
        active_provider = "gemini" if (provider == "gemini" and api_key) else "mock"
        model_version = (
            os.getenv("FOOD_VISION_MODEL", "gemini-3.8-flash").strip()
            if active_provider == "gemini"
            else "mock-vision-v1"
        )

        conn.execute(
            """
            INSERT INTO food_analyses (
                id, user_id, status, image_ref, image_deleted, provider, model_version,
                source, is_demo, version, attempt, max_attempts, budget_day_taipei,
                created_at, updated_at
            ) VALUES (?, ?, 'pending', ?, 0, ?, ?, ?, ?, 1, 0, 3, ?, ?, ?)
            """,
            (
                analysis_id,
                user.user_id,
                body.image_ref,
                active_provider,
                model_version,
                "model_estimate" if active_provider == "gemini" else "fixture",
                0 if active_provider == "gemini" else 1,
                budget_day,
                now_iso,
                now_iso,
            ),
        )
        payload = Result(
            data=FoodAnalysisAcceptedResponse(
                analysis_id=analysis_id,
                status="pending",
                status_url=f"/api/v1/food/analyses/{analysis_id}",
            )
        ).model_dump()
        if idempotency_key:
            save_idempotent_response(conn, user.user_id, "food_analysis_create", idempotency_key, req_hash, 202, payload)

    if body.run_inline:
        background_tasks.add_task(process_pending_jobs, 1, analysis_id)
    return JSONResponse(payload, status_code=202)


@router.get("/food/analyses/{analysis_id}")
def get_food_analysis(
    analysis_id: str,
    user: UserInfo = Depends(get_current_user),
) -> Result[FoodAnalysisDetail]:
    with connect() as conn:
        return Result(data=_load_analysis_detail(conn, analysis_id, user.user_id))


@router.patch("/food/analyses/{analysis_id}")
def patch_food_analysis(
    analysis_id: str,
    body: FoodAnalysisPatchRequest,
    user: UserInfo = Depends(get_current_user),
) -> Result[FoodAnalysisDetail]:
    now_iso = utc_iso()
    with connect() as conn, transaction(conn):
        row = conn.execute(
            "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user.user_id),
        ).fetchone()
        if not row:
            raise FoodProblem("ANALYSIS_NOT_FOUND", "找不到對應的食物分析紀錄。", status_code=404)
        if row["status"] != "completed":
            raise FoodProblem("ANALYSIS_NOT_COMPLETED", "辨識尚未完成或失敗，無法修正內容。", status_code=409)
        if row["version"] != body.expected_version:
            raise FoodProblem(
                "VERSION_CONFLICT",
                f"分析版本已更新（目前版本 {row['version']}），請重新讀取後再修改。",
                status_code=409,
            )

        existing_items = {
            r["id"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM food_analysis_items WHERE analysis_id = ?", (analysis_id,)
            ).fetchall()
        }
        conn.execute("DELETE FROM food_analysis_items WHERE analysis_id = ?", (analysis_id,))

        for idx, patch in enumerate(body.items):
            prev = existing_items.get(patch.id) if patch.id else None
            ref = None
            if patch.food_code:
                ref_row = conn.execute(
                    "SELECT * FROM food_reference_items WHERE code = ?", (patch.food_code,)
                ).fetchone()
                ref = dict(ref_row) if ref_row else None
            elif not prev or prev["name"].strip().lower() != patch.name.strip().lower():
                ref = lookup_food_reference(conn, patch.name)

            # Priority: explicit manual per_100g > matched reference table > previous item per_100g
            if any(
                v is not None
                for v in (patch.kcal_per_100g, patch.protein_per_100g, patch.carbs_per_100g, patch.fat_per_100g)
            ):
                kcal_100 = patch.kcal_per_100g
                pro_100 = patch.protein_per_100g
                carb_100 = patch.carbs_per_100g
                fat_100 = patch.fat_per_100g
                food_code = patch.food_code or (ref["code"] if ref else None)
                nutrient_source = "使用者手動填寫營養基準"
                nutrient_version = "manual"
            elif ref is not None:
                kcal_100 = ref["kcal_per_100g"]
                pro_100 = ref["protein_per_100g"]
                carb_100 = ref["carbs_per_100g"]
                fat_100 = ref["fat_per_100g"]
                food_code = ref["code"]
                nutrient_source = ref["source_name"]
                nutrient_version = ref["source_version"]
            elif prev is not None:
                kcal_100 = prev["kcal_per_100g"]
                pro_100 = prev["protein_per_100g"]
                carb_100 = prev["carbs_per_100g"]
                fat_100 = prev["fat_per_100g"]
                food_code = prev["food_code"]
                nutrient_source = prev["nutrient_source"]
                nutrient_version = prev["nutrient_version"]
            else:
                kcal_100 = pro_100 = carb_100 = fat_100 = None
                food_code = None
                nutrient_source = "未查得資料"
                nutrient_version = "missing"

            scaled = compute_item_nutrients(patch.corrected_grams, kcal_100, pro_100, carb_100, fat_100)
            est_grams = prev["estimated_grams"] if prev else None
            est_unit = prev["estimated_unit"] if prev else patch.corrected_unit
            est_qty = prev["estimated_quantity"] if prev else None
            qty = patch.corrected_quantity or patch.corrected_grams
            conf = prev["confidence"] if prev else "high"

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
                    patch.id if (patch.id and patch.id in existing_items) else f"fai_{uuid4().hex}",
                    analysis_id,
                    food_code,
                    patch.name.strip(),
                    est_grams,
                    est_unit,
                    est_qty,
                    round(patch.corrected_grams, 1),
                    patch.corrected_unit,
                    round(qty, 2),
                    scaled["kcal"],
                    scaled["protein_g"],
                    scaled["carbs_g"],
                    scaled["fat_g"],
                    kcal_100,
                    pro_100,
                    carb_100,
                    fat_100,
                    conf,
                    nutrient_source,
                    nutrient_version,
                    1 if scaled["is_missing_nutrition"] else 0,
                    idx,
                ),
            )

        conn.execute(
            "UPDATE food_analyses SET version = version + 1, updated_at = ? WHERE id = ?",
            (now_iso, analysis_id),
        )
        detail = _load_analysis_detail(conn, analysis_id, user.user_id)
    return Result(data=detail)


@router.post("/food/analyses/{analysis_id}/retry", status_code=202)
def retry_food_analysis(
    analysis_id: str,
    background_tasks: BackgroundTasks,
    user: UserInfo = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=128),
) -> JSONResponse:
    req_hash = request_digest({"analysis_id": analysis_id})
    with connect() as conn, transaction(conn):
        if idempotency_key:
            cached = get_idempotent_response(conn, user.user_id, "food_analysis_retry", idempotency_key, req_hash)
            if cached:
                return JSONResponse(cached[1], status_code=cached[0])

        row = conn.execute(
            "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user.user_id),
        ).fetchone()
        if not row:
            raise FoodProblem("ANALYSIS_NOT_FOUND", "找不到對應的食物分析紀錄。", status_code=404)
        if row["status"] == "running":
            raise FoodProblem("JOB_ALREADY_RUNNING", "該辨識作業正在執行中，請勿重複重試。", status_code=409)
        if row["status"] == "completed":
            raise FoodProblem("JOB_ALREADY_COMPLETED", "該辨識作業已完成。", status_code=409)
        if row["image_deleted"] == 1:
            raise FoodProblem("IMAGE_DELETED", "原圖已刪除，無法重新辨識。", status_code=409)
        if row["attempt"] >= row["max_attempts"]:
            raise FoodProblem("MAX_ATTEMPTS_REACHED", "已達最大重試次數，請改用人工補登或重新上傳照片。", status_code=409)

        budget_day = reserve_vision_budget(conn, user.user_id)
        now_iso = utc_iso()
        conn.execute(
            """
            UPDATE food_analyses
            SET status = 'pending',
                error_code = NULL,
                error_message = NULL,
                budget_day_taipei = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (budget_day, now_iso, analysis_id),
        )
        payload = Result(
            data=FoodAnalysisAcceptedResponse(
                analysis_id=analysis_id,
                status="pending",
                status_url=f"/api/v1/food/analyses/{analysis_id}",
            )
        ).model_dump()
        if idempotency_key:
            save_idempotent_response(conn, user.user_id, "food_analysis_retry", idempotency_key, req_hash, 202, payload)

    background_tasks.add_task(process_pending_jobs, 1, analysis_id)
    return JSONResponse(payload, status_code=202)


@router.delete("/food/analyses/{analysis_id}/image", status_code=204)
def delete_food_analysis_image(
    analysis_id: str,
    user: UserInfo = Depends(get_current_user),
) -> Response:
    now_iso = utc_iso()
    with connect() as conn, transaction(conn):
        row = conn.execute(
            "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
            (analysis_id, user.user_id),
        ).fetchone()
        if not row:
            raise FoodProblem("ANALYSIS_NOT_FOUND", "找不到對應的食物分析紀錄。", status_code=404)
        if row["status"] == "running":
            raise FoodProblem(
                "JOB_RUNNING_CANCEL_FIRST",
                "辨識作業正在讀取圖片，請稍待數秒完成後再刪除原圖。",
                status_code=409,
                retryable=True,
            )
        upload_row = conn.execute(
            "SELECT * FROM food_uploads WHERE image_ref = ?", (row["image_ref"],)
        ).fetchone()
        if upload_row and upload_row["status"] != "deleted":
            storage = get_storage_adapter()
            storage.delete_object(upload_row["object_key"])
            conn.execute(
                "UPDATE food_uploads SET status = 'deleted', deleted_at = ? WHERE image_ref = ?",
                (now_iso, upload_row["image_ref"]),
            )
        conn.execute(
            "UPDATE food_analyses SET image_deleted = 1, updated_at = ? WHERE id = ?",
            (now_iso, analysis_id),
        )
    return Response(status_code=204)


@router.post("/meals", status_code=201)
def create_meal(
    body: CreateMealRequest,
    user: UserInfo = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=128),
) -> JSONResponse:
    if not body.analysis_id and not body.manual_items:
        raise FoodProblem("MEAL_ITEMS_REQUIRED", "請指定已完成的 analysis_id，或提供手動輸入的餐點項目。", status_code=422)

    req_hash = request_digest(body.model_dump(mode="json"))
    eaten_dt = body.eaten_at or utc_now()
    eaten_iso = utc_iso(eaten_dt)
    local_day = eaten_dt.astimezone(ZoneInfo(user.timezone)).date().isoformat()
    now_iso = utc_iso()

    with connect() as conn, transaction(conn):
        if idempotency_key:
            cached = get_idempotent_response(conn, user.user_id, "meal_create", idempotency_key, req_hash)
            if cached:
                return JSONResponse(cached[1], status_code=cached[0])

        snapshots: list[dict[str, Any]] = []
        source_kind = "manual"

        if body.analysis_id:
            arow = conn.execute(
                "SELECT * FROM food_analyses WHERE id = ? AND user_id = ?",
                (body.analysis_id, user.user_id),
            ).fetchone()
            if not arow:
                raise FoodProblem("ANALYSIS_NOT_FOUND", "找不到屬於您的食物分析紀錄。", status_code=404)
            if arow["status"] != "completed":
                raise FoodProblem("ANALYSIS_NOT_COMPLETED", "辨識尚未完成，不能保存為飲食紀錄。", status_code=409)
            item_rows = conn.execute(
                "SELECT * FROM food_analysis_items WHERE analysis_id = ? ORDER BY sort_order ASC",
                (body.analysis_id,),
            ).fetchall()
            if not item_rows:
                raise FoodProblem("ANALYSIS_EMPTY", "沒有可保存的食物品項，請先補充項目。", status_code=422)
            source_kind = "model_estimate" if not body.manual_items else "mixed"
            for r in item_rows:
                snapshots.append(
                    build_meal_item_snapshot(
                        name=r["name"],
                        confirmed_grams=r["corrected_grams"] or r["estimated_grams"],
                        confirmed_unit=r["corrected_unit"] or r["estimated_unit"],
                        confirmed_quantity=r["corrected_quantity"] or r["estimated_quantity"],
                        kcal=r["kcal"],
                        protein_g=r["protein_g"],
                        carbs_g=r["carbs_g"],
                        fat_g=r["fat_g"],
                        nutrient_source=r["nutrient_source"],
                        nutrient_version=r["nutrient_version"],
                    )
                )

        if body.manual_items:
            for m in body.manual_items:
                ref = None
                if m.food_code:
                    rrow = conn.execute(
                        "SELECT * FROM food_reference_items WHERE code = ?", (m.food_code,)
                    ).fetchone()
                    ref = dict(rrow) if rrow else None
                elif m.kcal is None and m.protein_g is None and m.carbs_g is None and m.fat_g is None:
                    ref = lookup_food_reference(conn, m.name)

                if any(v is not None for v in (m.kcal, m.protein_g, m.carbs_g, m.fat_g)):
                    kcal, pro, carb, fat = m.kcal, m.protein_g, m.carbs_g, m.fat_g
                    nsource, nver = "使用者手動輸入", "manual"
                elif ref is not None:
                    scaled = compute_item_nutrients(
                        m.confirmed_grams,
                        ref["kcal_per_100g"],
                        ref["protein_per_100g"],
                        ref["carbs_per_100g"],
                        ref["fat_per_100g"],
                    )
                    kcal, pro, carb, fat = scaled["kcal"], scaled["protein_g"], scaled["carbs_g"], scaled["fat_g"]
                    nsource, nver = ref["source_name"], ref["source_version"]
                else:
                    kcal = pro = carb = fat = None
                    nsource, nver = "未查得資料", "missing"

                snapshots.append(
                    build_meal_item_snapshot(
                        name=m.name.strip(),
                        confirmed_grams=round(m.confirmed_grams, 1),
                        confirmed_unit=m.confirmed_unit,
                        confirmed_quantity=m.confirmed_quantity or round(m.confirmed_grams, 1),
                        kcal=kcal,
                        protein_g=pro,
                        carbs_g=carb,
                        fat_g=fat,
                        nutrient_source=nsource,
                        nutrient_version=nver,
                    )
                )

        totals = summarize_nutrients(snapshots)
        meal_id = f"meal_{uuid4().hex}"
        conn.execute(
            """
            INSERT INTO meals (
                id, user_id, analysis_id, eaten_at, local_day, meal_type, note, source,
                total_kcal, total_protein_g, total_carbs_g, total_fat_g,
                has_missing_nutrients, formula_snapshot_json,
                nutrition_sync_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                meal_id,
                user.user_id,
                body.analysis_id,
                eaten_iso,
                local_day,
                body.meal_type,
                body.note,
                source_kind,
                totals["total_kcal"],
                totals["total_protein_g"],
                totals["total_carbs_g"],
                totals["total_fat_g"],
                1 if totals["has_missing_nutrients"] else 0,
                json.dumps(FORMULA_METADATA, ensure_ascii=False),
                now_iso,
                now_iso,
            ),
        )
        for idx, snap in enumerate(snapshots):
            conn.execute(
                """
                INSERT INTO meal_items (
                    id, meal_id, name, confirmed_grams, confirmed_unit, confirmed_quantity,
                    nutrient_snapshot_json, sort_order
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"mi_{uuid4().hex}",
                    meal_id,
                    snap["name"],
                    snap["confirmed_grams"],
                    snap["confirmed_unit"],
                    snap["confirmed_quantity"],
                    json.dumps(snap, ensure_ascii=False),
                    idx,
                ),
            )

    # Sync outside write transaction so external network latency never locks SQLite.
    sync_result = sync_meal_to_nutrition(
        meal_id=meal_id,
        user_id=user.user_id,
        local_day=local_day,
        total_kcal=totals["total_kcal"],
        total_protein_g=totals["total_protein_g"],
        total_carbs_g=totals["total_carbs_g"],
        total_fat_g=totals["total_fat_g"],
    )
    with connect() as conn, transaction(conn):
        conn.execute(
            """
            UPDATE meals
            SET nutrition_sync_status = ?, nutrition_sync_detail = ?, updated_at = ?
            WHERE id = ?
            """,
            (sync_result.status, sync_result.detail, utc_iso(), meal_id),
        )
        meal_row = conn.execute("SELECT * FROM meals WHERE id = ?", (meal_id,)).fetchone()
        payload = Result(data=_load_meal_out(conn, meal_row)).model_dump()
        if idempotency_key:
            save_idempotent_response(conn, user.user_id, "meal_create", idempotency_key, req_hash, 201, payload)
    return JSONResponse(payload, status_code=201)


@router.get("/meals")
def list_meals(
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    from_date: datetime | None = Query(default=None, alias="from"),
    to_date: datetime | None = Query(default=None, alias="to"),
    user: UserInfo = Depends(get_current_user),
) -> Result[MealListResponse]:
    clauses = ["user_id = ?"]
    params: list[Any] = [user.user_id]
    if from_date:
        clauses.append("eaten_at >= ?")
        params.append(utc_iso(from_date))
    if to_date:
        clauses.append("eaten_at <= ?")
        params.append(utc_iso(to_date))
    where_sql = " AND ".join(clauses)

    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM meals
            WHERE {where_sql}
            ORDER BY eaten_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit + 1, cursor),
        ).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        items = [_load_meal_out(conn, r) for r in page_rows]
    return Result(
        data=MealListResponse(
            items=items,
            next_cursor=(cursor + limit) if has_more else None,
        )
    )


@router.get("/meals/{meal_id}")
def get_meal(
    meal_id: str,
    user: UserInfo = Depends(get_current_user),
) -> Result[MealOut]:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM meals WHERE id = ? AND user_id = ?",
            (meal_id, user.user_id),
        ).fetchone()
        if not row:
            raise FoodProblem("MEAL_NOT_FOUND", "找不到對應的飲食紀錄。", status_code=404)
        return Result(data=_load_meal_out(conn, row))


@router.delete("/meals/{meal_id}", status_code=204)
def delete_meal(
    meal_id: str,
    user: UserInfo = Depends(get_current_user),
) -> Response:
    with connect() as conn, transaction(conn):
        row = conn.execute(
            "SELECT id FROM meals WHERE id = ? AND user_id = ?",
            (meal_id, user.user_id),
        ).fetchone()
        if not row:
            raise FoodProblem("MEAL_NOT_FOUND", "找不到對應的飲食紀錄。", status_code=404)
        conn.execute("DELETE FROM meals WHERE id = ? AND user_id = ?", (meal_id, user.user_id))
    delete_meal_from_nutrition(meal_id, user_id=user.user_id)
    return Response(status_code=204)


@internal_router.post("/jobs/process")
def run_internal_jobs(
    x_jobs_secret: str | None = Header(default=None),
    batch_limit: int = Query(default=5, ge=1, le=20),
) -> Result[dict[str, Any]]:
    expected = os.getenv("JOBS_TRIGGER_SECRET", "dev-jobs-secret-change-me").strip()
    if not x_jobs_secret or not hmac.compare_digest(x_jobs_secret, expected):
        raise HTTPException(status_code=401, detail="無效的排程驗證密鑰。")
    job_stats = process_pending_jobs(batch_limit=batch_limit)
    cleanup_stats = cleanup_expired_images()
    return Result(data={"jobs": job_stats, "cleanup": cleanup_stats})
