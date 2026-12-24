import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.nutrtion.nutritionCore.api import app
from backend.nutrtion.nutritionCore.db import initialize_local, query


class NutritionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {
            "NUTRITION_DB": "sqlite", "NUTRITION_SQLITE_PATH": folder.name + "/test.db",
            "NUTRITION_DEMO_TOKENS": json.dumps({"alice": "a"*32, "bob": "b"*32})
        })
        env.start()
        self.addCleanup(env.stop)
        initialize_local()
        initialize_local()  # migrations must be safe to re-run
        self.client = TestClient(app)
        self.client.headers["Authorization"] = "Bearer " + "a"*32

    def test_energy_balance(self):
        url, body = "/api/nutrition/energy-balance", {"day": "2026-12-09", "run_kcal": 136, "daily_kcal": 1750}
        empty = self.client.post(url, json=body).json()
        self.assertIsNone(empty["remaining_kcal"])  # 沒有紀錄不能當成吃了 0 大卡
        meal = {"day": "2026-12-09", "kcal": 1450, "protein_g": 60, "carbs_g": 180, "fat_g": 50}
        self.assertEqual(self.client.put("/api/meals/m1", json=meal).status_code, 204)
        self.assertEqual(self.client.post(url, json=body).json()["remaining_kcal"], 436)
        bob = {"Authorization": "Bearer " + "b"*32}
        self.assertIsNone(self.client.post(url, json=body, headers=bob).json()["intake_kcal"])
        del body["daily_kcal"]
        self.assertEqual(self.client.post(url, json=body).status_code, 422)
        body.update(weight_kg=60, height_cm=165, age=30, sex="male")
        profile = self.client.post(url, json=body).json()
        self.assertEqual((profile["daily_kcal"], profile["daily_estimated"]), (1784, True))
        body["age"] = 15
        self.assertEqual(self.client.post(url, json=body).status_code, 422)

    def test_stdio_preview_save_and_owner_isolation(self):
        prefs = {"occasion": "after_run", "avoid": ["soy"], "weight_kg": 70, "distance_km": 21}
        response = self.client.post("/api/meal-plans/preview", json=prefs)
        self.assertEqual(response.status_code, 200, response.text)
        plans = response.json()["plans"]
        self.assertTrue(plans)
        self.assertTrue(all("soy" not in (i["allergens"] or ["unknown"])
                            for p in plans for i in p["items"]))
        self.assertEqual(plans[0]["targets"]["carbs_g"], 84.0)
        from backend.nutrtion.nutritionCore.service import Preferences, find_plan
        fixed = find_plan(Preferences(**prefs), "generic-brown-rice+generic-chicken-thigh")
        self.assertEqual(fixed["nutrients"]["kcal"], 400.4)
        plan = plans[0]  # works whatever extra products the catalog holds
        self.assertEqual(self.client.get("/api/meal-plans").json(), [])
        body = dict(prefs, day="2026-12-09", recipe_id=plan["id"], version=plan["version"])
        headers = {"Idempotency-Key": "save-1"}
        endpoint = "/api/meal-plans"
        saved = self.client.post(endpoint, json=body, headers=headers).json()
        self.assertEqual(self.client.post(endpoint, json=body, headers=headers).json(), saved)
        self.assertEqual(self.client.post(endpoint, json=dict(body, day="2026-12-10"),
                                          headers=headers).status_code, 409)
        sneaky = dict(body, recipe_id="generic-brown-rice+generic-edamame")
        self.assertEqual(self.client.post(endpoint, json=sneaky,
                                          headers={"Idempotency-Key": "save-2"}).status_code, 409)
        url = endpoint + "/" + saved["id"]
        bob = {"Authorization": "Bearer " + "b"*32}
        self.assertEqual(self.client.get(url, headers=bob).status_code, 404)
        self.client.delete(url, headers=bob)
        # 替換建議只在預覽時附上，不會寫進保存的菜單。
        stored = {k: v for k, v in plan.items() if k != "substitutes"}
        self.assertEqual(self.client.get(url).json()["plan"], stored)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_context_and_validation(self):
        self.assertEqual(TestClient(app).get("/api/meal-plans").status_code, 401)
        url = "/api/nutrition/context?day=2026-12-09"
        self.assertTrue(self.client.get(url).json()["missing_records"])
        query("INSERT INTO nutrition_intake VALUES(?,?,?,?,?,?,?)",
              ["alice","m1","2026-12-09",200,12,25,5])
        self.assertEqual(self.client.get(url).json()["kcal"], 200)
        self.assertEqual(self.client.post("/api/meal-plans/preview",
                         json={"occasion":"after_run","avoid":["unknown"]}).status_code, 422)
        response = self.client.post("/api/meal-plans/preview",
                                    json={"occasion":"after_run","diet":"vegan","avoid":["soy"]})
        self.assertTrue(all(i["diet"] == "vegan" for p in response.json()["plans"]
                            for i in p["items"]))

    def test_d1_adapter(self):
        cfg = {"NUTRITION_DB":"d1","CLOUDFLARE_ACCOUNT_ID":"test-account",
               "CLOUDFLARE_D1_DATABASE_ID":"test-db","CLOUDFLARE_API_TOKEN":"test"}
        payload = {"success":True,"result":[{"success":True,"results":[{"id":1}]}]}
        response = httpx.Response(200, json=payload, request=httpx.Request("POST","https://example.com"))
        with patch.dict(os.environ, cfg), patch("httpx.post", return_value=response) as post:
            self.assertEqual(query("SELECT ? AS id", [1]), [{"id":1}])
            self.assertEqual(post.call_args.kwargs["json"]["params"], [1])

    def test_store_budget_and_d1_stable_version(self):
        from backend.nutrtion.nutritionCore import service
        query("""INSERT INTO nutrition_product VALUES('t-711-onigiri','7-11','測試飯糰','carb',
                 '1 個',100,200,4,40,2,NULL,35,'vegan','[]','https://example.com',
                 '2026-12-11','verified','retail')""")
        query("""INSERT INTO nutrition_product VALUES('t-fm-milk','family','測試鮮奶','protein',
                 '1 瓶',290,180,9,14,10,NULL,30,'vegetarian','["milk"]','https://example.com',
                 '2026-12-11','verified','retail')""")
        prefs = service.Preferences(occasion="after_run", stores=["7-11"], budget_twd=40)
        plans = service.recommend(prefs)
        self.assertTrue(plans)
        self.assertTrue(all(p["price_twd"] is not None and p["price_twd"] <= 40 for p in plans))
        self.assertTrue(all(p["store"] in ("7-11", "generic") for p in plans))
        onigiri = service.find_plan(prefs, "t-711-onigiri")
        self.assertEqual(onigiri["price_basis"], "retail")
        mixed = service.find_plan(service.Preferences(occasion="after_run"),
                                  "t-711-onigiri+t-fm-milk")
        self.assertIsNone(mixed)  # one shop per meal
        real = service.query
        def d1_like(sql, params=()):
            rows = real(sql, params)
            return [{k: int(v) if isinstance(v, float) and v.is_integer() else v
                     for k, v in r.items()} for r in rows]
        with patch.object(service, "query", d1_like):
            self.assertEqual(service.find_plan(prefs, "t-711-onigiri")["version"],
                             onigiri["version"])

    def test_importer_rejects_bad_rows(self):
        from backend.nutrtion.nutritionCore.importProducts import load
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write("id,store,name,role,serving_desc,serving_g,kcal,protein_g,carbs_g,fat_g,"
                    "sodium_mg,price_twd,diet,allergens,source_url,verified_on,data_status\n"
                    "ok-1,7-11,好,carb,1 個,,200,4,40,2,,35,vegan,none,https://e.com,2026-12-11,verified\n"
                    "bad-1,7-11,錯,carb,1 個,,900,4,40,2,,35,vegan,peanuts,https://e.com,,verified\n")
        self.addCleanup(os.remove, f.name)
        products, errors = load(f.name)
        self.assertEqual(len(products), 1)
        self.assertTrue(any("allergen" in e for e in errors))

    def test_confirmed_meal_endpoints(self):
        url = "/api/nutrition/context?day=2026-12-09"
        meal = {"day": "2026-12-09", "kcal": 450, "protein_g": 20, "carbs_g": 60, "fat_g": 12}
        self.assertEqual(self.client.put("/api/meals/photo-1", json=meal).status_code, 204)
        self.assertEqual(self.client.put("/api/meals/photo-1",
                                         json=dict(meal, kcal=500)).status_code, 204)
        self.assertEqual(self.client.get(url).json()["kcal"], 500)
        bob = {"Authorization": "Bearer " + "b"*32}
        self.assertTrue(self.client.get(url, headers=bob).json()["missing_records"])
        self.assertEqual(self.client.put("/api/meals/x", json=dict(meal, kcal=-1)).status_code, 422)
        self.assertEqual(self.client.delete("/api/meals/photo-1").status_code, 204)
        self.assertTrue(self.client.get(url).json()["missing_records"])
