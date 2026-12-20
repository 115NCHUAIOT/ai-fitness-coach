import unittest
from unittest.mock import patch

import httpx
import backend.icon.webServer.app as server


class PublicSummaryConfigTest(unittest.IsolatedAsyncioTestCase):
    async def get_config(self, url):
        value = server._public_summary_url(url)
        with patch.multiple(
            server, BLOCKCHAIN_PUBLIC_SUMMARY_URL=value, AUTH_PASS=""
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server.app), base_url="http://testserver"
            ) as client:
                response = await client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        return response

    async def test_credentials_never_appear_in_config(self):
        cases = {
            "https://summary.example/api/v1/integration/public-summary?token=dummy-query-token":
                ("dummy-query-token",),
            "https://dummy-user:dummy-password@summary.example/":
                ("dummy-user", "dummy-password"),
        }
        for url, private_values in cases.items():
            with self.subTest(url=url):
                response = await self.get_config(url)
                self.assertEqual(response.json()["blockchainPublicSummaryUrl"], "")
                for value in private_values:
                    self.assertNotIn(value, response.text)

    async def test_invalid_urls_are_empty(self):
        for url in (
            "",
            "https://summary.example/#private-fragment",
            "https://summary.example/?",
            "https://summary.example/#",
            "https://@summary.example/",
            "https://summary.example/other",
            "https://summary.example/api/v1/integration/public-summary/",
            "https://summary.example:99999/",
            "https://[::1]extra/",
            "http://summary.example/",
            "http://localhost.example/",
            "http://127.1/",
            "http://localhost\\@summary.example/",
            "ftp://localhost/",
        ):
            with self.subTest(url=url):
                response = await self.get_config(url)
                self.assertEqual(response.json()["blockchainPublicSummaryUrl"], "")

    async def test_valid_https_and_loopback_urls_are_exposed(self):
        for url in (
            "https://summary.example",
            "https://summary.example/",
            "https://summary.example:8443/api/v1/integration/public-summary",
            "http://localhost:8080/",
            "http://127.0.0.1:8080/api/v1/integration/public-summary",
            "http://[::1]:8080/",
        ):
            with self.subTest(url=url):
                response = await self.get_config(url)
                self.assertEqual(response.json()["blockchainPublicSummaryUrl"], url)
