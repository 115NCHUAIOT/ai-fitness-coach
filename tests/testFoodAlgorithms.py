"""本機食物分類（用假的分類器，不需要 torch 或模型檔）與營養分群偏好。"""
import json
import os
import sys
import tempfile
from datetime import date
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


class UsdaReferenceTests(TestCase):
    IDS = ("tw-ramen", "tw-miso-soup", "tw-chicken-curry", "tw-hamburger", "tw-french-fries")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "food.db"
        initialize_food_db(self.path)

    def rows(self):
        with connect(self.path) as conn:
            return {r["code"]: dict(r) for r in conn.execute("SELECT * FROM food_reference_items")}

    def test_five_foods_have_values_and_source(self):
        rows = self.rows()
        for food_id in self.IDS:
            self.assertGreater(rows[food_id]["kcal_per_100g"], 0, food_id)
            self.assertRegex(rows[food_id]["source_version"], r"^fdc:\d+$")
            self.assertIsNone(rows[food_id]["allergens_json"])

    def test_existing_database_updates_only_missing_rows(self):
        with connect(self.path) as conn:
            conn.execute("UPDATE food_reference_items SET kcal_per_100g=NULL, source_name='未查得資料',"
                         " source_version='missing' WHERE code='tw-ramen'")
            conn.execute("UPDATE food_reference_items SET kcal_per_100g=999, source_version='mine'"
                         " WHERE code='tw-hamburger'")
        initialize_food_db(self.path)
        rows = self.rows()
        self.assertEqual(rows["tw-ramen"]["source_version"], "fdc:2709153")
        self.assertEqual(rows["tw-hamburger"]["kcal_per_100g"], 999)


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

    def test_ranking_uses_only_the_nutrition_goal(self):
        for occasion in ("before_run", "after_run"):
            plans = service.recommend(service.Preferences(occasion=occasion, distance_km=10))
            scores = [service.score(p, p["targets"]) for p in plans]
            self.assertEqual(scores, sorted(scores))

    def test_substitutes_are_same_cluster_and_role_within_every_limit(self):
        preferences = service.Preferences(occasion="after_run", avoid=["fish", "soy"],
                                          diet="vegetarian", budget_twd=150)
        products = service.eligible_products(preferences)
        found = 0
        for plan in service.recommend(preferences):
            goal, used = plan["targets"], {i["id"] for i in plan["items"]}
            items = {i["id"]: i for i in plan["items"]}
            for item_id, options in plan["substitutes"].items():
                self.assertLessEqual(len(options), service.MAX_SUBSTITUTES)
                scores = []
                for option in options:
                    # 只能來自已套用過敏原、飲食型態與通路限制的商品。
                    other = products[option["id"]]
                    self.assertNotIn(other["id"], used)
                    self.assertEqual(other["role"], items[item_id]["role"])
                    self.assertEqual(other["cluster_id"], items[item_id]["cluster_id"])
                    changed = service.swap(preferences, plan["items"], items[item_id], other, goal)
                    self.assertIsNotNone(changed)
                    self.assertLessEqual(changed["price_twd"], 150)
                    scores.append(service.score(changed, goal))
                    found += 1
                self.assertEqual(scores, sorted(scores))
        self.assertTrue(found)

    def test_substitutes_never_mix_two_shops(self):
        preferences = service.Preferences(occasion="after_run", distance_km=10)
        products = service.eligible_products(preferences)
        for plan in service.recommend(preferences):
            shops = {i["store"] for i in plan["items"]} - {"generic"}
            for item_id, options in plan["substitutes"].items():
                for option in options:
                    others = {i["store"] for i in plan["items"] if i["id"] != item_id} - {"generic"}
                    others |= {products[option["id"]]["store"]} - {"generic"}
                    self.assertLessEqual(len(others), 1, (shops, option))

    def test_substitutes_never_repeat_a_name(self):
        for occasion in ("before_run", "after_run"):
            preferences = service.Preferences(occasion=occasion, distance_km=10)
            for plan in service.recommend(preferences):
                menu_names = {i["name"] for i in plan["items"]}
                for options in plan["substitutes"].values():
                    names = [o["name"] for o in options]
                    self.assertFalse(menu_names & set(names))
                    self.assertEqual(len(names), len(set(names)))

    def test_same_name_keeps_only_the_better_score(self):
        options = [(0.5, 10, "b", "水煮蛋", None), (0.2, 12, "c", "水煮蛋", None), (0.3, 9, "d", "豆干", None)]
        self.assertEqual([o[2] for o in service.best_per_name(options)], ["c", "d"])

    def test_plan_with_substitutes_can_still_be_saved(self):
        preferences = service.Preferences(occasion="after_run", distance_km=10)
        plan = next(p for p in service.recommend(preferences) if p["substitutes"])
        request = service.SavePlan(**preferences.model_dump(), day=date(2026, 1, 2),
                                   recipe_id=plan["id"], version=plan["version"])
        self.assertTrue(service.save("tester", "key-1", request))

    def test_missing_or_broken_file_only_removes_substitutes(self):
        broken = self.folder / "broken.json"
        broken.write_text("{}", encoding="utf-8")
        preferences = service.Preferences(occasion="after_run", distance_km=10)
        expected = [p["id"] for p in service.recommend(preferences)]
        for path in (self.folder / "none.json", broken):
            with patch.object(service, "CLUSTER_FILE", path):
                plans = service.recommend(preferences)
                self.assertEqual([p["id"] for p in plans], expected)
                self.assertTrue(all(p["substitutes"] == {} for p in plans))
                self.assertTrue(all("cluster_id" not in i for p in plans for i in p["items"]))

    def test_service_does_not_need_ml_packages(self):
        source = Path(service.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^\s*(import|from)\s+(sklearn|torch)")
        json.loads(service.CLUSTER_FILE.read_text(encoding="utf-8"))
