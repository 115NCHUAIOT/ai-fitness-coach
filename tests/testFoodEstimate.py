import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import auth
from backend.foodCaleries.repositories.foodDb import initialize_food_db
from backend.main import app
from tests.authFixtures import seed_auth_session, whitelist_file


class FoodEstimateTests(unittest.TestCase):
    def test_estimate_and_missing_reference(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            'FOOD_DATABASE_PATH': directory + '/food.db',
            'NUTRITION_DB': 'sqlite', 'NUTRITION_SQLITE_PATH': directory + '/nutrition.db',
            'NUTRITION_LOCAL_SYNC_ENABLED': 'false',
            'AUTH_DB_PATH': directory + '/auth.db',
            'AUTH_WHITELIST_PATH': whitelist_file(directory),
            'AUTH_SECRET': 't' * 32,
            'AUTH_PUBLIC_ORIGIN': '',
            'AUTH_COOKIE_SECURE': 'false',
        }):
            initialize_food_db()
            with TestClient(app, headers={'origin': 'http://testserver'}) as client:
                client.cookies.set(auth.COOKIE, seed_auth_session('test@gmail.com'))
                response = client.post('/api/v1/coach/food-estimate', json={'food': '白飯', 'grams': 200})
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertEqual(data['nutrients']['kcal'], 366)
                self.assertEqual(data['nutrients']['protein_g'], 6.2)
                self.assertIn('TFDA', data['source'])
                missing = client.post('/api/v1/coach/food-estimate', json={'food': '不存在的食品', 'grams': 100})
                self.assertEqual(missing.json()['status'], 'not_found')
                invalid = client.post('/api/v1/coach/food-estimate', json={'food': '白飯', 'grams': -1})
                self.assertEqual(invalid.status_code, 422)
