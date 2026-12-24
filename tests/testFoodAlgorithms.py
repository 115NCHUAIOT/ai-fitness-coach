"""本機食物分類（用假的分類器，不需要 torch 或模型檔）與營養分群偏好。"""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from backend.foodCaleries.integrations import foodClassifier, foodVision
from backend.foodCaleries.repositories.foodDb import connect, initialize_food_db
from backend.foodCaleries.services.foodCalories import lookup_food_reference
from backend.nutrtion.nutritionCore import service
from backend.nutrtion.nutritionCore.db import initialize_local

NO_KEY = {"FOOD_VISION_PROVIDER": "local", "FOOD_VISION_API_KEY": "", "GEMINI_API_KEY": ""}


def fake(confidence, top=("sushi", "ramen", "pizza")):
    return {"top": list(top), "confidence": confidence, "model_version": "fake-v1"}


class LocalVisionTests(TestCase):
    def analyze(self, result, **env):
        with patch.dict(os.environ, {**NO_KEY, **env}), \
                patch.object(foodClassifier, "classify", return_value=result):
            return foodVision.analyze_food_image(b"image", "image/jpeg")

    def test_local_result_is_not_demo(self):
        result = self.analyze(fake("high"))
        self.assertEqual((result.provider, result.source, result.is_demo, result.model_version),
                         ("local", "model_estimate", False, "fake-v1"))
        self.assertEqual([i.name for i in result.items], ["壽司"])
        self.assertEqual(result.items[0].estimated_grams, 200)
        self.assertIn("份量為預設值", result.uncertainty_note)
        self.assertIn("一次只能辨識一種", result.uncertainty_note)

    def test_low_confidence_without_key_lists_three_candidates(self):
        result = self.analyze(fake("low"))
        self.assertEqual((result.provider, result.items[0].confidence), ("local", "low"))
        for name in ("壽司", "拉麵", "披薩"):
            self.assertIn(name, result.uncertainty_note)

    def test_low_confidence_with_key_goes_to_gemini(self):
        with patch.object(foodVision, "_run_gemini_vision", return_value="gemini-result") as gemini:
            self.assertEqual(self.analyze(fake("low"), GEMINI_API_KEY="test-key"), "gemini-result")
            gemini.assert_called_once()

    def test_missing_package_or_model_raises_instead_of_using_mock(self):
        error = foodClassifier.ClassifierUnavailable("找不到食物分類模型檔")
        with patch.dict(os.environ, NO_KEY), patch.object(foodClassifier, "classify", side_effect=error), \
                self.assertRaises(foodVision.VisionProviderError) as raised:
            foodVision.analyze_food_image(b"image", "image/jpeg")
        self.assertEqual(raised.exception.code, "VISION_LOCAL_UNAVAILABLE")
        self.assertIn("模型檔", str(raised.exception))

    def test_missing_torch_message(self):
        foodClassifier.load_extractor.cache_clear()
        with patch.dict(sys.modules, {"torch": None}), \
                self.assertRaisesRegex(foodClassifier.ClassifierUnavailable, "requirements-ml"):
            foodClassifier.load_extractor()

    def test_default_and_gemini_selection_unchanged(self):
        for env, expected in (({"FOOD_VISION_PROVIDER": "mock"}, "mock"),
                              ({"FOOD_VISION_PROVIDER": "gemini"}, "mock"),
                              ({"FOOD_VISION_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}, "gemini"),
                              ({"FOOD_VISION_PROVIDER": "local"}, "local")):
            with patch.dict(os.environ, {"FOOD_VISION_API_KEY": "", "GEMINI_API_KEY": "", **env}):
                self.assertEqual(foodVision.active_vision_provider(), expected)

    def test_all_fifteen_classes_resolve_to_their_reference_row(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "food.db"
            initialize_food_db(database)
            entries = foodClassifier.classes()
            self.assertEqual(len(entries), 15)
            with connect(database) as conn:
                for entry in entries:
                    row = lookup_food_reference(conn, entry["name_zh"])
                    self.assertEqual(row["name"], entry["name_zh"])
                    self.assertEqual(row["default_serving_g"], entry["default_grams"])


class ClusterPreferenceTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        env = patch.dict(os.environ, {"NUTRITION_DB": "sqlite",
                                      "NUTRITION_SQLITE_PATH": folder.name + "/nutrition.db"})
        env.start()
        self.addCleanup(env.stop)
        initialize_local()

    def test_products_carry_cluster_and_versions_match(self):
        preferences = service.Preferences(occasion="before_run", distance_km=10)
        items = service.eligible_products(preferences)
        self.assertTrue(all("cluster_id" in item for item in items.values()))
        plan = service.recommend(preferences)[0]
        self.assertEqual(service.find_plan(preferences, plan["id"])["version"], plan["version"])

    def test_bonus_only_reorders_and_never_bypasses_filters(self):
        preferences = service.Preferences(occasion="after_run", avoid=["fish", "soy"], diet="vegetarian")
        for plan in service.recommend(preferences):
            for item in plan["items"]:
                self.assertFalse({"fish", "soy"} & set(item["allergens"]))
                self.assertNotEqual(item["diet"], "omnivore")
        clusters = service.food_clusters()
        preferred = next(iter(clusters["after_run"]))
        self.assertEqual(service.cluster_bonus("after_run", [{"cluster_id": preferred}], clusters),
                         service.CLUSTER_BONUS)
        self.assertEqual(service.cluster_bonus("after_run", [{"cluster_id": -1}], clusters), 0)

    def test_missing_or_broken_file_keeps_original_behaviour(self):
        broken = self.folder / "broken.json"
        broken.write_text("{}", encoding="utf-8")
        preferences = service.Preferences(occasion="after_run", distance_km=10)
        for path in (self.folder / "none.json", broken):
            with patch.object(service, "CLUSTER_FILE", path):
                plans = service.recommend(preferences)
                self.assertTrue(plans)
                self.assertTrue(all("cluster_id" not in i for p in plans for i in p["items"]))
                scores = [service.score(p, p["targets"]) for p in plans]
                self.assertEqual(scores, sorted(scores))

    def test_service_does_not_need_ml_packages(self):
        source = Path(service.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^\s*(import|from)\s+(sklearn|torch)")
        json.loads(service.CLUSTER_FILE.read_text(encoding="utf-8"))
