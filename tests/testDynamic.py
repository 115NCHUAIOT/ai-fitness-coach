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
            patch("backend.openStreet.services.routeProfile.terrain_batch", side_effect=lambda routes: [None] * len(routes)),
            patch("backend.openStreet.services.routeProfile.facilities_batch", side_effect=lambda routes: [None] * len(routes)),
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

class DestinationTests(TestCase):
    def test_destination_geocoding_and_one_way_payload(self):
        from backend.openStreet.services.dynamic import DestinationRequest, plan_destination_route
        req = DestinationRequest(lat=25, lon=121, destination='測試公園')
        geocode = httpx.Response(200, json=[{
            'lat': '25.01', 'lon': '121.01', 'name': '測試公園',
            'display_name': '測試公園, 臺北市', 'class': 'leisure', 'type': 'park',
            'namedetails': {'name:zh': '測試公園'},
        }], request=httpx.Request('GET', 'https://nominatim.example/search'))
        routed = httpx.Response(200, json={'code': 'Ok', 'routes': [{'distance': 1800, 'geometry': {'type': 'LineString', 'coordinates': [[121, 25], [121.01, 25.01]]}}]}, request=httpx.Request('POST', 'https://example.test'))
        facilities = {'toilets': 1, 'shops': 0, 'corridor_m': 100, 'source': 'fixture', 'places': []}
        with (
            patch.dict(os.environ, {'NOMINATIM_SEARCH_URL': 'https://nominatim.example/search'}, clear=False),
            patch('backend.openStreet.integrations.facilityProviders.httpx.HTTPTransport') as transport,
            patch('backend.openStreet.integrations.facilityProviders.sleep'),
            patch('backend.openStreet.services.dynamic.httpx.Client') as factory,
            patch('backend.openStreet.services.routeProfile.terrain_batch', side_effect=lambda routes: [None] * len(routes)),
            patch('backend.openStreet.services.routeProfile.facilities_batch', return_value=[facilities]) as amenities,
        ):
            client = factory.return_value.__enter__.return_value
            transport.return_value.__enter__.return_value.handle_request.return_value = geocode
            client.post.return_value = routed
            result = plan_destination_route(req)
            geocode_request = transport.return_value.__enter__.return_value.handle_request.call_args.args[0]
            self.assertEqual(geocode_request.url.params['q'], '測試公園')
            self.assertEqual(geocode_request.url.params['bounded'], '1')
            self.assertIn('AI-Fitness-Coach', geocode_request.headers['User-Agent'])
            self.assertEqual(geocode_request.headers['Referer'], 'https://cyb.hackmad.net/')
            payload = client.post.call_args.kwargs['json']
            self.assertEqual(payload['locations'], [{'lat': 25, 'lon': 121}, {'lat': 25.01, 'lon': 121.01}])
            self.assertEqual(payload['costing'], 'pedestrian')
            self.assertEqual(result['facilities'], facilities)
            amenities.assert_called_once_with([result['geojson'].coordinates])
            for meters in [21101, float('inf'), 0]:
                data = routed.json()
                data['routes'][0]['distance'] = meters
                client.post.return_value = MagicMock(status_code=200)
                client.post.return_value.json.return_value = data
                with self.assertRaises(LookupProblem):
                    plan_destination_route(req)

    def test_preview_requires_at_least_one_target(self):
        for body in [{}, {'destination': ' '}, {'destination': ' ', 'distance_km': 5}]:
            with self.assertRaises(ValueError):
                PreviewRequest.model_validate({'lat': 25, 'lon': 121, **body})
        self.assertEqual(PreviewRequest(lat=25, lon=121, destination='公園').destination, '公園')
        self.assertEqual(PreviewRequest(lat=25, lon=121, distance_km=5).distance_km, 5)
        combined = PreviewRequest(lat=25, lon=121, destination=' 公園 ', distance_km=5)
        self.assertEqual((combined.destination, combined.distance_km), ('公園', 5))

