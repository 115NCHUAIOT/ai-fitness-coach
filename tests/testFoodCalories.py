"""Unit and integration tests for the food vision, calorie calculation, and meal sync module."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.coach.foodTools import CoachToolError, get_food_analysis_tool
from backend.foodCaleries.foodMain import app
from backend.foodCaleries.repositories.foodDb import connect, initialize_food_db, transaction, utc_iso, utc_now
from backend.foodCaleries.workers.foodJobs import claim_next_job, cleanup_expired_images, process_pending_jobs


def make_jpeg_bytes(color=(200, 120, 60), with_exif: bool = False) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    if with_exif:
        exif = Image.Exif()
        exif[0x010E] = "FakeCameraGPSNote"
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


class FoodCaloriesTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_file = Path(self.tmpdir.name) / "test_food.db"
        self.env_patcher = patch.dict(
            os.environ,
            {
                "DATA_DIR": self.tmpdir.name,
                "FOOD_DATABASE_PATH": str(self.db_file),
                "NUTRITION_DB": "sqlite",
                "NUTRITION_SQLITE_PATH": str(Path(self.tmpdir.name) / "nutrition.db"),
                "NUTRITION_LOCAL_SYNC_ENABLED": "false",
                "STORAGE_BACKEND": "local",
                "FOOD_VISION_PROVIDER": "mock",
                "DEMO_MODE": "true",
                "FOOD_VISION_DAILY_USER_LIMIT": "5",
                "FOOD_VISION_DAILY_GLOBAL_LIMIT": "20",
                "JOBS_TRIGGER_SECRET": "test-cron-secret",
                "NUTRITION_API_BASE_URL": "",
                "NUTRITION_API_TOKEN": "",
            },
        )
        self.env_patcher.start()
        initialize_food_db(self.db_file)
        self.client = TestClient(app)
        self.headers_u1 = {"Authorization": "Bearer demo-token-yunrou"}
        self.headers_u2 = {"Authorization": "Bearer demo-token-runner2"}

    def tearDown(self):
        self.env_patcher.stop()
        self.tmpdir.cleanup()

    def _upload_and_create_analysis(self, headers, img_bytes: bytes, run_inline: bool = False) -> str:
        decl = self.client.post(
            "/api/v1/food/uploads",
            headers={**headers, "Idempotency-Key": f"up-{os.urandom(6).hex()}"},
            json={"content_type": "image/jpeg", "size_bytes": len(img_bytes), "filename": "meal.jpg"},
        )
        self.assertEqual(decl.status_code, 201, decl.text)
        data = decl.json()["data"]
        put_res = self.client.put(
            data["upload"]["upload_url"],
            headers={"Content-Type": "image/jpeg"},
            content=img_bytes,
        )
        self.assertEqual(put_res.status_code, 204, put_res.text)

        created = self.client.post(
            "/api/v1/food/analyses",
            headers={**headers, "Idempotency-Key": f"an-{os.urandom(6).hex()}"},
            json={"image_ref": data["image_ref"], "run_inline": run_inline},
        )
        self.assertEqual(created.status_code, 202, created.text)
        return created.json()["data"]["analysis_id"]

    def test_end_to_end_upload_exif_strip_patch_confirm_and_delete_image(self):
        raw_jpeg = make_jpeg_bytes(with_exif=True)
        analysis_id = self._upload_and_create_analysis(self.headers_u1, raw_jpeg, run_inline=False)

        stats = process_pending_jobs(batch_limit=5, target_analysis_id=analysis_id, db_file=self.db_file)
        self.assertEqual(stats["completed"], 1)

        # Verify stored photo had EXIF stripped
        with connect(self.db_file) as conn:
            row = conn.execute(
                "SELECT u.object_key FROM food_uploads u JOIN food_analyses a ON a.image_ref=u.image_ref WHERE a.id=?",
                (analysis_id,),
            ).fetchone()
            stored_path = Path(self.tmpdir.name) / "food_uploads" / row["object_key"]
            with Image.open(stored_path) as stored_img:
                self.assertEqual(len(stored_img.getexif()), 0)

        detail_res = self.client.get(f"/api/v1/food/analyses/{analysis_id}", headers=self.headers_u1)
        self.assertEqual(detail_res.status_code, 200)
        detail = detail_res.json()["data"]
        self.assertEqual(detail["status"], "completed")
        self.assertTrue(detail["is_demo"])
        self.assertEqual(detail["version"], 1)
        self.assertGreater(len(detail["items"]), 0)

        # Patch first item to 白飯 200g and verify version increment + backend recalculation
        first = detail["items"][0]
        patch_res = self.client.patch(
            f"/api/v1/food/analyses/{analysis_id}",
            headers=self.headers_u1,
            json={
                "expected_version": 1,
                "items": [
                    {
                        "id": first["id"],
                        "name": "白飯",
                        "corrected_grams": 200,
                        "corrected_unit": "g",
                    }
                ],
            },
        )
        self.assertEqual(patch_res.status_code, 200, patch_res.text)
        patched = patch_res.json()["data"]
        self.assertEqual(patched["version"], 2)
        self.assertEqual(patched["totals"]["total_kcal"], 366.0)  # 183 * 200 / 100

        # Stale version must return 409
        stale_res = self.client.patch(
            f"/api/v1/food/analyses/{analysis_id}",
            headers=self.headers_u1,
            json={
                "expected_version": 1,
                "items": [{"name": "白飯", "corrected_grams": 100, "corrected_unit": "g"}],
            },
        )
        self.assertEqual(stale_res.status_code, 409)

        # Confirm meal with Idempotency-Key
        meal_res = self.client.post(
            "/api/v1/meals",
            headers={**self.headers_u1, "Idempotency-Key": "confirm-1"},
            json={"analysis_id": analysis_id, "meal_type": "lunch", "note": "跑後午餐"},
        )
        self.assertEqual(meal_res.status_code, 201, meal_res.text)
        meal = meal_res.json()["data"]
        self.assertEqual(meal["totals"]["total_kcal"], 366.0)

        # Retry same Idempotency-Key returns same meal_id; different payload returns 409
        dup_res = self.client.post(
            "/api/v1/meals",
            headers={**self.headers_u1, "Idempotency-Key": "confirm-1"},
            json={"analysis_id": analysis_id, "meal_type": "lunch", "note": "跑後午餐"},
        )
        self.assertEqual(dup_res.status_code, 201)
        self.assertEqual(dup_res.json()["data"]["meal_id"], meal["meal_id"])

        conflict_res = self.client.post(
            "/api/v1/meals",
            headers={**self.headers_u1, "Idempotency-Key": "confirm-1"},
            json={"analysis_id": analysis_id, "meal_type": "dinner", "note": "改了餐別"},
        )
        self.assertEqual(conflict_res.status_code, 409)

        # Delete original image, verify confirmed meal remains intact
        del_img = self.client.delete(f"/api/v1/food/analyses/{analysis_id}/image", headers=self.headers_u1)
        self.assertEqual(del_img.status_code, 204)
        self.assertFalse(stored_path.exists())

        saved_meal = self.client.get(f"/api/v1/meals/{meal['meal_id']}", headers=self.headers_u1)
        self.assertEqual(saved_meal.status_code, 200)
        self.assertEqual(saved_meal.json()["data"]["totals"]["total_kcal"], 366.0)

    def test_user_isolation_and_coach_tool_scoping(self):
        analysis_id = self._upload_and_create_analysis(self.headers_u1, make_jpeg_bytes())
        process_pending_jobs(batch_limit=1, target_analysis_id=analysis_id, db_file=self.db_file)

        # User 2 cannot access user 1's analysis or create meal from it
        self.assertEqual(
            self.client.get(f"/api/v1/food/analyses/{analysis_id}", headers=self.headers_u2).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/meals",
                headers={**self.headers_u2, "Idempotency-Key": "steal-1"},
                json={"analysis_id": analysis_id},
            ).status_code,
            404,
        )

        # Coach tool works for owner and rejects cross-user access
        tool_out = get_food_analysis_tool(analysis_id, "user-yunrou", db_file=self.db_file)
        self.assertEqual(tool_out["analysis_id"], analysis_id)
        with self.assertRaises(CoachToolError):
            get_food_analysis_tool(analysis_id, "user-runner2", db_file=self.db_file)

    def test_invalid_upload_spoofed_bytes_and_heic_rejection(self):
        heic = self.client.post(
            "/api/v1/food/uploads",
            headers=self.headers_u1,
            json={"content_type": "image/heic", "size_bytes": 1000},
        )
        self.assertEqual(heic.status_code, 422)
        self.assertEqual(heic.json()["error"]["code"], "UNSUPPORTED_HEIC")

        too_big = self.client.post(
            "/api/v1/food/uploads",
            headers=self.headers_u1,
            json={"content_type": "image/jpeg", "size_bytes": 11 * 1024 * 1024},
        )
        self.assertEqual(too_big.status_code, 413)

        # Spoofed text bytes claiming image/jpeg must fail gracefully in worker
        spoofed = b"not a real jpeg file"
        analysis_id = self._upload_and_create_analysis(self.headers_u1, spoofed)
        stats = process_pending_jobs(batch_limit=1, target_analysis_id=analysis_id, db_file=self.db_file)
        self.assertEqual(stats["failed"], 1)
        detail = self.client.get(f"/api/v1/food/analyses/{analysis_id}", headers=self.headers_u1).json()["data"]
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["error_code"], "CORRUPTED_IMAGE")

    def test_lease_recovery_and_daily_budget_limit(self):
        analysis_id = self._upload_and_create_analysis(self.headers_u1, make_jpeg_bytes())
        claimed1 = claim_next_job("worker-a", lease_seconds=60, target_analysis_id=analysis_id, db_file=self.db_file)
        self.assertIsNotNone(claimed1)
        # Active lease cannot be stolen by worker-b
        self.assertIsNone(claim_next_job("worker-b", lease_seconds=60, target_analysis_id=analysis_id, db_file=self.db_file))

        # Expire lease manually and verify worker-b reclaims it
        with connect(self.db_file) as conn, transaction(conn):
            past = utc_iso(utc_now() - timedelta(minutes=5))
            conn.execute("UPDATE food_analyses SET lease_expires_at = ? WHERE id = ?", (past, analysis_id))
        claimed2 = claim_next_job("worker-b", lease_seconds=60, target_analysis_id=analysis_id, db_file=self.db_file)
        self.assertIsNotNone(claimed2)
        self.assertEqual(claimed2["attempt"], 2)

        # Exhaust daily limit (5) -> 6th analysis request returns 429
        for _ in range(4):
            self._upload_and_create_analysis(self.headers_u1, make_jpeg_bytes())

        decl = self.client.post(
            "/api/v1/food/uploads",
            headers=self.headers_u1,
            json={"content_type": "image/jpeg", "size_bytes": 500},
        ).json()["data"]
        self.client.put(decl["upload"]["upload_url"], headers={"Content-Type": "image/jpeg"}, content=make_jpeg_bytes())
        over = self.client.post(
            "/api/v1/food/analyses",
            headers=self.headers_u1,
            json={"image_ref": decl["image_ref"]},
        )
        self.assertEqual(over.status_code, 429)
        self.assertIn("Retry-After", over.headers)

    def test_missing_nutrition_is_not_zero_and_nutrition_sync_calls_shunsheng_api(self):
        # Missing nutrition stays None
        manual_missing = self.client.post(
            "/api/v1/meals",
            headers={**self.headers_u1, "Idempotency-Key": "miss-1"},
            json={"manual_items": [{"name": "特製淋醬（營養待查）", "confirmed_grams": 30}]},
        )
        self.assertEqual(manual_missing.status_code, 201)
        mdata = manual_missing.json()["data"]
        self.assertIsNone(mdata["totals"]["total_kcal"])
        self.assertTrue(mdata["totals"]["has_missing_nutrients"])

        # With nutrition module configured, confirm & delete call PUT / DELETE /api/meals/{meal_id}
        with patch.dict(
            os.environ,
            {
                "NUTRITION_API_BASE_URL": "https://nutrition.example.test",
                "NUTRITION_API_TOKEN": "secret-nutrition-token",
                "NUTRITION_SYNC_USER_ID": "user-yunrou",
            },
        ), patch("backend.foodCaleries.integrations.nutritionSync.httpx.put") as mock_put, patch(
            "backend.foodCaleries.integrations.nutritionSync.httpx.delete"
        ) as mock_del:
            mock_put.return_value.status_code = 204
            mock_del.return_value.status_code = 204

            res = self.client.post(
                "/api/v1/meals",
                headers={**self.headers_u1, "Idempotency-Key": "sync-1"},
                json={"manual_items": [{"name": "白飯", "confirmed_grams": 100}]},
            )
            self.assertEqual(res.status_code, 201)
            meal = res.json()["data"]
            self.assertEqual(meal["nutrition_sync_status"], "synced")
            mock_put.assert_called_once()
            _, kwargs = mock_put.call_args
            self.assertEqual(kwargs["json"]["kcal"], 183.0)
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-nutrition-token")

            del_res = self.client.delete(f"/api/v1/meals/{meal['meal_id']}", headers=self.headers_u1)
            self.assertEqual(del_res.status_code, 204)
            mock_del.assert_called_once()

            other = self.client.post(
                "/api/v1/meals",
                headers=self.headers_u2,
                json={"manual_items": [{"name": "白飯", "confirmed_grams": 100}]},
            )
            self.assertEqual(other.status_code, 201)
            other_meal = other.json()["data"]
            self.assertEqual(other_meal["nutrition_sync_status"], "not_configured")
            self.assertEqual(
                self.client.delete(f"/api/v1/meals/{other_meal['meal_id']}", headers=self.headers_u2).status_code,
                204,
            )
            mock_put.assert_called_once()
            mock_del.assert_called_once()

    def test_internal_cron_cleanup_endpoint(self):
        # Unauthorized without secret
        self.assertEqual(self.client.post("/api/internal/jobs/process").status_code, 401)
        res = self.client.post(
            "/api/internal/jobs/process",
            headers={"X-Jobs-Secret": "test-cron-secret"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("cleanup", res.json()["data"])


if __name__ == "__main__":
    unittest.main()
