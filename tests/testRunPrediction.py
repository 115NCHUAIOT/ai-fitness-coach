from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.openStreet.api.outdoors import router
from backend.openStreet.integrations import hourlyForecast
from backend.openStreet.services.routes import TAIPEI
from backend.openStreet.services.runPrediction import (
    best_start, calories, difficulty, duration, hydration, predict,
)

NOW = datetime(2026, 7, 1, 13, 20, tzinfo=TAIPEI)
SIX_PM = datetime(2026, 7, 1, 18, tzinfo=TAIPEI)
TEMPERATURES = (33, 32, 29, 27, 26, 26, 25, 25)
RAIN = (10, 10, 10, 10, 20, 60, 70, 50)


def slots():
    """和投影片第 20 到 22 頁相同的示範天氣。"""
    return {SIX_PM + timedelta(hours=i - 4): {"temperature_c": t, "rain_pct": r, "humidity_pct": 68, "condition": "多雲"}
            for i, (t, r) in enumerate(zip(TEMPERATURES, RAIN))}


class SlideExampleTests(TestCase):
    """示範情境：2 公里、60 公斤、每公里 6 分鐘、爬升 12 公尺、18:00 出發。"""

    def setUp(self):
        self.result = predict(2, 12, 60, 6, SIX_PM, NOW, slots())

    def test_matches_slides(self):
        r = self.result
        self.assertEqual((r["calories"]["kcal"], r["calories"]["flat_kcal"], r["calories"]["climb_kcal"]), (136, 133, 3))
        self.assertEqual((r["duration"]["seconds"], r["duration"]["climb_s"]), (740, 20))
        self.assertIn("T18:12:20", r["duration"]["finish_at"])
        self.assertEqual(r["difficulty"]["level"], "輕鬆")
        self.assertEqual(r["difficulty"]["criteria"], {"distance": "輕鬆", "ascent": "輕鬆", "temperature": "中等"})
        h = r["hydration"]
        self.assertEqual((h["total_ml"], h["before_ml"], h["during_ml"], h["after_ml"], h["sweat_ml"]), (400, 200, 0, 200, 140))
        self.assertEqual((r["best_start"]["day"], r["best_start"]["best_at"]), ("今天", SIX_PM.isoformat()))
        warnings = [hour["warnings"] for hour in r["best_start"]["hours"]]
        self.assertEqual(warnings, [["高溫"]] * 2 + [[]] * 3 + [["可能下雨"]] * 3)


class FormulaTests(TestCase):
    def test_heavier_longer_and_steeper_cost_more(self):
        base = calories(5, 60, 6, 0)["kcal"]
        for args in ((5, 80, 6, 0), (8, 60, 6, 0), (5, 60, 6, 100)):
            self.assertGreater(calories(*args)["kcal"], base)
        self.assertGreater(duration(5, 6, 100, NOW)["seconds"], duration(5, 6, 0, NOW)["seconds"])

    def test_missing_ascent_is_not_zero(self):
        self.assertIsNone(calories(5, 60, 6, None)["climb_kcal"])
        self.assertIsNone(duration(5, 6, None, NOW)["climb_s"])
        self.assertEqual(difficulty(5, None, None)["missing"], ["ascent", "temperature"])

    def test_difficulty_levels(self):
        self.assertEqual(difficulty(4.9, 49, 24)["level"], "輕鬆")
        self.assertEqual(difficulty(5, 50, 20)["level"], "中等")
        self.assertEqual(difficulty(10, 0, 20)["level"], "中等")
        self.assertEqual(difficulty(10, 150, 20)["level"], "吃力")

    def test_hydration_never_exceeds_sweat_during_run(self):
        for minutes in (10, 44, 45, 90, 180):
            for temperature in (10, 24, 29, 36):
                h = hydration(minutes, 60, temperature, 85)
                self.assertLessEqual(h["during_ml"], h["sweat_ml"])
        self.assertIsNone(hydration(30, 60, None, 70))


class BestStartTests(TestCase):
    def test_storm_and_extreme_heat_are_never_chosen(self):
        weather = slots()
        weather[SIX_PM]["condition"] = "雷雨"
        self.assertNotEqual(best_start(weather, NOW)["best_at"], SIX_PM.isoformat())
        for slot in weather.values():
            slot["temperature_c"] = 36
        self.assertIsNone(best_start(weather, NOW)["best_at"])

    def test_late_evening_uses_tomorrow(self):
        late = NOW.replace(hour=20)
        tomorrow = {at + timedelta(days=1): slot for at, slot in slots().items()}
        result = best_start(tomorrow, late)
        self.assertEqual((result["day"], result["best_at"]), ("明天", (SIX_PM + timedelta(days=1)).isoformat()))

    def test_no_weather(self):
        self.assertIsNone(best_start({}, NOW))


class PredictionApiTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        hourlyForecast._cache.clear()

    def post(self, **extra):
        return self.client.post("/api/v1/run-predictions", json={"lat": 24.12, "lon": 120.67, "distance_km": 2, **extra})

    def test_weather_failure_keeps_other_predictions(self):
        with (patch.object(hourlyForecast, "get_open_meteo", side_effect=httpx.ConnectError("offline")),
              patch.object(hourlyForecast.weatherFallback, "_series", side_effect=httpx.ConnectError("offline"))):
            data = self.post(ascent_m=12).json()["data"]
        self.assertEqual(data["calories"]["kcal"], 136)
        self.assertIsNone(data["hydration"])
        self.assertIsNone(data["best_start"])
        self.assertIsNone(data["weather_source"])
        self.assertTrue(data["assumed_weight"] and data["assumed_pace"])

    def test_one_request_is_cached(self):
        start = datetime.now(TAIPEI).replace(minute=0, second=0, microsecond=0, tzinfo=None)
        times = [start + timedelta(hours=i) for i in range(60)]
        payload = {"hourly": {"time": [t.isoformat(timespec="minutes") for t in times],
                              "temperature_2m": [22] * 60, "apparent_temperature": [22] * 60,
                              "relative_humidity_2m": [70] * 60, "wind_speed_10m": [1] * 60,
                              "precipitation_probability": [0] * 60, "weather_code": [1] * 60}}
        response = httpx.Response(200, json=payload)
        with patch.object(hourlyForecast, "get_open_meteo", return_value=response) as get:
            first, second = self.post().json()["data"], self.post().json()["data"]
        self.assertEqual(get.call_count, 1)
        self.assertEqual(first["weather_source"], "Open-Meteo")
        self.assertIsNotNone(second["best_start"]["best_at"])

    def test_met_norway_fallback(self):
        start = datetime.now(TAIPEI).replace(minute=0, second=0, microsecond=0)
        rows = [{"time": (start + timedelta(hours=i)).isoformat(), "data": {
            "instant": {"details": {"air_temperature": 22, "relative_humidity": 70}},
            "next_1_hours": {"summary": {"symbol_code": "cloudy"}, "details": {"precipitation_amount": 0}}}}
            for i in range(50)]
        with (patch.object(hourlyForecast, "get_open_meteo", side_effect=ValueError("cooldown")),
              patch.object(hourlyForecast.weatherFallback, "_series", return_value=rows)):
            data = self.post().json()["data"]
        self.assertEqual(data["weather_source"], "MET Norway")
        self.assertIsNotNone(data["best_start"]["best_at"])
        self.assertIsNotNone(data["hydration"])

    def test_rejects_invalid_input(self):
        for extra in ({"weight_kg": 10}, {"pace_min_per_km": 1}, {"departure_at": "2020-01-01T00:00:00+08:00"}):
            self.assertEqual(self.post(**extra).status_code, 422)
