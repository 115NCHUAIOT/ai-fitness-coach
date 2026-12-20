"""Optional WebRTC transport for the existing realtime session handler."""
import asyncio
import base64
import json
import time
from fractions import Fraction

from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import MediaStreamError
from av import AudioFrame, AudioResampler
from fastapi import WebSocketDisconnect

from api.openai_realtime.utils import resample


class OutputTrack(AudioStreamTrack):
    def __init__(self):
        super().__init__()
        self.buffer = bytearray()
        self.started = None
        self.samples = 0

    def append(self, pcm: bytes, rate: int):
        self.buffer.extend(resample(pcm, rate, 48000))

    async def recv(self):
        if self.started is None:
            self.started = time.monotonic()
        else:
            await asyncio.sleep(max(0, self.started + self.samples / 48000 - time.monotonic()))
        size = 960 * 2
        data = bytes(self.buffer[:size])
        del self.buffer[:size]
        data += bytes(size - len(data))
        frame = AudioFrame(format="s16", layout="mono", samples=960)
        frame.planes[0].update(data)
        frame.sample_rate = 48000
        frame.pts = self.samples
        frame.time_base = Fraction(1, 48000)
        self.samples += 960
        return frame


class PeerSocket:
    """Present a data channel as the JSON socket consumed by the router."""
    scope = {"subprotocols": []}

    def __init__(self, service):
        self.service = service
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.output = OutputTrack()
        self.pc.addTrack(self.output)
        self.incoming = asyncio.Queue()
        self.channel = None
        self.pending = []
        self.tasks = set()
        self.closed = False
        self.pc.on("datachannel", self._on_channel)
        self.pc.on("track", self._on_track)
        self.pc.on("connectionstatechange", self._on_state)
        self._spawn(self._connection_timeout())

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def _on_channel(self, channel):
        self.channel = channel
        @channel.on("open")
        def opened():
            for event in self.pending:
                channel.send(event)
            self.pending.clear()
        @channel.on("message")
        def message(data):
            try:
                value = json.loads(data)
                if isinstance(value, dict):
                    if value.get("type") == "response.cancel":
                        self.output.buffer.clear()
                    self.incoming.put_nowait(value)
            except (ValueError, TypeError):
                pass
        @channel.on("close")
        def closed():
            self.incoming.put_nowait(None)

    def _on_track(self, track):
        if track.kind == "audio":
            self._spawn(self._receive_audio(track))

    async def _receive_audio(self, track):
        converter = AudioResampler(format="s16", layout="mono", rate=16000)
        try:
            while True:
                frame = await track.recv()
                for converted in converter.resample(frame):
                    pcm = bytes(converted.planes[0])[:converted.samples * 2]
                    if not self.service.connection_ids:
                        continue
                    state = self.service._state(self.service.connection_ids[0])
                    audio = state.runtime_config.session.audio
                    rate = getattr(audio.input.format, "rate", None) if audio and audio.input else None
                    pcm = resample(pcm, 16000, rate or 16000)
                    self.incoming.put_nowait({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})
        except (MediaStreamError, asyncio.CancelledError):
            pass

    async def _connection_timeout(self):
        await asyncio.sleep(30)
        if self.pc.connectionState not in {"connected", "closed"}:
            self.incoming.put_nowait(None)

    async def _on_state(self):
        if self.pc.connectionState in {"failed", "closed", "disconnected"}:
            self.incoming.put_nowait(None)

    async def accept(self, **kwargs):
        pass

    async def receive_json(self):
        value = await self.incoming.get()
        if value is None:
            raise WebSocketDisconnect()
        return value

    async def send_json(self, event):
        if event.get("type") == "response.output_audio.delta":
            if self.service.connection_ids:
                state = self.service._state(self.service.connection_ids[0])
                params = state.current_response_params
                fmt = params.audio.output.format if params and params.audio and params.audio.output else None
                audio = state.runtime_config.session.audio
                rate = getattr(fmt, "rate", None) or (getattr(audio.output.format, "rate", None) if audio and audio.output else None) or 16000
                self.output.append(base64.b64decode(event["delta"]), rate)
            return
        if event.get("type") == "response.done" and event.get("response", {}).get("status") == "cancelled":
            self.output.buffer.clear()
        data = json.dumps(event)
        if self.channel and self.channel.readyState == "open":
            self.channel.send(data)
        else:
            self.pending.append(data)

    async def close(self, **kwargs):
        if self.closed:
            return
        self.closed = True
        self.incoming.put_nowait(None)
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*list(self.tasks), return_exceptions=True)
        self.output.stop()
        await self.pc.close()

    async def answer(self, sdp):
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        await self.pc.setLocalDescription(await self.pc.createAnswer())
        return self.pc.localDescription.sdp
