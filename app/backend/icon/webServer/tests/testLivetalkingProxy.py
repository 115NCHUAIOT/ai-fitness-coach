import unittest
from typing import cast
from unittest.mock import patch

import httpx
import backend.icon.webServer.app as server


class LiveTalkingProxyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_proxy_requests_and_local_restriction(self):
        calls = []
        async def upstream(request):
            calls.append(request)
            if request.url.path == "/offer":
                return httpx.Response(200, json={"sdp": "answer", "type": "answer", "sessionid": "abc"})
            return httpx.Response(200, json={"code": 0})
        original_client = httpx.AsyncClient
        def client_factory(**kwargs):
            return original_client(transport=httpx.MockTransport(upstream), **kwargs)
        with patch.object(server, "LIVETALKING_URL", "http://127.0.0.1:8010"), patch.object(server.httpx, "AsyncClient", client_factory):
            offer = await self.client.post('/api/livetalking/offer', json={"type": "offer", "sdp": "offer"})
            audio = await self.client.post('/api/livetalking/audio?sessionid=abc', content=b'WAV')
            interrupt = await self.client.post('/api/livetalking/interrupt', json={"sessionid": "abc"})
        self.assertEqual([offer.status_code, audio.status_code, interrupt.status_code], [200, 200, 200])
        self.assertEqual([r.url.path for r in calls], ['/offer', '/humanaudio', '/interrupt_talk'])
        self.assertIn(b'WAV', calls[1].content)
        self.assertIn(b'abc', calls[1].content)
        with patch.object(server, "LIVETALKING_URL", "http://example.com:8010"):
            self.assertEqual((await self.client.post('/api/livetalking/offer', json={"type": "offer", "sdp": "offer"})).status_code, 404)

    async def test_upstream_error_and_audio_limit(self):
        async def fail(request):
            return httpx.Response(200, json={"code": 1, "msg": "failed"})
        original_client = httpx.AsyncClient
        with patch.object(server, "LIVETALKING_URL", "http://localhost:8010"), patch.object(server.httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(fail), **kw)):
            response = await self.client.post('/api/livetalking/interrupt', json={"sessionid": "abc"})
            self.assertEqual(response.status_code, 503)
            with patch.object(server, "AVATAR_MAX_AUDIO_BYTES", 2):
                self.assertEqual((await self.client.post('/api/livetalking/audio?sessionid=abc', content=b'WAV')).status_code, 413)


class AvatarLipsyncUploadLimitTest(unittest.IsolatedAsyncioTestCase):
    class StreamingRequest:
        def __init__(self, headers, chunks):
            self.headers = headers
            self.chunks = chunks
            self.consumed = []

        async def stream(self):
            for chunk in self.chunks:
                self.consumed.append(chunk)
                yield chunk

    async def test_oversized_content_length_rejected_before_stream_read(self):
        request = self.StreamingRequest({"content-length": "5"}, [b"must not read"])
        with patch.object(server, "AVATAR_URL", "http://127.0.0.1:8000"),\
                patch.object(server, "AVATAR_MAX_AUDIO_BYTES", 4):
            with self.assertRaises(server.HTTPException) as raised:
                await server.avatar_lipsync(cast(server.Request, request))
        self.assertEqual(raised.exception.status_code, 413)
        self.assertEqual(request.consumed, [])

    async def test_stream_overrun_stops_at_first_excessive_chunk(self):
        request = self.StreamingRequest({}, [b"ab", b"cde", b"must not read"])
        with patch.object(server, "AVATAR_URL", "http://127.0.0.1:8000"),\
                patch.object(server, "AVATAR_MAX_AUDIO_BYTES", 4):
            with self.assertRaises(server.HTTPException) as raised:
                await server.avatar_lipsync(cast(server.Request, request))
        self.assertEqual(raised.exception.status_code, 413)
        self.assertEqual(request.consumed, [b"ab", b"cde"])
