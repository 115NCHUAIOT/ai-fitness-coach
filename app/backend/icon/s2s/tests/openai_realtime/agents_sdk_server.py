"""Loopback-only integration fixture using the production realtime WebSocket app.

HTTP controls emulate the model pipeline; this module is not a production server.
"""
import asyncio
import json
import math
import struct
import socket
from pathlib import Path
from queue import Queue
from threading import Event

import uvicorn
from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from api.openai_realtime.events import AssistantTextEvent, SpeechStartedEvent, SpeechStoppedEvent, TranscriptionCompletedEvent
from api.openai_realtime.service import RealtimeService
from api.openai_realtime.websocket_router import create_app
from cancel_scope import CancelScope
from pipeline_messages import AUDIO_RESPONSE_DONE

prompts, incoming, outgoing, text = Queue(), Queue(), Queue(), Queue()
listening, playing, stop = Event(), Event(), Event()
listening.set()
cancel = CancelScope()
service = RealtimeService(text_prompt_queue=prompts, should_listen=listening)
app = create_app(service, incoming, outgoing, text, listening, playing, cancel, stop)
web = Path(__file__).resolve().parents[5] / 'webUI' / 'icon'
bundle = web / 'node_modules/@openai/agents-realtime/dist/bundle/openai-realtime-agents.umd.js'
input_chunks = 0
response_requests = 0
test_audio = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 16000))) for i in range(2400))


def connection():
    if not service.connection_ids:
        raise HTTPException(409, 'No active realtime session')
    return service._state(service.connection_ids[0])


@app.get('/test/sdk-page', response_class=HTMLResponse)
def sdk_page():
    return '<!doctype html><script src="/test/sdk.js"></script>'


@app.get('/test/sdk.js')
def sdk_bundle():
    return FileResponse(bundle, media_type='text/javascript')


@app.get('/test/state')
def state():
    global input_chunks, response_requests
    while not incoming.empty():
        item = incoming.get_nowait()
        if isinstance(item, tuple):
            input_chunks += 1
    while not prompts.empty():
        prompts.get_nowait()
        response_requests += 1
    st = connection()
    session = st.runtime_config.session
    audio = session.audio
    return {'instructions': session.instructions, 'voice': audio.output.voice,
            'turnDetection': getattr(audio.input.turn_detection, 'type', None),
            'inputRate': audio.input.format.rate, 'outputRate': audio.output.format.rate,
            'tools': [tool.name for tool in (session.tools or [])],
            'inputChunks': input_chunks, 'responseRequests': response_requests,
            'inResponse': st.in_response,
            'toolOutputs': [m['output'] for m in st.runtime_config.chat.buffer
                            if m.get('type') == 'function_call_output']}


@app.post('/test/voice')
async def voice():
    connection()
    text.put(SpeechStartedEvent())
    text.put(SpeechStoppedEvent(duration_s=1))
    text.put(TranscriptionCompletedEvent(transcript='hello'))
    await asyncio.sleep(.1)
    outgoing.put(test_audio)
    await asyncio.sleep(.1)
    text.put(AssistantTextEvent(text='Hello'))
    await asyncio.sleep(.1)
    outgoing.put(AUDIO_RESPONSE_DONE)
    return {'ok': True}


@app.post('/test/start-audio')
def start_audio():
    connection()
    outgoing.put(test_audio)
    return {'ok': True}


@app.post('/test/barge-in')
def barge_in():
    connection()
    text.put(SpeechStartedEvent())
    return {'ok': True}


@app.post('/test/settle-audio')
def settle_audio():
    connection()
    outgoing.put(AUDIO_RESPONSE_DONE)
    return {'ok': True}


@app.post('/test/tool')
def tool():
    connection()
    text.put(AssistantTextEvent(text='', tools=[{'call_id': 'call_sdk', 'name': 'lookup', 'arguments': {'query': 'sdk'}}]))
    outgoing.put(AUDIO_RESPONSE_DONE)
    return {'ok': True}


@app.post('/test/finish-response')
def finish_response():
    connection()
    outgoing.put(AUDIO_RESPONSE_DONE)
    return {'ok': True}


async def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        if task.done():
            await task
            raise RuntimeError('Test server stopped before startup')
        await asyncio.sleep(0.01)
    print(json.dumps({'http': f'http://127.0.0.1:{port}', 'ws': f'ws://127.0.0.1:{port}/v1/realtime'}), flush=True)
    await task


if __name__ == '__main__':
    asyncio.run(main())