class DestinationContractTests(IsolatedAsyncioTestCase):
    async def test_preview_forwards_destination_and_returns_route_facilities(self):
        from backend.coach.api import preview_run
        from starlette.requests import Request
        requests = []
        geometry = {'type': 'LineString', 'coordinates': [[121, 25], [121.01, 25.01]]}
        facilities = {'places': [], 'toilets': 0, 'shops': 0, 'corridor_m': 100, 'source': 'fixture'}
        def respond(request):
            requests.append((request.url.path, json.loads(request.content)))
            if request.url.path.endswith('/weather/current'):
                data = {'condition': '晴', 'temperature_c': 22, 'precipitation_mm': 0}
            else:
                data = {'geojson': geometry, 'distance_km': 1.8, 'distance_m': 1800, 'snap_m': 0, 'laps': 1, 'facilities': facilities}
            return httpx.Response(200, json={'data': data})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), base_url='https://outdoor.test') as client:
            with patch('backend.coach.planner.choose_strategy') as strategy:
                result = await plan_run(PreviewRequest(lat=25, lon=121, destination='測試公園', distance_km=5), client)
                strategy.assert_not_called()
        self.assertEqual(requests, [('/api/v1/weather/current', {'lat': 25.0, 'lon': 121.0}), ('/api/v1/routes/destination', {'lat': 25.0, 'lon': 121.0, 'destination': '測試公園'})])
        self.assertEqual(result['target_km'], 5)
        self.assertEqual(result['distance_km'], 1.8)
        self.assertEqual(result['layout'], 'one-way')
        self.assertIn('Nominatim', result['source'])
        self.assertEqual(result['facilities'], facilities)
        self.assertEqual(result['geojson'].model_dump()['coordinates'], [(121, 25), (121.01, 25.01)])
        # Authentication is still required before any outbound call.
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as error:
            await preview_run(PreviewRequest(lat=25, lon=121, destination='測試公園'), Request({'type': 'http'}))
        self.assertEqual(error.exception.status_code, 401)

