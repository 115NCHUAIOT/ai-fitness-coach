from datetime import UTC, datetime
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from backend.openStreet.frontendApp import create_frontend_app, SESSION_COOKIE


class FrontendGatewayTests(IsolatedAsyncioTestCase):
    async def test_login_protects_map_and_proxy_without_sending_token_to_browser(self):
        forwarded = []
        token = "test-only-outdoor-secret"

        def upstream(request):
            forwarded.append(request)
            self.assertEqual(request.headers.get("Authorization"), "Bearer " + token)
            self.assertNotIn("cookie", request.headers)
            return httpx.Response(200, json={"data": {"places": [], "source": "test", "radius_m": 1000},
                                             "request_id": "upstream"})

        app = create_frontend_app("https://outdoors.example", token,
                                  transport=httpx.MockTransport(upstream))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://frontend") as browser:
            self.assertEqual((await browser.get("/healthz")).status_code, 200)
            for path in ("/", "/map.html", "/index.html"):
                response = await browser.get(path)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers["location"], "/demo/login")
            response = await browser.get("/demo/login")
            self.assertIn("團隊測試 Token", response.text)
            self.assertNotIn(token, response.text)
            unauth = await browser.post("/api/v1/facilities/nearby", json={"lat": 24.12, "lon": 120.67})
            self.assertEqual(unauth.status_code, 401)
            self.assertEqual((await browser.post("/demo/login", data={"token": "wrong"})).status_code, 401)
            self.assertFalse(forwarded)

            login = await browser.post("/demo/login", data={"token": token})
            self.assertEqual(login.status_code, 303)
            self.assertIn("HttpOnly", login.headers["set-cookie"])
            self.assertIn("Secure", login.headers["set-cookie"])
            self.assertNotIn(token, login.headers["set-cookie"])
            page = await browser.get("/map.html")
            self.assertEqual(page.status_code, 200)
            self.assertIn("geolocation=(self)", page.headers["permissions-policy"])
            self.assertIn('id="map"', page.text)
            self.assertNotIn(token, page.text)
            self.assertEqual((await browser.get("/src/api/outdoors.js")).status_code, 200)
            self.assertEqual((await browser.get("/vendor/leaflet/leaflet.js")).status_code, 200)

            facilities = await browser.post("/api/v1/facilities/nearby", json={"lat": 24.12, "lon": 120.67})
            self.assertEqual(facilities.status_code, 200)
            self.assertEqual(facilities.json()["request_id"], "upstream")
            self.assertEqual(forwarded[-1].url.path, "/api/v1/facilities/nearby")
            self.assertEqual((await browser.get("/api/v1/weather?area_id=nchu")).status_code, 200)
            self.assertEqual(forwarded[-1].url.params["area_id"], "nchu")
            self.assertEqual((await browser.get("/api/v1/routes/nchu-lake")).status_code, 200)
            self.assertEqual((await browser.get("/api/v1/not-allowed")).status_code, 404)
            self.assertEqual((await browser.get("/docs")).headers["location"], "https://outdoors.example/docs")
            self.assertEqual((await browser.post("/demo/logout")).status_code, 303)
            self.assertEqual((await browser.get("/api/v1/areas")).status_code, 401)

    async def test_map_preview_calls_weather_and_routes_on_cloud(self):
        token = "test-team-token"
        calls = []

        def upstream(request):
            self.assertEqual(request.headers.get("Authorization"), f"Bearer {token}")
            calls.append(request.url.path)
            if request.url.path == "/api/v1/weather/current":
                return httpx.Response(200, json={"data": {
                    "source": "test", "valid_at": datetime.now(UTC).isoformat(),
                    "temperature_c": 25, "precipitation_mm": 0, "condition": "晴朗",
                }})
            return httpx.Response(200, json={"data": {
                "distance_m": 3000, "distance_km": 3, "snap_m": 0, "laps": 1,
                "geojson": {"type": "LineString", "coordinates": [[120.674, 24.121], [120.675, 24.122], [120.674, 24.121]]},
                "terrain": None, "facilities": None, "alternatives": [],
            }})

        app = create_frontend_app("https://outdoors.example", token, transport=httpx.MockTransport(upstream))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://frontend") as browser:
            await browser.post("/demo/login", data={"token": token})
            with patch.dict("os.environ", {"ROUTE_AGENT_MODEL": ""}):
                response = await browser.post("/api/v1/coach/run-plans/preview",
                                              json={"lat": 24.121, "lon": 120.674, "distance_km": 3})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["data"]["distance_km"], 3)
            self.assertEqual(calls, ["/api/v1/weather/current", "/api/v1/routes/plan"])
            browser.cookies.set(SESSION_COOKIE, "forged-session")
            self.assertEqual((await browser.get("/api/v1/areas")).status_code, 401)

    async def test_unconfigured_frontend_cannot_forward(self):
        app = create_frontend_app("https://outdoors.example", "")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://frontend") as browser:
            self.assertEqual((await browser.get("/healthz")).status_code, 503)
            self.assertEqual((await browser.post("/demo/login", data={"token": ""})).status_code, 503)
            self.assertEqual((await browser.get("/api/v1/areas")).status_code, 503)
