import os
import tempfile
from datetime import datetime, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from backend.app import app
from backend import auth
from backend.openStreet.integrations.forecast import CWA, METEO, parse_cwa, parse_meteo
from backend.openStreet.services import weather
from backend.openStreet.services.routes import AREAS, ROUTES, TAIPEI
from tests.authFixtures import seed_auth_session, whitelist_file

NOW = datetime(2026, 12, 15, 10, 10, tzinfo=TAIPEI)
HOUR = NOW.replace(minute=0)


def cwa_fixture():
    def point(hour, temperature):
        return {
            "DataTime": HOUR.replace(hour=hour).isoformat(),
            "ElementValue": [{"Temperature": temperature}],
        }

    def interval(start, end, values):
        return {
            "StartTime": HOUR.replace(hour=start).isoformat(),
            "EndTime": HOUR.replace(hour=end).isoformat(),
            "ElementValue": [values],
        }

    elements = [
        {"Time": [point(9, "18"), point(10, "21"), point(11, "23"), point(12, "24")]},
        {
            "Time": [
                interval(9, 12, {"ProbabilityOfPrecipitation": "0"}),
                interval(12, 15, {"ProbabilityOfPrecipitation": "60"}),
            ]
        },
        {"Time": [interval(9, 12, {"Weather": "多雲", "WeatherCode": "04"})]},
    ]
    return {
        "records": {
            "Locations": [
                {
                    "LocationsName": "臺中市",
                    "Location": [
                        {"LocationName": "中區", "WeatherElement": []},
                        {"LocationName": "南區", "WeatherElement": elements},
                    ],
                }
            ]
        }
    }


def meteo_fixture():
    return {
        "hourly": {
            "time": ["2026-12-15T10:00", "2026-12-15T11:00", "2026-12-15T12:00"],
            "temperature_2m": [0, 23.5],
            "precipitation_probability": [80, 0, 70],
            "relative_humidity_2m": [101, 80],
            "wind_speed_10m": [-99, None],
            "apparent_temperature": [None],
            "weather_code": [63, 0, 95],
        }
    }


class OutdoorTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {'AUTH_DB_PATH': tmp + '/auth.db', 'AUTH_WHITELIST_PATH': whitelist_file(tmp), 'AUTH_SECRET': 't' * 32, 'GMAIL_USER': 'test@gmail.com', 'GMAIL_APP_PASSWORD': 'test', 'AUTH_PUBLIC_ORIGIN': ''}))
        token = seed_auth_session('test@gmail.com')
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/", cookies={auth.COOKIE: token}
        )
        self.addAsyncCleanup(self.client.aclose)
        self.enterContext(patch.dict(os.environ, CWA_API_KEY="", MAP_TILE_URL=""))
        self.clock = self.enterContext(patch.object(weather, "datetime"))
        self.clock.now.return_value = NOW
        self.fetch = self.enterContext(
            patch("backend.openStreet.integrations.forecast.httpx.get")
        )
        self.fetch.return_value = httpx.Response(
            200, json=meteo_fixture(), request=httpx.Request("GET", METEO)
        )
        self.enterContext(patch.object(weather, "_cache", {}))
        self.enterContext(patch.object(weather, "_retry_after", {}))

    async def ok(self, path, **params):
        res = await self.client.get(path, params=params)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["request_id"])
        return res.json()["data"]

    async def error(self, path, status, code, **params):
        res = await self.client.get(path, params=params)
        self.assertEqual(res.status_code, status, res.text)
        body = res.json()
        self.assertTrue(body["request_id"])
        self.assertEqual(body["error"]["code"], code)
        self.assertEqual(body["error"]["retryable"], status == 503)
        return body["error"]

    async def test_area_selection_and_paging(self):
        first = await self.ok("areas", limit=1)
        second = await self.ok("areas", limit=1, cursor=first["next_cursor"])
        self.assertEqual(
            [first["items"][0]["area_id"], second["items"][0]["area_id"]],
            ["nchu", "kangqiao"],
        )
        self.assertIsNone(second["next_cursor"])
        await self.error("areas", 422, "INVALID_QUERY", limit=101)
        await self.error("areas", 422, "INVALID_QUERY", cursor=-1)

    async def test_tiles_only_accept_public_provider_template(self):
        os.environ["MAP_TILE_URL"] = "https://example.org/secret"
        self.assertIsNone((await self.ok("areas"))["tile_url"])
        url = "https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png"
        os.environ["MAP_TILE_URL"] = url
        self.assertEqual((await self.ok("areas"))["tile_url"], url)

    async def test_coordinates_require_recent_accurate_consent_sample(self):
        sample = {
            "lat": 24.1170584,
            "lon": 120.6741387,
            "accuracy_m": 20,
            "captured_at": NOW.isoformat(),
        }
        result = await self.ok("weather", **sample)
        self.assertEqual(result["area_id"], "kangqiao")
        for values in [
            {"accuracy_m": 151},
            {"captured_at": (NOW - timedelta(minutes=6)).isoformat()},
            {"captured_at": (NOW + timedelta(minutes=2)).isoformat()},
        ]:
            await self.error("weather", 422, "LOCATION_UNRELIABLE", **(sample | values))
        for values in [
            {"area_id": "nchu"},
            {"lon": 185},
            {"lat": "NaN"},
            {"accuracy_m": 0},
            {"captured_at": "2026-10-30T11:00:00"},
        ]:
            await self.error("weather", 422, "INVALID_QUERY", **(sample | values))
        err = await self.error(
            "weather", 422, "UNSUPPORTED_AREA", **(sample | {"lat": 25.1})
        )
        self.assertEqual(err["supported_areas"], list(AREAS))

    async def test_unknown_fields_or_missing_location(self):
        for params in [
            {},
            {"lat": 24.1},
            {"area_id": "nchu", "user_id": "123"},
            {"area_id": "nchu", "lat": 24.1},
        ]:
            await self.error("weather", 422, "INVALID_QUERY", **params)
        await self.error("weather", 422, "UNSUPPORTED_AREA", area_id="taipei")
        self.fetch.assert_not_called()

    async def test_seed_geometry_and_details(self):
        self.assertEqual(len(ROUTES), 4)
        for route_id, meters in {
            "nchu-lake": 384,
            "nchu-greenway": 2371,
            "kangqiao-loop": 781,
            "kangqiao-east": 1056,
        }.items():
            route = await self.ok("routes/" + route_id)
            line = route["geojson"]["coordinates"]
            self.assertEqual(route["geojson"]["type"], "LineString")
            self.assertEqual(line[0], line[-1])
            if route["kind"] == "out_and_back":
                self.assertEqual(line, list(reversed(line)))
            self.assertEqual(route["distance_m"], meters)
            self.assertTrue(
                route["source_url"] and route["verified_at"] and route["restrictions"]
            )
            self.assertTrue(
                all(AREAS[route["area_id"]].contains(lat, lon) for lon, lat in line)
            )
        await self.error("routes/unknown", 404, "ROUTE_NOT_FOUND")

    async def test_fixed_route_list_removed(self):
        response = await self.client.get("routes", params={"area_id": "nchu"})
        self.assertEqual(response.status_code, 404)
        paths = (await self.client.get("http://test/openapi.json")).json()["paths"]
        self.assertNotIn("/api/v1/routes", paths)
        self.assertIn("/api/v1/routes/plan", paths)

    async def test_cwa_time_windows_and_district(self):
        slots = parse_cwa(cwa_fixture(), "南區")
        self.assertEqual(slots[HOUR]["temperature_c"], 21)
        self.assertEqual(slots[HOUR]["rain_pct"], 0)
        self.assertEqual(slots[HOUR]["condition"], "多雲")
        self.assertEqual(slots[HOUR.replace(hour=12)]["rain_pct"], 60)
        self.assertNotIn("condition", slots[HOUR.replace(hour=12)])
        self.assertNotIn(HOUR.replace(hour=15), slots)

    async def test_cwa_key_only_sent_in_header(self):
        os.environ["CWA_API_KEY"] = "fixture-only"
        self.fetch.return_value = httpx.Response(
            200, json=cwa_fixture(), request=httpx.Request("GET", CWA)
        )
        data = await self.ok("weather", area_id="nchu", at="2026-12-15T03:30:00Z")
        self.assertEqual(data["temperature_c"], 23)
        self.assertEqual(data["valid_at"], "2026-12-15T11:00:00+08:00")
        self.assertEqual(data["source"], "CWA")
        self.assertEqual(data["rain_period_hours"], 3)
        self.assertNotIn("fixture-only", str(data))
        self.assertEqual(
            self.fetch.call_args.kwargs["headers"]["Authorization"], "fixture-only"
        )
        self.assertNotIn("fixture-only", str(self.fetch.call_args.kwargs["params"]))

    async def test_meteo_preserves_zero_and_reports_missing(self):
        slots = parse_meteo(meteo_fixture())
        self.assertEqual(slots[HOUR]["condition"], "晴朗")
        data = await self.ok("weather", area_id="nchu")
        self.assertEqual(data["temperature_c"], 0)
        self.assertEqual(data["rain_pct"], 0)
        self.assertEqual(
            set(data["missing_fields"]), {"wind_mps", "humidity_pct", "apparent_c"}
        )
        later = await self.ok("weather", area_id="nchu", at="2026-12-15T11:00:00+08:00")
        self.assertEqual(later["condition"], "雷雨")
        self.assertEqual(later["rain_pct"], 70)
        self.assertIsNone(slots[HOUR.replace(hour=12)]["condition"])
        self.assertTrue(later["cached"])
        self.fetch.assert_called_once()

    async def test_provider_only_receives_reference_position(self):
        await self.ok(
            "weather",
            lat=24.1212345,
            lon=120.673344,
            accuracy_m=5,
            captured_at=NOW.isoformat(),
        )
        params = self.fetch.call_args.kwargs["params"]
        self.assertEqual(params["latitude"], AREAS["nchu"].lat)
        self.assertEqual(params["longitude"], AREAS["nchu"].lon)
        await self.ok("weather", area_id="kangqiao")
        self.assertEqual(self.fetch.call_count, 2)

    async def test_forecast_time_and_unavailable_slot(self):
        for at in ("2026-12-15T09:59:59+08:00", "2026-12-17T10:11:00+08:00"):
            await self.error("weather", 422, "FORECAST_RANGE", area_id="nchu", at=at)
        await self.error(
            "weather", 422, "INVALID_QUERY", area_id="nchu", at="2026-12-15T10:30"
        )
        self.fetch.assert_not_called()
        await self.error(
            "weather",
            503,
            "WEATHER_UNAVAILABLE",
            area_id="nchu",
            at="2026-12-16T00:00:00Z",
        )

    async def test_fallback_and_cooldown(self):
        os.environ["CWA_API_KEY"] = "fixture-only"
        self.fetch.side_effect = [
            httpx.ReadTimeout("provider private message"),
            self.fetch.return_value,
        ]
        data = await self.ok("weather", area_id="nchu")
        self.assertTrue(data["fallback"])
        self.assertEqual(data["source"], "Open-Meteo")
        self.assertNotIn("headers", self.fetch.call_args.kwargs)
        self.assertTrue((await self.ok("weather", area_id="nchu"))["cached"])
        self.assertEqual(self.fetch.call_count, 2)

    async def test_stale_cache_expiry_and_error_privacy(self):
        original = await self.ok("weather", area_id="nchu")
        self.fetch.side_effect = httpx.ConnectError("sensitive detail")
        self.clock.now.return_value = NOW + timedelta(minutes=16)
        stale = await self.ok("weather", area_id="nchu")
        self.assertEqual(original["retrieved_at"], stale["retrieved_at"])
        self.assertTrue(stale["cached"] and stale["stale"])
        self.clock.now.return_value = NOW + timedelta(hours=1)
        error = await self.error("weather", 503, "WEATHER_UNAVAILABLE", area_id="nchu")
        self.assertNotIn("sensitive detail", str(error))

    async def test_malformed_upstream(self):
        self.fetch.return_value = httpx.Response(
            200, json={"hourly": {}}, request=httpx.Request("GET", METEO)
        )
        await self.error("weather", 503, "WEATHER_UNAVAILABLE", area_id="nchu")
        self.assertTrue((await self.ok("areas"))["items"])
