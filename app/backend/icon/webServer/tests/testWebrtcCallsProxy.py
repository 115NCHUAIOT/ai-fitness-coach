import unittest
from unittest.mock import patch

import httpx
import backend.icon.webServer.app as server


class WebRTCCallsProxyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://test"
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_calls_forwards_offer_only_to_pinned_realtime_url(self):
        requests = []

        async def upstream(request):
            requests.append(request)
            return httpx.Response(
                201,
                content=b"v=0\r\nanswer",
                headers={
                    "content-type": "application/sdp",
                    "location": "https://s2s.example/v1/realtime/calls/call_1",
                },
            )

        original_client = httpx.AsyncClient

        def client_factory(**kwargs):
            return original_client(transport=httpx.MockTransport(upstream), **kwargs)

        with (
            patch.object(server, "SPEECH_TO_SPEECH_URL", "wss://s2s.example/v1/realtime"),
            patch.object(server.httpx, "AsyncClient", client_factory),
        ):
            response = await self.client.post(
                "/api/calls?target=http://127.0.0.1:1/secret",
                content=b"v=0\r\noffer",
                headers={"content-type": "application/sdp"},
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.content, b"v=0\r\nanswer")
        self.assertEqual(response.headers["content-type"], "application/sdp")
        self.assertEqual(
            response.headers["location"],
            "https://s2s.example/v1/realtime/calls/call_1",
        )
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            str(requests[0].url), "https://s2s.example/v1/realtime/calls"
        )
        self.assertEqual(requests[0].content, b"v=0\r\noffer")

    async def test_calls_is_disabled_without_a_pinned_url(self):
        with patch.object(server, "SPEECH_TO_SPEECH_URL", ""):
            response = await self.client.post(
                "/api/calls", content=b"offer", headers={"content-type": "application/sdp"}
            )
        self.assertEqual(response.status_code, 404)
