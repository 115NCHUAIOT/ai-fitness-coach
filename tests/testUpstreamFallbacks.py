from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import MagicMock, patch

import httpx

from backend.openStreet.integrations import elevation, weatherFallback
from backend.openStreet.services.dynamic import ForecastPosition, Position, current_weather, forecast_weather
from backend.openStreet.services.routeProfile import terrain


class UpstreamFallbackTests(TestCase):
    def test_coordinate_weather_falls_back_to_hourly_forecast_and_reuses_data(self):
        weatherFallback._cache.clear()
        self.addCleanup(weatherFallback._cache.clear)
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        rows = []
        for hour in (0, 2):
            rows.append({
                "time": (now + timedelta(hours=hour)).isoformat(),
                "data": {
                    "instant": {"details": {"air_temperature": 24.0}},
                    "next_1_hours": {"summary": {"symbol_code": "rainshowers_day"},
                                     "details": {"precipitation_amount": 1.3}},
                },
            })
        response = MagicMock()
        response.status_code = 200
        response.headers = {}
        response.json.return_value = {"properties": {"timeseries": rows}}
        point = {"lat": 24.1211, "lon": 120.6743}
        with (
            patch("backend.openStreet.services.dynamic.get_open_meteo", side_effect=httpx.ConnectError("offline")),
            patch("backend.openStreet.integrations.weatherFallback.httpx.get", return_value=response) as fetch,
        ):
            current = current_weather(Position(**point))
            future = forecast_weather(ForecastPosition(**point, departure_at=now + timedelta(hours=2)))
        self.assertEqual(current["source"], "MET Norway / Locationforecast")
        self.assertEqual(future["temperature_c"], 24)
        self.assertEqual(future["precipitation_mm"], 1.3)
        self.assertEqual(future["condition"], "短暫陣雨")
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs["params"], {"lat": 24.12, "lon": 120.67})

    def test_terrain_uses_one_fallback_dataset(self):
        elevation.elevation_profile.cache_clear()
        self.addCleanup(elevation.elevation_profile.cache_clear)
        coordinates = [(120.6743, 24.1211), (120.675, 24.122), (120.6743, 24.1211)]

        def create_topo_response(url, *, params, timeout):
            response = MagicMock()
            response.json.return_value = {"status": "OK", "results": [
                {"elevation": 50 + i} for i, _ in enumerate(params["locations"].split("|"))
            ]}
            return response

        with (
            patch("backend.openStreet.integrations.elevation.get_open_meteo", side_effect=httpx.ConnectError("offline")),
            patch("backend.openStreet.integrations.elevation.httpx.get", side_effect=create_topo_response) as topo,
            patch("backend.openStreet.integrations.elevation.sleep"),
        ):
            result = terrain(coordinates, 2)
            self.assertEqual(result, terrain(coordinates, 2))
        self.assertTrue(result["source"].startswith("Open Topo Data"))
        self.assertEqual(result["min_m"], 50)
        self.assertGreater(result["ascent_m"], 0)
        topo.assert_called_once()
