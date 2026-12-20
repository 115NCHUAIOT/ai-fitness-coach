import asyncio
import base64
import io
import math
import sys
import types
from queue import Queue
from threading import Event

import av
import numpy as np
import pytest

from cancel_scope import CancelScope
from pipeline_messages import AUDIO_RESPONSE_DONE, EndOfResponse, LLMResponseChunk, TTSInput
from LLM.lm_output_processor import LMOutputProcessor
from api.openai_realtime.service import RealtimeService
from openai.types.realtime import SessionUpdateEvent
from TTS.edge_tts_handler import EdgeTTSHandler, _collect_audio, _decode_pcm


def mp3_tone():
    output = io.BytesIO()
    with av.open(output, mode='w', format='mp3') as container:
        stream = container.add_stream('mp3', rate=24000)
        stream.layout = 'mono'
        samples = (np.sin(np.arange(2400) * (2 * math.pi * 440 / 24000)) * 16000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format='s16', layout='mono')
        frame.sample_rate = 24000
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return output.getvalue()


def test_decodes_mp3_to_16khz_pcm():
    pcm = _decode_pcm(mp3_tone())
    samples = np.frombuffer(pcm, dtype='<i2')
    assert 1400 <= len(samples) <= 2000
    assert np.max(np.abs(samples.astype(np.int32))) > 1000


def test_pipeline_blocks_and_end_marker(monkeypatch):
    audio = mp3_tone()
    class FakeCommunicate:
        def __init__(self, text, voice):
            assert text == '測試'
            assert voice == 'zh-TW-HsiaoChenNeural'
        async def stream(self):
            yield {'type': 'audio', 'data': audio}
    monkeypatch.setitem(sys.modules, 'edge_tts', types.SimpleNamespace(Communicate=FakeCommunicate))
    handler = EdgeTTSHandler(Event(), Queue(), Queue(), setup_args=(Event(),))
    chunks = list(handler.process(TTSInput(text='測試')))
    assert chunks and all(isinstance(chunk, bytes) and len(chunk) <= 1024 for chunk in chunks)
    assert b''.join(chunks) == _decode_pcm(audio)
    assert list(handler.process(EndOfResponse())) == [AUDIO_RESPONSE_DONE]


def test_cancellation_stops_pending_request(monkeypatch):
    closed = []
    class FakeCommunicate:
        def __init__(self, *_): pass
        async def stream(self):
            try:
                await asyncio.sleep(30)
                yield {'type': 'audio', 'data': b'late'}
            finally:
                closed.append(True)
    monkeypatch.setitem(sys.modules, 'edge_tts', types.SimpleNamespace(Communicate=FakeCommunicate))
    scope = CancelScope()
    async def run():
        task = asyncio.create_task(_collect_audio('測試', 'voice', scope, scope.generation))
        await asyncio.sleep(0.02)
        scope.cancel()
        return await asyncio.wait_for(task, 1)
    assert asyncio.run(run()) == b''
    assert closed == [True]


def test_empty_audio_fails(monkeypatch):
    class FakeCommunicate:
        def __init__(self, *_): pass
        async def stream(self):
            if False:
                yield {}
    monkeypatch.setitem(sys.modules, 'edge_tts', types.SimpleNamespace(Communicate=FakeCommunicate))
    with pytest.raises(RuntimeError, match='no audio'):
        asyncio.run(_collect_audio('測試', 'voice', None, None))


def test_queued_text_is_not_sent_after_interruption(monkeypatch):
    class UnexpectedRequest:
        def __init__(self, *_):
            raise AssertionError('stale text must not be sent')
    monkeypatch.setitem(sys.modules, 'edge_tts', types.SimpleNamespace(Communicate=UnexpectedRequest))
    scope = CancelScope()
    processor = LMOutputProcessor(Event(), Queue(), Queue(), setup_kwargs={'cancel_scope': scope})
    pending = list(processor.process(LLMResponseChunk(text='舊回覆')))[0]
    scope.cancel()
    handler = EdgeTTSHandler(Event(), Queue(), Queue(), setup_args=(Event(),),
                             setup_kwargs={'cancel_scope': scope})
    assert list(handler.process(pending)) == []


def test_generated_pcm_flows_through_realtime_output(monkeypatch):
    audio = mp3_tone()
    class FakeCommunicate:
        def __init__(self, *_): pass
        async def stream(self):
            yield {'type': 'audio', 'data': audio}
    monkeypatch.setitem(sys.modules, 'edge_tts', types.SimpleNamespace(Communicate=FakeCommunicate))
    handler = EdgeTTSHandler(Event(), Queue(), Queue(), setup_args=(Event(),))
    service = RealtimeService()
    session = service.register()
    try:
        service.handle_session_update(session, SessionUpdateEvent.model_validate({
            'type': 'session.update', 'session': {'type': 'realtime',
                'audio': {'output': {'format': {'type': 'audio/pcm', 'rate': 24000}}}},
        }))
        pcm = b''.join(handler.process(TTSInput(text='測試')))
        events = service.encode_audio_chunk(session, pcm)
        delta = next(event for event in events if event.type == 'response.output_audio.delta')
        decoded = base64.b64decode(delta.delta)
        assert abs(len(decoded) - len(pcm) * 1.5) <= 4
        assert np.max(np.abs(np.frombuffer(decoded, dtype='<i2').astype(np.int32))) > 1000
    finally:
        service.unregister(session)
