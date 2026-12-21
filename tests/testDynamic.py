import json
import os
import tempfile
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import MagicMock, patch

import httpx

from backend.app import app
from backend.coach.planner import choose_strategy, plan_run
from backend.openStreet.services.dynamic import (
    PreviewRequest,
    RunRequest,
    Strategy,
    plan_pedestrian_route,
)
from backend.openStreet.services.routeProfile import candidate_score, sample_path
from backend.openStreet.services.facilities import corridor_distance
from backend.openStreet.services.routes import LookupProblem
from tests.authFixtures import access_headers, access_verifier, whitelist_file

REQUEST = RunRequest(lat=24.1211, lon=120.6743, distance_km=3)


class DynamicTests(TestCase):
    def test_model_tool_call_and_cost_limit(self):
        response = MagicMock()
        response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "plan_pedestrian_route",
                                    "arguments": json.dumps(
                                        {"layout": "return", "laps": 2}
                                    ),
                                }
                            }
                        ]
                    }
                }
            ]
        }
        with (
            patch.dict(os.environ, ROUTE_AGENT_MODEL="gpt-6-luna"),
            patch(
                "backend.coach.planner.httpx.post", return_value=response
            ) as post,
        ):
            strategy, label = choose_strategy(REQUEST, {"temperature_c": 32})
            self.assertEqual(strategy, Strategy(layout="return", laps=2))
            self.assertEqual(label, "模型教練")
            self.assertEqual(
                post.call_args.kwargs["json"]["max_completion_tokens"], 400
            )
            self.assertEqual(post.call_args.kwargs["json"]["reasoning_effort"], "none")
            response.json.return_value = {}
            with self.assertRaises(LookupProblem):
                choose_strategy(REQUEST, {})

    def test_router_geometry_distance_and_snap(self):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 3020,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [120.6743, 24.1211],
                            [120.675, 24.122],
                            [120.6743, 24.1211],
                        ],
                    },
                }
            ],
        }
        client = MagicMock()
        client.post.return_value = response
        with (
            patch("backend.openStreet.services.dynamic.httpx.Client") as factory,
            patch("backend.openStreet.services.dynamic.sleep"),
            patch("backend.openStreet.services.routeProfile.terrain", return_value=None),
            patch("backend.openStreet.services.routeProfile.facilities", return_value=None),
        ):
            factory.return_value.__enter__.return_value = client
            result = plan_pedestrian_route(REQUEST, Strategy(layout="circuit", laps=1))
            self.assertEqual(result["distance_km"], 3.02)
            self.assertEqual(result["snap_m"], 0)
            self.assertEqual(
                client.post.call_args.kwargs["json"]["costing"], "pedestrian"
            )
            response.json.return_value["routes"][0]["geometry"]["coordinates"][0] = [
                121,
                25,
            ]
            with self.assertRaises(LookupProblem):
                plan_pedestrian_route(REQUEST, Strategy(layout="circuit", laps=1))

    def test_terrain_and_facility_distance(self):
        coordinates = [[120.6743,24.1211], [120.675,24.122], [120.6743,24.1211]]
        self.assertGreater(len(sample_path(coordinates)), 2)
        self.assertAlmostEqual(corridor_distance(coordinates[0], coordinates), 0)
        near = {"distance_km":3, "terrain":{"ascent_m":8,"max_grade_pct":2},
                "facilities":{"toilets":1,"shops":1}}
        steep = {"distance_km":3, "terrain":{"ascent_m":60,"max_grade_pct":15},
                 "facilities":{"toilets":0,"shops":0}}
        self.assertLess(candidate_score(near, 3), candidate_score(steep, 3))


class CoachApiTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {'AUTH_WHITELIST_PATH': whitelist_file(tmp), 'AUTH_PUBLIC_ORIGIN': '', 'FOOD_DATABASE_PATH': tmp + '/food.db', 'NUTRITION_DB': 'sqlite', 'NUTRITION_SQLITE_PATH': tmp + '/nutrition.db'}))
        self.enterContext(access_verifier())
        self.headers = access_headers()

    async def test_agent_calls_weather_then_routes_through_http(self):
        paths = []

        async def capture(request):
            paths.append(request.url.path)

        weather = {
            "source": "Open-Meteo",
            "valid_at": "2026-12-16T14:00:00+00:00",
            "temperature_c": 22,
            "precipitation_mm": 0,
            "condition": "多雲",
        }
        route = {
            "distance_m": 3020,
            "distance_km": 3.02,
            "snap_m": 0,
            "laps": 1,
            "geojson": {
                "type": "LineString",
                "coordinates": [
                    [120.6743, 24.1211],
                    [120.675, 24.122],
                    [120.6743, 24.1211],
                ],
            },
        }
        with (
            patch(
                "backend.openStreet.api.outdoors.current_weather", return_value=weather
            ) as get_weather,
            patch(
                "backend.openStreet.api.outdoors.plan_pedestrian_route", return_value=route
            ) as routing,
            patch(
                "backend.coach.planner.choose_strategy",
                return_value=(Strategy(layout="circuit", laps=1), "模型教練"),
            ) as agent,
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), headers={**self.headers, "Origin": "http://test"},
                base_url="http://test",
                event_hooks={"request": [capture]},
            ) as client:
                result = await plan_run(REQUEST, client)
                self.assertEqual(
                    paths, ["/api/v1/weather/current", "/api/v1/routes/plan"]
                )
                self.assertEqual(result["distance_km"], 3.02)
                self.assertEqual(get_weather.call_args.args[0].lat, REQUEST.lat)
                self.assertEqual(agent.call_args.args[1], {
                    **weather, "valid_at": weather["valid_at"].replace("+00:00", "Z")
                })
                self.assertEqual(
                    routing.call_args.args[0].distance_km, REQUEST.distance_km
                )
                paths.clear()
                response = await client.post(
                    "/api/v1/coach/run-plans/preview", json=REQUEST.model_dump()
                )
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["data"]["agent"], "模型教練")
                legacy = await client.post(
                    "/api/v1/run-plans/preview", json=REQUEST.model_dump()
                )
                self.assertEqual(legacy.status_code, 200, legacy.text)

    async def test_weather_failure_stops_agent_and_route(self):
        with (
            patch(
                "backend.openStreet.api.outdoors.current_weather",
                side_effect=LookupProblem(
                    "WEATHER_UNAVAILABLE", "暫時無法取得天氣", 503
                ),
            ),
            patch("backend.coach.planner.choose_strategy") as agent,
            patch("backend.openStreet.api.outdoors.plan_pedestrian_route") as route,
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                headers={**self.headers, "Origin": "http://test"},
                base_url="http://test",
            ) as client:
                response = await client.post(
                    "/api/v1/coach/run-plans/preview", json=REQUEST.model_dump()
                )
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "WEATHER_UNAVAILABLE")
            agent.assert_not_called()
            route.assert_not_called()

    async def test_external_outdoor_request_does_not_forward_access_assertion(self):
        from starlette.requests import Request
        from unittest.mock import AsyncMock

        from backend.coach.api import preview_run

        captured = {}

        class FakeClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

        request = Request({
            'type': 'http', 'method': 'POST', 'scheme': 'https',
            'server': ('demo.hackmad.net', 443), 'client': ('127.0.0.1', 1),
            'path': '/api/v1/coach/run-plans/preview', 'raw_path': b'/api/v1/coach/run-plans/preview',
            'query_string': b'', 'headers': [(b'cf-access-jwt-assertion', b'synthetic-assertion')],
            'local_auth_validated': True,
        })
        with (
            patch.dict(os.environ, {
                'OUTDOORS_API_BASE_URL': 'https://outdoors.example',
                'OUTDOORS_API_TOKEN': 'synthetic-service-token',
                'AUTH_PUBLIC_ORIGIN': 'https://demo.hackmad.net',
            }),
            patch('backend.coach.api.httpx.AsyncClient', FakeClient),
            patch('backend.coach.api.plan_run', new_callable=AsyncMock, return_value={'ok': True}),
        ):
            result = await preview_run(PreviewRequest(**REQUEST.model_dump()), request)

        self.assertNotIn('Cf-Access-Jwt-Assertion', captured['headers'])
        self.assertEqual(captured['headers']['Authorization'], 'Bearer synthetic-service-token')
        self.assertEqual(captured['headers']['Origin'], 'https://demo.hackmad.net')
        self.assertEqual(result.data, {'ok': True})
