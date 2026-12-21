import os
import re
import stat
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect
from backend import auth
from backend.main import AuthGate, app
from tests.authFixtures import seed_auth_session, whitelist_file


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {'AUTH_DB_PATH': self.tmp.name + '/auth.db',
            'AUTH_WHITELIST_PATH': whitelist_file(self.tmp.name), 'AUTH_SECRET': 't' * 32,
            'GMAIL_USER': 'test@gmail.com', 'GMAIL_APP_PASSWORD': 'test-password',
            'AUTH_COOKIE_SECURE': 'false', 'AUTH_PUBLIC_ORIGIN': '',
            'FOOD_DATABASE_PATH': self.tmp.name + '/food.db',
            'NUTRITION_DB': 'sqlite', 'NUTRITION_SQLITE_PATH': self.tmp.name + '/nutrition.db',
            'NUTRITION_LOCAL_SYNC_ENABLED': 'false'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(app, headers={'origin': 'http://testserver'})
        self.addCleanup(self.client.close)

    def code(self):
        with patch.object(auth.smtplib, 'SMTP_SSL') as smtp:
            r = self.client.post('/auth/request-code', json={'email': 'test@gmail.com'})
            self.assertEqual(r.status_code, 200)
            msg = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
            match = re.search(r'\b[0-9]{8}\b', msg.get_content())
            assert match is not None
            return match.group()

    def verify(self, code):
        return self.client.post('/auth/verify', json={'email': 'test@gmail.com', 'code': code})

    def test_fail_closed_and_origin(self):
        for content in ('', 'user@example.org'):
            with self.subTest(content=content):
                whitelist_file(self.tmp.name, content)
                # Empty files and malformed entries must never permit login.
                if not content:
                    from pathlib import Path
                    Path(os.environ['AUTH_WHITELIST_PATH']).write_text('', encoding='utf-8')
                self.assertEqual(self.client.get('/auth/status').status_code, 503)
                self.assertEqual(self.client.get('/').status_code, 200)
                self.assertEqual(self.client.post('/api/avatar/lipsync').status_code, 401)
        whitelist_file(self.tmp.name)
        with patch.dict(os.environ, {'AUTH_WHITELIST_PATH': self.tmp.name + '/missing.txt'}):
            self.assertEqual(self.client.get('/auth/status').status_code, 503)
        with patch.dict(os.environ, {'AUTH_SECRET': 'short'}):
            self.assertEqual(self.client.get('/auth/status').status_code, 503)
        with patch.object(auth, '_send') as send:
            self.assertEqual(self.client.post('/auth/request-code', json={'email': 'other@gmail.com'}).status_code, 200)
            send.assert_not_called()
        self.assertEqual(self.client.post('/auth/request-code', json={'email': 'test@gmail.com.evil'}).status_code, 400)
        self.assertEqual(self.client.post('/auth/verify', json={'email': 'other@gmail.com', 'code': '12345678'}).status_code, 401)
        self.assertEqual(self.client.post('/auth/request-code', headers={'origin': 'http://evil'}, json={'email': 'test@gmail.com'}).status_code, 403)
        with patch.dict(os.environ, {'AUTH_PUBLIC_ORIGIN': 'https://coach.example'}):
            self.assertTrue(auth.origin_allowed('https://coach.example', 'http', 'coach.example'))
            self.assertFalse(auth.origin_allowed('https://other.example', 'http', 'coach.example'))

    def test_email_only_login_cannot_create_session(self):
        response = self.client.post('/auth/login', json={'email': 'test@gmail.com'})
        self.assertNotEqual(response.status_code, 200)
        self.assertNotIn('set-cookie', response.headers)
        self.assertFalse(self.client.get('/auth/status').json()['authenticated'])

    def test_dynamic_endpoints_and_websocket_require_session(self):
        for path in ('/api/config', '/api/v1/me'):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.post('/api/config', json={}).status_code, 401)
        with self.assertRaises(WebSocketDisconnect) as disconnected:
            with self.client.websocket_connect('/v1/realtime', headers={'origin': 'http://testserver'}):
                pass
        self.assertEqual(disconnected.exception.code, 1008)

    def test_public_config_exposes_only_the_authenticated_proxy_url(self):
        import importlib

        web_server = importlib.import_module('backend.icon.webServer.app')
        self.client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        with patch.object(web_server, 'SPEECH_TO_SPEECH_URL', 'wss://upstream.invalid/private'), patch.object(
            web_server, 'PUBLIC_REALTIME_URL', 'wss://api.demo.hackmad.net/v1/realtime'
        ):
            response = self.client.get('/api/config')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['s2sUrl'], '')
        self.assertEqual(response.json()['realtimeUrl'], 'wss://api.demo.hackmad.net/v1/realtime')
        self.assertNotIn('upstream.invalid', response.text)

    def test_authenticated_mutations_reject_untrusted_origin(self):
        self.client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        response = self.client.post('/api/config', headers={'origin': 'http://evil'}, json={})
        self.assertEqual(response.status_code, 403)

    def test_public_origin_requires_explicit_session_secret(self):
        with patch.dict(os.environ, {'AUTH_SECRET': '', 'AUTH_PUBLIC_ORIGIN': 'https://demo.hackmad.net'}):
            self.assertEqual(self.client.get('/auth/status').status_code, 503)

    def test_distinct_email_owners(self):
        whitelist_file(self.tmp.name, 'test@gmail.com', 'other@gmail.com')
        owners = []
        for email in ('test@gmail.com', 'other@gmail.com'):
            self.client.cookies.set(auth.COOKIE, seed_auth_session(email))
            owners.append(self.client.get('/api/v1/me').json()['data']['user_id'])
        self.assertEqual(owners, ['test@gmail.com', 'other@gmail.com'])

    def test_unauthenticated_html_is_available_and_login_page_remains_available(self):
        response = self.client.get('/', headers={'accept': 'text/html'}, follow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertIn('avatar-access', response.text)
        page = self.client.get('/login')
        self.assertEqual(page.status_code, 200)
        self.assertIn('lang="zh-Hant-TW"', page.text)
        self.assertIn('驗證碼', page.text)
        self.assertIn('/auth/request-code', page.text)
        self.assertNotIn('/auth/login', page.text)
        self.assertNotIn('<title', page.text.lower())
        self.assertEqual(page.headers['cache-control'], 'no-store')

    def test_api_schema_docs_are_not_public(self):
        for path in ('/openapi.json', '/docs', '/redoc'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_auth_database_file_is_private(self):
        auth.init_auth_db()
        if os.name != 'nt':
            mode = stat.S_IMODE(os.stat(os.environ['AUTH_DB_PATH']).st_mode)
            self.assertEqual(mode, 0o600)

    def test_login_logout_replay(self):
        code = self.code()
        self.assertEqual(self.verify('invalid').status_code, 401)
        response = self.verify(code)
        self.assertEqual(response.status_code, 200)
        self.assertIn('httponly', response.headers['set-cookie'].lower())
        self.assertIn('samesite=strict', response.headers['set-cookie'].lower())
        self.assertTrue(self.client.get('/auth/status').json()['authenticated'])
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.verify(code).status_code, 401)
        token = self.client.cookies[auth.COOKIE]
        self.assertEqual(self.client.post('/auth/logout').status_code, 200)
        self.client.cookies.set(auth.COOKIE, token)
        self.assertFalse(self.client.get('/auth/status').json()['authenticated'])

    def test_cookie_domain_is_configurable(self):
        code = self.code()
        with patch.dict(os.environ, {'AUTH_COOKIE_DOMAIN': '.demo.hackmad.net'}):
            response = self.verify(code)
        self.assertEqual(response.status_code, 200)
        self.assertIn('domain=.demo.hackmad.net', response.headers['set-cookie'].lower())

    def test_session_email_returns_only_a_live_allowlisted_identity(self):
        from types import SimpleNamespace

        token = seed_auth_session('test@gmail.com')
        request = SimpleNamespace(cookies={auth.COOKIE: token})
        self.assertEqual(auth.session_email(request), 'test@gmail.com')
        self.assertIsNone(auth.session_email(SimpleNamespace(cookies={})))

    def test_food_and_nutrition_apis_are_scoped_to_authenticated_email(self):
        from unittest.mock import AsyncMock

        from backend.foodCaleries.repositories.foodDb import initialize_food_db
        from backend.nutrtion.nutritionCore.db import initialize_local

        food_db = self.tmp.name + '/food.db'
        nutrition_db = self.tmp.name + '/nutrition.db'
        with patch.dict(os.environ, {
            'FOOD_DATABASE_PATH': food_db,
            'NUTRITION_DB': 'sqlite',
            'NUTRITION_SQLITE_PATH': nutrition_db,
        }):
            initialize_food_db()
            initialize_local()
            self.assertEqual(self.client.get('/api/v1/food/reference').status_code, 401)
            self.assertEqual(self.client.get('/api/v1/food/reference', headers={'Authorization': 'Bearer demo-token-yunrou'}).status_code, 401)
            token = seed_auth_session('test@gmail.com')
            self.client.cookies.set(auth.COOKIE, token)

            me = self.client.get('/api/v1/me')
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json()['data']['user_id'], 'test@gmail.com')
            self.assertEqual(self.client.get('/api/v1/food/reference').status_code, 200)
            self.assertEqual(self.client.get('/food/food.html').status_code, 200)
            self.assertEqual(self.client.get('/food/src/pages/food.js').status_code, 200)
            self.assertEqual(self.client.get('/vendor/katex/katex.min.js').status_code, 200)

            with patch('backend.coach.api.plan_run', new_callable=AsyncMock) as plan_run:
                plan_run.return_value = {'distance_km': 3.12, 'weather': {'source': 'fixture'}}
                route = self.client.post('/api/v1/coach/run-plans/preview', json={
                    'lat': 25.0, 'lon': 121.5, 'distance_km': 3.0,
                })
            self.assertEqual(route.status_code, 200)
            self.assertEqual(route.json()['data']['distance_km'], 3.12)

            with patch('backend.nutrtion.nutritionCore.api.call_tool', new_callable=AsyncMock) as call_tool:
                call_tool.return_value = {'day': '2026-12-20', 'missing_records': True}
                response = self.client.get('/api/nutrition/context?day=2026-12-20')
            self.assertEqual(response.status_code, 200)
            call_tool.assert_awaited_once_with('test@gmail.com', 'get_nutrition_context', {'day': '2026-12-20'})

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
        self.assertEqual(self.client.post('/api/avatar/lipsync').status_code, 401)
        self.assertEqual(self.client.post('/api/livetalking/offer', json={}).status_code, 401)
        self.client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        self.assertNotEqual(self.client.post('/api/avatar/lipsync').status_code, 401)
        self.assertEqual(self.client.post('/api/livetalking/offer', json={}).status_code, 400)
        whitelist_file(self.tmp.name, 'other@gmail.com')
        self.assertEqual(self.client.post('/api/avatar/lipsync').status_code, 401)

    def test_websocket_requires_same_origin(self):
        self.client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        with self.assertRaises(WebSocketDisconnect) as disconnected:
            with self.client.websocket_connect('/v1/realtime', headers={'origin': 'http://evil'}):
                pass
        self.assertEqual(disconnected.exception.code, 1008)

    def test_auth_gate_allows_valid_websocket_session(self):
        async def authenticated_endpoint(websocket):
            await websocket.accept()
            await websocket.send_text('authenticated')
            await websocket.close()

        websocket_app = AuthGate(Starlette(routes=[WebSocketRoute('/ws', authenticated_endpoint)]))
        client = TestClient(websocket_app)
        client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
        with client.websocket_connect('/ws', headers={'origin': 'http://testserver'}) as websocket:
            self.assertEqual(websocket.receive_text(), 'authenticated')
        client.close()

    def test_secure_cookie_default(self):
        code = self.code()
        with patch.dict(os.environ, {'AUTH_COOKIE_SECURE': ''}):
            response = self.verify(code)
        self.assertIn('secure', response.headers['set-cookie'].lower())

    def test_cookie_follows_request_scheme_when_not_configured(self):
        with patch.dict(os.environ):
            os.environ.pop('AUTH_COOKIE_SECURE', None)
            http_response = self.verify(self.code())
            self.assertNotIn('secure', http_response.headers['set-cookie'].lower())

            code = self.code()
            with TestClient(app, base_url='https://testserver', headers={'origin': 'https://testserver'}) as https_client:
                https_response = https_client.post('/auth/verify', json={'email': 'test@gmail.com', 'code': code})
            self.assertIn('secure', https_response.headers['set-cookie'].lower())


    def test_expiry_attempts_rate(self):
        with patch.object(auth.time, 'time', return_value=100000) as clock:
            code = self.code()
            clock.return_value += auth.CODE_TTL
            self.assertEqual(self.verify(code).status_code, 401)
            code = self.code()
            wrong = '99999999' if code != '99999999' else '00000000'
            for _ in range(auth.MAX_ATTEMPTS):
                self.assertEqual(self.verify(wrong).status_code, 401)
            self.assertEqual(self.verify(code).status_code, 401)
            for _ in range(auth.RATE_LIMIT - 2):
                self.code()
            self.assertEqual(self.client.post('/auth/request-code', json={'email': 'test@gmail.com'}).status_code, 429)
            token = seed_auth_session('test@gmail.com', expires_at=int(clock.return_value) + 1)
            self.client.cookies.set(auth.COOKIE, token)
            self.assertTrue(self.client.get('/auth/status').json()['authenticated'])
            clock.return_value += 1
            self.assertFalse(self.client.get('/auth/status').json()['authenticated'])
