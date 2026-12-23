import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app


class DataAgentTests(unittest.TestCase):
    def test_server_no_longer_accepts_deepseek_key_for_tool_selection(self):
        client = TestClient(app, headers={'origin': 'http://testserver'})
        self.addCleanup(client.close)
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'server-side-secret'}):
            response = client.post('/api/v1/coach/data-intent', json={'text': '附近的天氣'})
        self.assertEqual(response.status_code, 405)
        self.assertNotIn('server-side-secret', response.text)
