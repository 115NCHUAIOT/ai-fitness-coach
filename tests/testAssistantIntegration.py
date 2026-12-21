"""Local route checks for the assistant and map integration."""
import os
import tempfile
from unittest.mock import patch
from unittest import TestCase

os.environ.update(
    AMY_PASS="",
    AVATAR_URL="",
    BLOCKCHAIN_PUBLIC_SUMMARY_URL="",
    LIVETALKING_URL="",
    LLM_BASE_URL="",
    LLM_MODEL="",
    LOAD_BALANCER_URL="",
    OPENAI_API_KEY="",
    S2S_LLM_PROVIDER="",
    SPEECH_TO_SPEECH_URL="",
)

from fastapi.testclient import TestClient

from backend.main import app
from backend import auth
from tests.authFixtures import seed_auth_session, whitelist_file


class AssistantIntegrationTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            'AUTH_DB_PATH': tmp.name + '/auth.db',
            'AUTH_WHITELIST_PATH': whitelist_file(tmp.name),
            'AUTH_SECRET': 't' * 32,
            'GMAIL_USER': 'test@gmail.com',
            'GMAIL_APP_PASSWORD': 'test',
            'AUTH_COOKIE_SECURE': 'false',
            'AUTH_PUBLIC_ORIGIN': '',
            'FOOD_DATABASE_PATH': tmp.name + '/food.db',
            'NUTRITION_DB': 'sqlite',
            'NUTRITION_SQLITE_PATH': tmp.name + '/nutrition.db',
            'NUTRITION_LOCAL_SYNC_ENABLED': 'false',
        })
        env.start()
        self.addCleanup(env.stop)

    def test_assistant_and_map_assets(self):
        with TestClient(app) as client:
            client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
            assistant = client.get('/')
            self.assertEqual(assistant.status_code, 200)
            self.assertIn('id="avatar-card"', assistant.text)
            self.assertIn('class="fitness-panel"', assistant.text)
            self.assertEqual(client.get('/src/main.js').status_code, 200)
            panel_js = client.get('/fitnessPanel.js')
            panel_css = client.get('/styles/fitnessPanel.css')
            self.assertEqual(panel_js.status_code, 200)
            self.assertIn('fitness-conversation-text', panel_js.text)
            self.assertEqual(panel_css.status_code, 200)
            self.assertIn('.fitness-panel', panel_css.text)
            self.assertEqual(
                client.get('/vendor/openai-realtime-agents.umd.js').status_code,
                200,
            )
            map_page = client.get('/map.html')
            self.assertEqual(map_page.status_code, 200)
            self.assertIn('/map-assets/src/pages/outdoors.js', map_page.text)
            self.assertEqual(client.get('/map-assets/src/pages/outdoors.js').status_code, 200)
            self.assertEqual(client.get('/map-assets/vendor/leaflet/leaflet.css').status_code, 200)
            areas = client.get('/api/v1/areas')
            self.assertEqual(areas.status_code, 200)
            self.assertTrue(areas.json()['data']['items'])
