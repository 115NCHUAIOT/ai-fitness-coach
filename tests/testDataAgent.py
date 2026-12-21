import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import auth
from backend.main import app
from tests.authFixtures import seed_auth_session, whitelist_file


class DataAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            'AUTH_DB_PATH': self.tmp.name + '/auth.db',
            'AUTH_WHITELIST_PATH': whitelist_file(self.tmp.name),
            'AUTH_SECRET': 't' * 32,
            'AUTH_PUBLIC_ORIGIN': '',
            'FOOD_DATABASE_PATH': self.tmp.name + '/food.db',
            'NUTRITION_DB': 'sqlite',
            'NUTRITION_SQLITE_PATH': self.tmp.name + '/nutrition.db',
            'NUTRITION_LOCAL_SYNC_ENABLED': 'false',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(app, headers={'origin': 'http://testserver'})
        self.client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        self.addCleanup(self.client.close)

    def test_missing_key_does_not_stop_the_website(self):
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': '', 'DEEPSEEK_API_KEY_FILE': ''}):
            response = self.client.post('/api/v1/coach/data-intent', json={'text': '附近的天氣'})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(self.client.get('/').status_code, 200)

    def test_selection_sends_only_text_and_accepts_only_known_empty_tools(self):
        calls = []

        class Response:
            def raise_for_status(self): pass
            def json(self):
                return {'choices': [{'message': {'tool_calls': [
                    {'function': {'name': 'get_current_weather', 'arguments': '{}'}},
                    {'function': {'name': 'find_nearby_facilities', 'arguments': '{}'}},
                    {'function': {'name': 'get_current_weather', 'arguments': '{}'}},
                    {'function': {'name': 'unknown', 'arguments': '{}'}},
                    {'function': {'name': 'show_food', 'arguments': '{"url":"https://evil.invalid"}'}},
                ]}}]}

        class FakeClient:
            def __init__(self, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, url, **kwargs):
                calls.append((url, kwargs))
                return Response()

        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-secret', 'DEEPSEEK_BASE_URL': 'https://example.invalid', 'DEEPSEEK_MODEL': 'test-model'}), patch('backend.coach.dataAgent.httpx.AsyncClient', FakeClient):
            response = self.client.post('/api/v1/coach/data-intent', json={'text': '附近天氣和設施'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'tools': ['get_current_weather', 'find_nearby_facilities']})
        url, payload = calls[0]
        self.assertEqual(url, 'https://example.invalid/chat/completions')
        self.assertEqual(payload['json']['messages'][-1], {'role': 'user', 'content': '附近天氣和設施'})
        self.assertNotIn('test-secret', response.text)
        self.assertNotIn('test-secret', str(payload['json']))
        self.assertEqual(self.client.post('/api/v1/coach/data-intent', headers={'origin': 'http://evil'}, json={'text': 'hi'}).status_code, 403)

    def test_invalid_tool_response_is_reported_as_unavailable(self):
        class Response:
            def raise_for_status(self): pass
            def json(self): return {'choices': [{'message': {'tool_calls': [{'function': {'name': 'show_food', 'arguments': '{'}}]}}]}
        class FakeClient:
            def __init__(self, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, *args, **kwargs): return Response()
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-secret'}), patch('backend.coach.dataAgent.httpx.AsyncClient', FakeClient):
            response = self.client.post('/api/v1/coach/data-intent', json={'text': '飲食'})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('test-secret', response.text)

    def test_structured_actions_are_bounded_and_preserve_context(self):
        requests = []
        class Response:
            def raise_for_status(self): pass
            def json(self): return {'choices': [{'message': {'tool_calls': [
                {'function': {'name': 'calculate_food', 'arguments': '{"food":"白飯","grams":100}'}},
                {'function': {'name': 'select_running_destination', 'arguments': '{"index":-1}'}},
                {'function': {'name': 'plan_running_route', 'arguments': '{"distance_km":200}'}},
            ]}}]}
        class FakeClient:
            def __init__(self, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, *args, **kwargs):
                requests.append(kwargs['json'])
                return Response()
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-secret'}), patch('backend.coach.dataAgent.httpx.AsyncClient', FakeClient):
            response = self.client.post('/api/v1/coach/data-intent', json={'text': '100 克', 'history': ['白飯多少熱量']})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'tools': ['calculate_food'], 'tool_arguments': {'calculate_food': {'food': '白飯', 'grams': 100}}})
        self.assertIn('白飯多少熱量', requests[0]['messages'][-1]['content'])
        self.assertIn('100 克', requests[0]['messages'][-1]['content'])
