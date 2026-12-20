import unittest
from unittest.mock import patch

from backend.coach.runAssistMcp import preview_running_facilities
from backend.openStreet.services.routes import LookupProblem


class RunAssistTests(unittest.TestCase):
    def test_radius_weather_and_facility_counts_use_requested_distance(self):
        places = [{'kind': 'wc', 'point': [24.12, 120.67], 'distance': 200},
                  {'kind': 'shop', 'point': [24.121, 120.674], 'distance': 400}]
        weather = {'condition': '晴天', 'temperature_c': 24, 'precipitation_mm': 0}
        with patch('backend.coach.runAssistMcp.current_weather', return_value=weather), \
             patch('backend.coach.runAssistMcp._search', return_value=(places, 'test')) as search:
            result = preview_running_facilities(24.1211, 120.6743, 2.0)
        self.assertEqual(result['radius_m'], 1000)
        self.assertEqual(result['weather'], weather)
        self.assertEqual(result['counts'], {'total': 2, 'toilets': 1, 'shops': 1})
        self.assertEqual(search.call_args.args[4], 1000)
        self.assertEqual(search.call_args.args[0]['radius'], 1150)

    def test_provider_failures_are_not_reported_as_good_weather_or_empty_results(self):
        failure = LookupProblem('UNAVAILABLE', 'unavailable', 503)
        with patch('backend.coach.runAssistMcp.current_weather', side_effect=failure), \
             patch('backend.coach.runAssistMcp._search', side_effect=failure):
            result = preview_running_facilities(24.1211, 120.6743, 4.0)
        self.assertEqual(result['radius_m'], 2000)
        self.assertIsNone(result['weather'])
        self.assertIsNone(result['places'])
        self.assertIn('暫時無法取得', result['facilities_error'])

    def test_rejects_non_finite_coordinates(self):
        with self.assertRaises(ValueError):
            preview_running_facilities(float('nan'), 120.0, 2.0)
