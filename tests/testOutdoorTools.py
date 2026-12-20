from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx

from backend.openStreet.outdoorApp import create_outdoor_app
from backend.openStreet.services.facilities import nearby_facilities
from backend.openStreet.services.routes import LookupProblem

app = create_outdoor_app()


class FacilitiesTests(TestCase):
    def test_nearby_campus_uses_snapshot_and_sorts(self):
        with patch.dict("os.environ", {"GEOAPIFY_API_KEY": ""}), patch("backend.openStreet.services.facilities.overpass_facilities") as provider:
            data = nearby_facilities(24.1211, 120.6743)
        provider.assert_not_called()
        self.assertEqual(data["radius_m"], 1000)
        self.assertTrue(any(p["kind"] == "wc" for p in data["places"]))
        self.assertTrue(any(p["kind"] == "shop" for p in data["places"]))
        distances = [p["distance"] for p in data["places"]]
        self.assertEqual(distances, sorted(distances))
        self.assertLessEqual(max(distances), 1000)


class OutdoorToolContractTests(IsolatedAsyncioTestCase):
    async def test_token_protects_tools_and_keeps_docs_and_health_public(self):
        protected = create_outdoor_app("test-only-token", require_token=True)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=protected),
                                     base_url="http://outdoor") as client:
            point = {"lat": 24.1211, "lon": 120.6743}
            with patch("backend.openStreet.api.outdoors.nearby_facilities") as provider:
                for headers in ({}, {"Authorization": "Bearer incorrect"},
                                {"Authorization": "Basic test-only-token"}):
                    response = await client.post("/api/v1/facilities/nearby", json=point, headers=headers)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                    self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")
                provider.assert_not_called()
                provider.return_value = {"places": [], "source": "test", "radius_m": 1000}
                response = await client.post("/api/v1/facilities/nearby", json=point,
                                             headers={"Authorization": "Bearer test-only-token"})
                self.assertEqual(response.status_code, 200, response.text)
                provider.assert_called_once()
            response = await client.get("/api/v1/areas")
            self.assertEqual(response.status_code, 401)
            self.assertEqual((await client.get("/healthz")).json(), {"status": "ok"})
            self.assertEqual((await client.get("/docs")).status_code, 200)
            schema = (await client.get("/openapi.json")).json()
            self.assertEqual(schema["components"]["securitySchemes"]["OutdoorsBearer"]["scheme"], "bearer")
            self.assertEqual(schema["paths"]["/api/v1/routes/plan"]["post"]["security"], [{"OutdoorsBearer": []}])

    def test_render_requires_token_configuration(self):
        with self.assertRaises(RuntimeError):
            create_outdoor_app(require_token=True)

    async def test_agent_can_call_independent_tools_without_model_or_account(self):
        point = {"lat":24.1211,"lon":120.6743}
        weather = {"source":"Open-Meteo","valid_at":datetime.now(UTC).isoformat(),
                   "temperature_c":22,"precipitation_mm":0,"condition":"晴朗"}
        route = {
            "distance_m":3000,"distance_km":3,"snap_m":0,"laps":1,
            "geojson":{"type":"LineString","coordinates":[[120.6743,24.1211],
                [120.675,24.122],[120.6743,24.1211]]},
            "terrain":{"min_m":71,"max_m":76,"ascent_m":5,"max_grade_pct":2,
                       "sample_spacing_m":100,"source":"test"},
            "facilities":{"toilets":1,"shops":0,"corridor_m":150,"source":"test",
                          "places":[{"point":[24.1211,120.6743],"kind":"wc",
                                     "name":"test","distance":0,"hours":"","fee":""}]},
        }
        with (
            patch("backend.openStreet.api.outdoors.current_weather", return_value=weather),
            patch("backend.openStreet.api.outdoors.forecast_weather", return_value=weather) as forecast,
            patch("backend.openStreet.api.outdoors.plan_pedestrian_route",
                  return_value={**route,"alternatives":[route]}) as routing,
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://outdoor") as client:
                current = await client.post("/api/v1/weather/current",json=point)
                self.assertEqual(current.status_code, 200)
                departure = (datetime.now(UTC)+timedelta(hours=2)).isoformat()
                future = await client.post("/api/v1/weather/forecast",
                                           json={**point,"departure_at":departure})
                self.assertEqual(future.status_code, 200)
                self.assertEqual(forecast.call_args.args[0].lat, point["lat"])
                planned = await client.post("/api/v1/routes/plan",json={
                    **point,"distance_km":3,"strategy":{"layout":"circuit","laps":1}})
                self.assertEqual(planned.status_code, 200)
                data = planned.json()["data"]
                self.assertEqual(data["terrain"]["ascent_m"], 5)
                self.assertEqual(data["facilities"]["toilets"], 1)
                self.assertEqual(len(data["alternatives"]), 1)
                self.assertEqual(routing.call_args.args[0].distance_km, 3)
                facilities = await client.post("/api/v1/facilities/nearby",json=point)
                self.assertEqual(facilities.status_code, 200)
                self.assertTrue(facilities.json()["data"]["places"])
                self.assertEqual((await client.post("/api/v1/coach/run-plans/preview",
                                                     json=point)).status_code,404)
                schema = (await client.get("/openapi.json")).json()
                self.assertIn("/api/v1/routes/plan",schema["paths"])
                self.assertNotIn("/api/v1/coach/run-plans/preview",schema["paths"])

    async def test_facility_error_and_validation(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://outdoor") as client:
            bad = await client.post("/api/v1/facilities/nearby",json={"lat":100,"lon":0})
            self.assertEqual(bad.status_code,422)
            self.assertEqual(bad.json()["error"]["code"],"INVALID_QUERY")
            with patch("backend.openStreet.api.outdoors.nearby_facilities",
                       side_effect=LookupProblem("FACILITIES_UNAVAILABLE","offline",503)):
                failed = await client.post("/api/v1/facilities/nearby",json={"lat":24,"lon":120})
                self.assertEqual(failed.status_code,503)
                self.assertTrue(failed.json()["error"]["retryable"])
