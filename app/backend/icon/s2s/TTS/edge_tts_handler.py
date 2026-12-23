"""Optional Edge TTS output for the 16 kHz mono PCM pipeline.

Text is sent to Microsoft's online speech service. Each text segment is
collected and decoded as a complete MP3 before yielding audio blocks.
"""
from __future__ import annotations

import asyncio
import io
import os
import time

from baseHandler import BaseHandler
from cancel_scope import CancelScope
from pipeline_messages import AUDIO_RESPONSE_DONE, EndOfResponse, TTSInput

MAX_MP3_BYTES = 8 * 1024 * 1024


async def _collect_audio(text: str, voice: str, scope: CancelScope | None, generation: int | None) -> bytes:
    import edge_tts

    async def collect() -> bytes:
        audio = bytearray()
        async for message in edge_tts.Communicate(text, voice).stream():
            if message['type'] == 'audio':
                audio.extend(message['data'])
                if len(audio) > MAX_MP3_BYTES:
                    raise ValueError('Edge TTS response exceeds audio size limit')
        if not audio:
            raise RuntimeError('Edge TTS returned no audio')
        return bytes(audio)

    task = asyncio.create_task(collect())
    try:
        deadline = time.monotonic() + 30
        while not task.done():
            if scope is not None and generation is not None and scope.is_stale(generation):
                return b''
            if time.monotonic() >= deadline:
                raise TimeoutError('Edge TTS request timed out')
            await asyncio.wait({task}, timeout=0.1)
        return await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _decode_pcm(audio: bytes, sample_rate: int = 16000) -> bytes:
    import av

    result = bytearray()
    with av.open(io.BytesIO(audio), format='mp3') as container:
        resampler = av.AudioResampler(format='s16', layout='mono', rate=sample_rate)
        for frame in container.decode(audio=0):
            for decoded in resampler.resample(frame):
                result.extend(decoded.to_ndarray().tobytes())
        for decoded in resampler.resample(None):
            result.extend(decoded.to_ndarray().tobytes())
    if not result:
        raise RuntimeError('Edge TTS audio could not be decoded')
    return bytes(result)


class EdgeTTSHandler(BaseHandler[TTSInput | EndOfResponse]):
    def setup(self, should_listen, cancel_scope: CancelScope | None = None):
        self.should_listen = should_listen
        self.cancel_scope = cancel_scope
        self.voice = os.environ.get('EDGE_TTS_VOICE', 'zh-TW-HsiaoChenNeural')
        # Fail at startup rather than silently dropping speech at runtime.
        import edge_tts  # noqa: F401
        import av  # noqa: F401

    def process(self, input: TTSInput | EndOfResponse):
        tts_input = input
        if isinstance(tts_input, EndOfResponse):
            yield AUDIO_RESPONSE_DONE
            return
        generation = tts_input.generation
        if self.cancel_scope and generation is None:
            generation = self.cancel_scope.generation
        if self.cancel_scope and generation is not None and self.cancel_scope.is_stale(generation):
            return
        session_voice = None
        if tts_input.response and tts_input.response.audio and tts_input.response.audio.output:
            session_voice = tts_input.response.audio.output.voice
        if not session_voice and tts_input.runtime_config:
            session_voice = tts_input.runtime_config.session.audio.output.voice
        voice = (os.environ.get('EDGE_TTS_MALE_VOICE', 'zh-TW-YunJheNeural')
                 if session_voice == 'TTS/ref_audio.wav' else self.voice)
        audio = asyncio.run(_collect_audio(tts_input.text, voice, self.cancel_scope, generation))
        if not audio or (self.cancel_scope and generation is not None and self.cancel_scope.is_stale(generation)):
            return
        pcm = _decode_pcm(audio)
        for offset in range(0, len(pcm), 1024):
            if self.cancel_scope and generation is not None and self.cancel_scope.is_stale(generation):
                return
            yield pcm[offset:offset + 1024]
        if not tts_input.runtime_config:
            self.should_listen.set()
