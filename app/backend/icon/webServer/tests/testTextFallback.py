import unittest
import os
import sys
import types
from unittest.mock import patch

import httpx
import backend.icon.webServer.app as server


class TextFallbackTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://testserver")
        self.addAsyncCleanup(self.client.aclose)

    async def test_missing_configuration_is_safe_and_actionable(self):
        with patch.object(server, "_text_fallback_ready", return_value=False):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://testserver") as client:
                config = await client.get("/api/config")
                response = await client.post("/api/text-reply", json={"text": "你好"})
        self.assertFalse(config.json()["textFallbackReady"])
        self.assertEqual(response.status_code, 503)
        self.assertIn("設定", response.json()["detail"])

    async def test_success_uses_server_settings_and_edge_voice(self):
        calls = []
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, url, **kwargs):
                calls.append((url, kwargs))
                return httpx.Response(200, json={"choices": [{"message": {"content": "  您好  "}}]}, request=httpx.Request("POST", url))
        class Speech:
            def __init__(self, text, voice): calls.append((text, voice))
            async def stream(self): yield {"type": "audio", "data": b"sound"}
        env = {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_MODEL": "model", "OPENAI_API_KEY": "secret-test-value"}
        with patch.dict(os.environ, env), patch.object(server, "_text_fallback_ready", return_value=True), patch.object(server.httpx, "AsyncClient", return_value=Provider()), patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=Speech)}):
            response = await self.client.post("/api/text-reply", json={"text": "你好", "character": "xiaoye"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"text": "您好", "audio": "c291bmQ="})
        self.assertNotIn("secret-test-value", response.text)
        self.assertEqual(calls[0][0], "https://example.invalid/v1/chat/completions")
        self.assertGreaterEqual(calls[0][1]["json"]["max_tokens"], 128)
        self.assertEqual(calls[0][1]["json"]["thinking"], {"type": "disabled"})
        messages = calls[0][1]["json"]["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("小夜", messages[0]["content"])
        self.assertIn("繁體中文", messages[0]["content"])
        self.assertEqual(messages[1], {"role": "user", "content": "你好"})
        self.assertEqual(calls[1], ("您好", "zh-TW-HsiaoChenNeural"))

    async def test_male_character_uses_male_edge_voice(self):
        calls = []
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, url, **kwargs):
                return httpx.Response(200, json={"choices": [{"message": {"content": "你好"}}]}, request=httpx.Request("POST", url))
        class Speech:
            def __init__(self, text, voice): calls.append(voice)
            async def stream(self): yield {"type": "audio", "data": b"sound"}
        env = {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_MODEL": "model", "OPENAI_API_KEY": "key"}
        with patch.dict(os.environ, env, clear=True), patch.object(server, "_text_fallback_ready", return_value=True), patch.object(server.httpx, "AsyncClient", return_value=Provider()), patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=Speech)}):
            response = await self.client.post("/api/text-reply", json={"text": "你好", "character": "zian"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, ["zh-TW-YunJheNeural"])

    async def test_invalid_input_and_provider_failure_do_not_leak(self):
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, *args, **kwargs): raise RuntimeError("secret provider body")
        env = {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_MODEL": "model", "OPENAI_API_KEY": "secret-test-value"}
        with patch.dict(os.environ, env), patch.object(server, "_text_fallback_ready", return_value=True), patch.object(server.httpx, "AsyncClient", return_value=Provider()):
            for text in ("", "x" * 2001, 123):
                response = await self.client.post("/api/text-reply", json={"text": text})
                self.assertEqual(response.status_code, 400)
            response = await self.client.post("/api/text-reply", content=b"x" * 16385)
            self.assertEqual(response.status_code, 413)
            response = await self.client.post("/api/text-reply", json={"text": "hello"})
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("secret", response.text)

    async def test_readiness_only_exposes_boolean_and_requires_dependency(self):
        env = {"EDGE_TTS_ENABLED": "true", "LLM_BASE_URL": "https://private.invalid/v1", "LLM_MODEL": "private-model", "OPENAI_API_KEY": "private-key"}
        with patch.dict(os.environ, env, clear=True), patch.object(server.importlib.util, "find_spec", return_value=None):
            response = await self.client.get("/api/config")
            self.assertFalse(response.json()["textFallbackReady"])
            for value in (env["LLM_BASE_URL"], env["LLM_MODEL"], env["OPENAI_API_KEY"]): self.assertNotIn(value, response.text)
        with patch.dict(os.environ, env, clear=True), patch.object(server.importlib.util, "find_spec", return_value=object()):
            self.assertTrue(server._text_fallback_ready())

    async def test_empty_reply_and_tts_failure_are_safe(self):
        class Provider:
            content = ""
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def post(self, url, **kwargs):
                return httpx.Response(200, json={"choices": [{"message": {"content": self.content}}]}, request=httpx.Request("POST", url))
        class Speech:
            def __init__(self, *args): pass
            async def stream(self):
                raise RuntimeError("private tts response")
                yield
        provider = Provider()
        env = {"LLM_BASE_URL": "https://example.invalid/v1", "LLM_MODEL": "model", "OPENAI_API_KEY": "key"}
        with patch.dict(os.environ, env), patch.object(server, "_text_fallback_ready", return_value=True), patch.object(server.httpx, "AsyncClient", return_value=provider), patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=Speech)}):
            for content in ("", "hello"):
                provider.content = content
                response = await self.client.post("/api/text-reply", json={"text": "hello"})
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("private", response.text)

    async def test_streaming_route_sends_clean_text_expression_and_sentence_audio(self):
        self.assertIn("/api/text-reply-stream", [route.path for route in server.app.routes])
        class Response:
            def raise_for_status(self): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"<expression:hap"}}]}'
                yield 'data: {"choices":[{"delta":{"content":"py>你好。"}}]}'
                yield 'data: [DONE]'
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def stream(self, *args, **kwargs):
                assert kwargs['json']['stream'] is True
                prompt = kwargs['json']['messages'][0]['content']
                assert '回答開頭' in prompt and '必須' in prompt
                return Response()
        class Speech:
            def __init__(self, text, voice):
                assert text == '你好。'
            async def stream(self): yield {'type': 'audio', 'data': b'sound'}
        env = {'LLM_BASE_URL': 'https://example.invalid/v1', 'LLM_MODEL': 'model', 'OPENAI_API_KEY': 'test'}
        with patch.dict(os.environ, env), patch.object(server, '_text_fallback_ready', return_value=True), patch.object(server.httpx, 'AsyncClient', return_value=Provider()), patch.dict(sys.modules, {'edge_tts': types.SimpleNamespace(Communicate=Speech)}):
            response = await self.client.post('/api/text-reply-stream', json={'text': 'hi'})
        import json
        self.assertEqual(response.status_code, 200)
        self.assertEqual([json.loads(line) for line in response.text.splitlines()], [
            {'type': 'text', 'value': '你好。'},
            {'type': 'audio', 'value': 'c291bmQ=', 'expression': 'happy', 'segment': 0}, {'type': 'done'}])

    async def test_stream_errors_are_safe_and_never_emit_done(self):
        import json
        class Response:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def raise_for_status(self): pass
            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"<expression:sad>失敗。"}}]}'
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def stream(self, *args, **kwargs): return Response()
        class Speech:
            def __init__(self, *args): pass
            async def stream(self):
                raise RuntimeError('private error')
                yield
        env = {'LLM_BASE_URL': 'https://example.invalid/v1', 'LLM_MODEL': 'model', 'OPENAI_API_KEY': 'test'}
        with patch.dict(os.environ, env), patch.object(server, '_text_fallback_ready', return_value=True), patch.object(server.httpx, 'AsyncClient', return_value=Provider()), patch.dict(sys.modules, {'edge_tts': types.SimpleNamespace(Communicate=Speech)}):
            response = await self.client.post('/api/text-reply-stream', json={'text': 'hi'})
        self.assertEqual([json.loads(line) for line in response.text.splitlines()], [{'type': 'text', 'value': '失敗。'}, {'type': 'error'}])
        self.assertNotIn('private', response.text)

    async def test_stream_provider_failure_emits_only_safe_error(self):
        import json
        class Provider:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def stream(self, *args, **kwargs): raise RuntimeError('private upstream failure')
        env = {'LLM_BASE_URL': 'https://example.invalid/v1', 'LLM_MODEL': 'model', 'OPENAI_API_KEY': 'test'}
        with patch.dict(os.environ, env), patch.object(server, '_text_fallback_ready', return_value=True), patch.object(server.httpx, 'AsyncClient', return_value=Provider()), patch.dict(sys.modules, {'edge_tts': types.SimpleNamespace()}):
            response = await self.client.post('/api/text-reply-stream', json={'text': 'hi'})
        self.assertEqual([json.loads(line) for line in response.text.splitlines()], [{'type': 'error'}])
        self.assertNotIn('private', response.text)
