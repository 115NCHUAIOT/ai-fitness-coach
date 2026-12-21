import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect
from backend import auth
from backend import main as main_module
from backend.main import AuthGate, app
from tests.authFixtures import whitelist_file


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {'AUTH_WHITELIST_PATH': whitelist_file(self.tmp.name),
            'AUTH_PUBLIC_ORIGIN': '',
            'FOOD_DATABASE_PATH': self.tmp.name + '/food.db',
            'NUTRITION_DB': 'sqlite', 'NUTRITION_SQLITE_PATH': self.tmp.name + '/nutrition.db',
            'NUTRITION_LOCAL_SYNC_ENABLED': 'false'})
        self.env.start()
        self.addCleanup(self.env.stop)
        auth._AVATAR_EMAIL_CHECKS.clear()
        self.client = TestClient(app, headers={'origin': 'http://testserver'})
        self.addCleanup(self.client.close)




    def test_public_site_has_no_password_login(self):
        self.assertEqual(self.client.get('/api/config').status_code, 200)
        self.assertEqual(self.client.get('/auth/status').status_code, 404)
        self.assertEqual(self.client.get('/login').status_code, 404)
        self.assertEqual(self.client.get('/logout').status_code, 404)

    def test_public_api_and_personal_profile_boundary(self):
        self.assertEqual(self.client.get('/api/config').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/me').status_code, 401)

    def test_public_config_exposes_only_the_authenticated_proxy_url(self):
        import importlib

        web_server = importlib.import_module('backend.icon.webServer.app')
        with patch.object(web_server, 'SPEECH_TO_SPEECH_URL', 'wss://upstream.invalid/private'), patch.object(
            web_server, 'PUBLIC_REALTIME_URL', 'wss://cyb.hackmad.net/v1/realtime'
        ):
            response = self.client.get('/api/config')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['s2sUrl'], '')
        self.assertEqual(response.json()['realtimeUrl'], 'wss://cyb.hackmad.net/v1/realtime')
        self.assertNotIn('upstream.invalid', response.text)

    def test_mutations_reject_untrusted_origin(self):
        response = self.client.post('/api/config', headers={'origin': 'http://evil'}, json={})
        self.assertEqual(response.status_code, 403)


    def test_personal_food_and_nutrition_routes_remain_closed_without_identity(self):
        self.assertEqual(self.client.get('/api/v1/me').status_code, 401)
        self.assertEqual(self.client.get('/api/v1/food/reference').status_code, 401)
        self.assertEqual(self.client.get('/api/nutrition/context?day=2026-12-20').status_code, 401)


    def test_api_schema_docs_are_not_public(self):
        for path in ('/openapi.json', '/docs', '/redoc'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)






    def test_main_lifespan_initializes_only_the_configured_local_databases(self):
        from pathlib import Path

        food_db = self.tmp.name + '/lifespan-food.db'
        nutrition_db = self.tmp.name + '/lifespan-nutrition.db'
        with patch.dict(os.environ, {
            'FOOD_DATABASE_PATH': food_db,
            'NUTRITION_DB': 'sqlite',
            'NUTRITION_SQLITE_PATH': nutrition_db,
        }):
            with TestClient(app) as client:
                self.assertEqual(client.get('/healthz').status_code, 200)
        self.assertTrue(Path(food_db).is_file())
        self.assertTrue(Path(nutrition_db).is_file())

    def test_avatar_endpoints_require_allowlisted_email(self):
        self.assertEqual(self.client.post('/api/avatar/lipsync').status_code, 403)
        allowed = self.client.post('/auth/avatar-status', json={'email': 'test@gmail.com'})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json(), {'avatarAllowed': True})
        self.assertIn('avatar_grant=', allowed.headers.get('set-cookie', ''))
        self.assertNotEqual(self.client.post('/api/avatar/lipsync').status_code, 403)
        denied = self.client.post('/auth/avatar-status', json={'email': 'other@gmail.com'})
        self.assertEqual(denied.json(), {'avatarAllowed': False})
        self.assertEqual(self.client.post('/api/avatar/lipsync').status_code, 403)

    def test_websocket_requires_same_origin(self):
        with self.assertRaises(WebSocketDisconnect) as disconnected:
            with self.client.websocket_connect('/v1/realtime', headers={'origin': 'http://evil'}):
                pass
        self.assertEqual(disconnected.exception.code, 1008)

    def test_auth_gate_allows_public_same_origin_websocket(self):
        async def authenticated_endpoint(websocket):
            await websocket.accept()
            await websocket.send_text('public')
            await websocket.close()

        websocket_app = AuthGate(Starlette(routes=[WebSocketRoute('/ws', authenticated_endpoint)]))
        client = TestClient(websocket_app)
        with client.websocket_connect('/ws', headers={'origin': 'http://testserver'}) as websocket:
            self.assertEqual(websocket.receive_text(), 'public')
        client.close()

    def test_realtime_websocket_has_a_global_concurrency_cap(self):
        async def waiting_endpoint(websocket):
            await websocket.accept()
            try:
                await websocket.receive_text()
            except WebSocketDisconnect:
                pass

        websocket_app = AuthGate(Starlette(routes=[WebSocketRoute('/v1/realtime', waiting_endpoint)]))
        client = TestClient(websocket_app)
        with patch('backend.main.MAX_REALTIME_WS_CONNECTIONS', 1):
            with client.websocket_connect('/v1/realtime', headers={'origin': 'http://testserver'}):
                with self.assertRaises(WebSocketDisconnect) as disconnected:
                    with client.websocket_connect('/v1/realtime', headers={'origin': 'http://testserver'}):
                        pass
                self.assertEqual(disconnected.exception.code, 1013)
            with client.websocket_connect('/v1/realtime', headers={'origin': 'http://testserver'}):
                pass
        client.close()

    def test_public_api_rate_limits_are_per_client_and_window(self):
        with main_module._RATE_LIMIT_LOCK:
            main_module._RATE_LIMIT_BUCKETS.clear()
        limit, window = main_module._RATE_LIMITS['/api/search']
        for _ in range(limit):
            self.assertTrue(main_module._allow_rate_limited_request('/api/search', '198.51.100.1', now=100))
        self.assertFalse(main_module._allow_rate_limited_request('/api/search', '198.51.100.1', now=100))
        self.assertTrue(main_module._allow_rate_limited_request('/api/search', '198.51.100.2', now=100))
        self.assertTrue(main_module._allow_rate_limited_request('/api/search', '198.51.100.1', now=100 + window))
        with main_module._RATE_LIMIT_LOCK:
            main_module._RATE_LIMIT_BUCKETS.clear()





    def test_avatar_allowlist_check_is_not_a_login_session(self):
        response = self.client.post('/auth/avatar-status', json={'email': 'test@gmail.com'})
        self.assertEqual(response.json(), {'avatarAllowed': True})
        cookie = response.headers['set-cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertNotIn('test@gmail.com', cookie)
        self.assertEqual(self.client.get('/api/v1/me').status_code, 401)

    def test_avatar_email_check_rate_limit(self):
        for _ in range(auth._AVATAR_EMAIL_CHECK_LIMIT):
            response = self.client.post('/auth/avatar-status', json={'email': 'visitor@example.net'})
            self.assertEqual(response.status_code, 200)
        response = self.client.post('/auth/avatar-status', json={'email': 'visitor@example.net'})
        self.assertEqual(response.status_code, 429)

    def test_avatar_grant_is_signed_and_expires(self):
        from types import SimpleNamespace

        token = auth._issue_avatar_grant(now=100)
        request = SimpleNamespace(cookies={auth.AVATAR_GRANT_COOKIE: token})
        self.assertTrue(auth.avatar_grant_valid(request, now=101))
        self.assertFalse(auth.avatar_grant_valid(request, now=100 + auth.AVATAR_GRANT_MAX_AGE))
        request.cookies[auth.AVATAR_GRANT_COOKIE] = token + 'tampered'
        self.assertFalse(auth.avatar_grant_valid(request, now=101))