class NominatimGeocoderTests(TestCase):
    def setUp(self):
        from backend.openStreet.integrations import facilityProviders
        self.provider = facilityProviders
        self.old_cache = self.provider._cache.copy()
        self.old_failures = self.provider._failures.copy()
        self.old_last_request = getattr(self.provider, '_nominatim_last_request', None)
        self.provider._cache.clear()
        self.provider._failures.clear()
        self.provider._nominatim_last_request = 0.0

    def tearDown(self):
        self.provider._cache.clear()
        self.provider._cache.update(self.old_cache)
        self.provider._failures.clear()
        self.provider._failures.update(self.old_failures)
        if self.old_last_request is None:
            delattr(self.provider, '_nominatim_last_request')
        else:
            self.provider._nominatim_last_request = self.old_last_request

    def test_keyless_search_identifies_app_bounds_query_and_caches(self):
        from backend.openStreet.integrations.facilityProviders import geocode_destination
        request = httpx.Request('GET', 'https://nominatim.example/search')
        response = httpx.Response(200, json=[{
            'lat': '25.01', 'lon': '121.01', 'name': '測試公園',
            'display_name': '測試公園, 臺北市', 'class': 'leisure', 'type': 'park',
            'namedetails': {'name:zh': '測試公園'},
        }], request=request)
        with (
            patch.dict(os.environ, {'NOMINATIM_SEARCH_URL': 'https://nominatim.example/search', 'GEOAPIFY_API_KEY': ''}, clear=False),
            patch('backend.openStreet.integrations.facilityProviders.httpx.HTTPTransport') as factory,
            patch.object(self.provider, 'sleep', lambda _: None, create=True),
        ):
            transport = factory.return_value.__enter__.return_value
            transport.handle_request.return_value = response
            expected = {'lat': 25.01, 'lon': 121.01}
            self.assertEqual(geocode_destination('測試公園', 25, 121), expected)
            self.assertEqual(geocode_destination('測試公園', 25, 121), expected)
            self.assertEqual(transport.handle_request.call_count, 1)
            sent = transport.handle_request.call_args.args[0]
        self.assertEqual(sent.url.host, 'nominatim.example')
        self.assertEqual(sent.url.params['q'], '測試公園')
        self.assertEqual(sent.url.params['format'], 'jsonv2')
        self.assertEqual(sent.url.params['limit'], '5')
        self.assertEqual(sent.url.params['bounded'], '1')
        self.assertIn('AI-Fitness-Coach', sent.headers['User-Agent'])
        self.assertEqual(sent.headers['Referer'], 'https://cyb.hackmad.net/')
        self.assertNotIn('apiKey', sent.url.params)

    def test_global_throttle_enforces_one_request_per_second(self):
        from backend.openStreet.integrations import facilityProviders as provider
        clock = [100.0]
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds
        with patch.object(provider, 'monotonic', side_effect=lambda: clock[0]), patch.object(provider, 'sleep', side_effect=sleep, create=True):
            provider._reserve_nominatim_slot()
            clock[0] += 0.2
            provider._reserve_nominatim_slot()
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 0.8)

    def test_nearest_exact_match_and_ambiguous_results(self):
        from backend.openStreet.integrations.facilityProviders import geocode_destination
        request = httpx.Request('GET', 'https://nominatim.example/search')
        nearest = {'lat': '25.005', 'lon': '121.005', 'name': '測試公園', 'display_name': '測試公園, 中正區',
                   'class': 'leisure', 'type': 'park', 'namedetails': {'name:zh': '測試公園'}}
        farther = {'lat': '25.03', 'lon': '121.03', 'name': '測試公園', 'display_name': '測試公園, 信義區',
                   'class': 'leisure', 'type': 'park', 'namedetails': {'name:zh': '測試公園'}}
        other = {'lat': '25.01', 'lon': '121.01', 'name': '另一個地點', 'display_name': '另一個地點, 臺北市',
                 'class': 'leisure', 'type': 'park', 'namedetails': {'name:zh': '另一個地點'}}
        city = {'lat': '25.01', 'lon': '121.01', 'name': '測試公園', 'display_name': '測試公園市',
                'class': 'place', 'type': 'city', 'namedetails': {'name:zh': '測試公園'}}
        far = {'lat': '25.3', 'lon': '121.3', 'name': '測試公園', 'display_name': '測試公園, 遠處',
               'class': 'leisure', 'type': 'park', 'namedetails': {'name:zh': '測試公園'}}
        with (
            patch.dict(os.environ, {'NOMINATIM_SEARCH_URL': 'https://nominatim.example/search'}, clear=False),
            patch('backend.openStreet.integrations.facilityProviders.httpx.HTTPTransport') as factory,
            patch.object(self.provider, 'sleep', lambda _: None, create=True),
        ):
            transport = factory.return_value.__enter__.return_value
            transport.handle_request.return_value = httpx.Response(200, json=[farther, nearest], request=request)
            self.assertEqual(geocode_destination('測試公園', 25, 121), {'lat': 25.005, 'lon': 121.005})
            self.provider._cache.clear()
            transport.handle_request.return_value = httpx.Response(200, json=[nearest, other], request=request)
            with self.assertRaises(LookupProblem) as error:
                geocode_destination('模糊地點', 25, 121)
            self.assertEqual(error.exception.code, 'DESTINATION_UNRESOLVED')
            for query, result in [('測試公園市', city), ('測試公園遠處', far)]:
                self.provider._cache.clear()
                transport.handle_request.return_value = httpx.Response(200, json=[result], request=request)
                with self.assertRaises(LookupProblem) as error:
                    geocode_destination(query, 25, 121)
                self.assertEqual(error.exception.code, 'DESTINATION_UNRESOLVED')

    def test_geocoder_failure_does_not_log_destination_or_accept_http_endpoint(self):
        import logging
        from io import StringIO
        from backend.openStreet.integrations.facilityProviders import geocode_destination
        stream = StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger()
        old_level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            with (
                patch.dict(os.environ, {'NOMINATIM_SEARCH_URL': 'https://nominatim.example/search'}, clear=False),
                patch('backend.openStreet.integrations.facilityProviders.httpx.HTTPTransport') as factory,
                patch.object(self.provider, 'sleep', lambda _: None, create=True),
            ):
                transport = factory.return_value.__enter__.return_value
                transport.handle_request.return_value = httpx.Response(503, request=httpx.Request('GET', 'https://nominatim.example/search'))
                with self.assertRaises(LookupProblem) as error:
                    geocode_destination('私密測試地名', 25, 121)
                self.assertEqual(error.exception.code, 'GEOCODER_UNAVAILABLE')
                self.assertNotIn('私密測試地名', str(error.exception))
            self.provider._cache.clear()
            with (
                patch.dict(os.environ, {'NOMINATIM_SEARCH_URL': 'http://127.0.0.1/search'}, clear=False),
                patch('backend.openStreet.integrations.facilityProviders.httpx.HTTPTransport') as invalid_factory,
            ):
                with self.assertRaises(LookupProblem):
                    geocode_destination('測試地點', 25, 121)
                invalid_factory.assert_not_called()
            self.assertNotIn('私密測試地名', stream.getvalue())
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
