import pytest
import asyncio

from backend.icon.webServer.expressionStream import ExpressionParser


def test_split_tags_are_whitelisted_and_never_spoken():
    parser = ExpressionParser()
    events = []
    for piece in ['你好<expr', 'ession:happy>世', '界<expression:angry>!', '<expression:sad', '>再見<broken']:
        events.extend(parser.feed(piece))
    events.extend(parser.finish())
    assert events == [('text', '你好'), ('expression', 'happy'), ('text', '世'), ('text', '界'), ('text', '!'), ('expression', 'sad'), ('text', '再見')]


@pytest.mark.asyncio
async def test_sentence_audio_is_emitted_before_later_model_tokens():
    from backend.icon.webServer.expressionStream import stream_segments
    calls = []
    async def tokens():
        yield '<expression:happy>你好。'
        yield '再見！'
    async def synth(text):
        calls.append(text)
        return 'audio-' + text
    result = [event async for event in stream_segments(tokens(), synth)]
    assert [e['value'] for e in result if e['type'] == 'audio'] == ['audio-你好。', 'audio-再見！']


@pytest.mark.asyncio
async def test_model_continues_during_tts_and_audio_carries_sentence_expression():
    from backend.icon.webServer.expressionStream import stream_segments
    second_token = asyncio.Event()
    async def tokens():
        yield '<expression:happy>你好。'
        yield '<expression:sad>再見。'
        second_token.set()
    async def synth(text):
        await asyncio.wait_for(second_token.wait(), timeout=0.5)
        return 'audio-' + text
    result = [event async for event in stream_segments(tokens(), synth)]
    assert [(e['value'], e['expression'], e['segment']) for e in result if e['type'] == 'audio'] == [
        ('audio-你好。', 'happy', 0), ('audio-再見。', 'sad', 1)]


@pytest.mark.asyncio
async def test_closing_stream_cancels_inflight_synthesis():
    from backend.icon.webServer.expressionStream import stream_segments
    started, cancelled = asyncio.Event(), asyncio.Event()
    async def tokens():
        yield '你好。'
        await asyncio.Event().wait()
    async def synth(_text):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
    stream = stream_segments(tokens(), synth)
    assert (await anext(stream))['type'] == 'text'
    await asyncio.wait_for(started.wait(), 1)
    await stream.aclose()
    assert cancelled.is_set()
