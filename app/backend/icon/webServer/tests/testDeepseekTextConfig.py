import json
import os
import sys
import types
import unittest
from unittest.mock import patch

import httpx
import backend.icon.webServer.app as server


class DeepSeekTextConfigTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)

    async def test_deepseek_routes_use_provider_settings(self):
        calls = []

        class Response:
            def raise_for_status(self): pass
            def json(self): return {"choices": [{"message": {"content": "你好。"}}]}
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"你好。"}}]}'
                yield 'data: [DONE]'

        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, url, **kwargs):
                calls.append((url, kwargs))
                return Response()
            def stream(self, method, url, **kwargs):
                calls.append((url, kwargs))
                return Response()

        class Speech:
            def __init__(self, *args): pass
            async def stream(self): yield {"type": "audio", "data": b"audio"}

        env = {"EDGE_TTS_ENABLED": "true", "S2S_LLM_PROVIDER": " DeepSeek ", "DEEPSEEK_API_KEY": "test-key", "LLM_BASE_URL": "https://generic.invalid", "LLM_MODEL": "generic", "OPENAI_API_KEY": "generic-key"}
        with patch.dict(os.environ, env, clear=True), patch.object(server.importlib.util, "find_spec", return_value=object()), patch.object(server.httpx, "AsyncClient", return_value=Provider()), patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=Speech)}):
            self.assertTrue((await self.client.get("/api/config")).json()["textFallbackReady"])
            for path in ("/api/text-reply", "/api/text-reply-stream"):
                response = await self.client.post(path, json={"text": "hello"})
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("test-key", response.text)
            self.assertEqual(json.loads(response.text.splitlines()[-1]), {"type": "done"})
        for url, kwargs in calls:
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(kwargs["headers"], {"Authorization": "Bearer test-key"})
            self.assertEqual(kwargs["json"]["model"], "deepseek-flash")
            self.assertNotIn("test-key", json.dumps(kwargs["json"]))
        self.assertEqual(len(calls), 2)

    async def test_model_override_and_blank_default(self):
        for model, expected in ((" custom-model ", "custom-model"), (" ", "deepseek-flash")):
            with self.subTest(model=model), patch.dict(os.environ, {"S2S_LLM_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "test-key", "DEEPSEEK_MODEL": model}, clear=True):
                self.assertEqual(server._resolve_text_llm_config()[1], expected)

    async def test_unknown_provider_or_missing_deepseek_key_is_not_ready(self):
        generic = {"LLM_BASE_URL": "https://generic.invalid", "LLM_MODEL": "model", "OPENAI_API_KEY": "generic-key"}
        for provider, key in (("deepseek", ""), ("unknown", "test-key")):
            with self.subTest(provider=provider), patch.dict(os.environ, {**generic, "S2S_LLM_PROVIDER": provider, "DEEPSEEK_API_KEY": key}, clear=True), patch.object(server.importlib.util, "find_spec", return_value=object()):
                config = await self.client.get("/api/config")
                self.assertFalse(config.json()["textFallbackReady"])
                for path in ("/api/text-reply", "/api/text-reply-stream"):
                    response = await self.client.post(path, json={"text": "hello"})
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn("generic-key", response.text)
                    self.assertNotIn("test-key", response.text)
