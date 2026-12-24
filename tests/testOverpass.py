"""Overpass 主、備用服務與暫停機制；外部請求全部用假資料。"""
import time
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend.openStreet.integrations import facilityProviders as providers

AROUND = "(24.0,120.0,24.1,120.1)"


def reply(status=200, url=providers.OVERPASS_URL):
    return httpx.Response(status, json={"elements": []}, request=httpx.Request("POST", url))


class OverpassTests(TestCase):
    def setUp(self):
        for store in (providers._cache, providers._failures, providers._paused):
            store.clear()
            self.addCleanup(store.clear)

    def post(self, outcomes):
        """outcomes：網址 → 狀態碼或例外。回傳假的 httpx.post。"""
        def fake(url, **kwargs):
            self.assertIn("AI-Fitness-Coach", kwargs["headers"]["User-Agent"])
            outcome = outcomes[url]
            if isinstance(outcome, Exception):
                raise outcome
            return reply(outcome, url)
        return patch.object(providers.httpx, "post", side_effect=fake)

    def urls(self, mock):
        return [call.args[0] for call in mock.call_args_list]

    def test_backup_is_used_only_when_main_fails(self):
        main, backup = providers.OVERPASS_URL, providers.OVERPASS_BACKUP_URL
        with self.post({main: 200, backup: 200}) as post:
            self.assertFalse(providers.overpass_facilities(AROUND)[3])
            self.assertEqual(self.urls(post), [main])
        providers._cache.clear()
        with self.post({main: httpx.ConnectTimeout("x"), backup: 200}) as post:
            self.assertTrue(providers.overpass_facilities(AROUND)[3])
            self.assertEqual(self.urls(post), [main, backup])

    def test_paused_services_get_no_requests_for_any_area(self):
        down = {providers.OVERPASS_URL: httpx.ConnectTimeout("x"), providers.OVERPASS_BACKUP_URL: 504}
        with self.post(down) as post:
            with self.assertRaises(httpx.HTTPError):
                providers.overpass_facilities(AROUND)
            start = time.monotonic()
            with self.assertRaises(ValueError):
                providers.overpass_facilities("(25.0,121.0,25.1,121.1)")
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(post.call_count, 2)

    def test_rate_limit_and_refusal_pause_longer_than_outage(self):
        for status, pause in ((429, providers.REFUSED_PAUSE), (403, providers.REFUSED_PAUSE),
                              (406, providers.REFUSED_PAUSE), (503, providers.UNREACHABLE_PAUSE)):
            providers._paused.clear()
            providers._cache.clear()
            providers._failures.clear()
            with self.post({providers.OVERPASS_URL: status, providers.OVERPASS_BACKUP_URL: 200}):
                providers.overpass_facilities(AROUND)
            left = providers._paused[providers.OVERPASS_URL] - time.monotonic()
            self.assertAlmostEqual(left, pause, delta=5, msg=status)

    def test_service_returns_after_the_pause(self):
        providers._paused[providers.OVERPASS_URL] = time.monotonic() - 1
        with self.post({providers.OVERPASS_URL: 200}) as post:
            providers.overpass_facilities(AROUND)
        self.assertEqual(self.urls(post), [providers.OVERPASS_URL])
