"""WebRTC audio (Opus) between one browser and the server: one outgoing track per receiver, one incoming microphone.

Signalling goes over the WebSocket ("rtc_offer" -> "rtc_answer"); ICE uses host candidates only -- no STUN/TURN, so
nothing leaves the LAN/VPN. Without aiortc installed, `AVAILABLE` is False and audio stays on the WebSocket as PCM.
"""
from __future__ import annotations

import asyncio
import collections
import fractions
import logging
import time

import numpy as np

logger = logging.getLogger("web_trx.rtc")

try:
    import av
    from aiortc import (
        MediaStreamTrack,
        RTCConfiguration,
        RTCPeerConnection,
        RTCRtpSender,
        RTCSessionDescription,
    )
    from aiortc.codecs.opus import OpusEncoder
    from aiortc.mediastreams import MediaStreamError

    AVAILABLE = True
except ImportError:
    AVAILABLE = False

RATE = 48_000
FRAME = 960                      # 20 ms
PREBUFFER = int(RATE * 0.04)     # samples collected before playout starts (after an underrun again)
MAX_BUFFER = int(RATE * 0.30)    # more than this: the oldest audio is dropped (clock drift, a stalled loop)
RECEIVERS = (1, 2)
TIME_BASE = fractions.Fraction(1, RATE)


class PlayoutBuffer:
    """48 kHz stereo int16 between the receiver's chunks and the 20 ms packets."""

    def __init__(self):
        self._chunks: collections.deque = collections.deque()
        self._size = 0
        self._playing = False
        self.dropped = 0

    def push(self, stereo: np.ndarray) -> None:
        """`stereo`: int16, shape (n, 2)."""
        if not len(stereo):
            return
        self._chunks.append(stereo)
        self._size += len(stereo)
        while self._size > MAX_BUFFER and len(self._chunks) > 1:
            old = self._chunks.popleft()
            self._size -= len(old)
            self.dropped += len(old)

    def pop(self, n: int = FRAME) -> np.ndarray | None:
        if not self._playing:
            if self._size < PREBUFFER:
                return None
            self._playing = True
        if self._size < n:
            if self._size == 0:
                self._playing = False
                return None
            out = np.zeros((n, 2), dtype=np.int16)  # the end of an over: what is left, then silence
            rest = np.concatenate(list(self._chunks))
            out[:len(rest)] = rest
            self._chunks.clear()
            self._size = 0
            return out
        parts, need = [], n
        while need:
            chunk = self._chunks[0]
            if len(chunk) <= need:
                parts.append(self._chunks.popleft())
                need -= len(chunk)
            else:
                parts.append(chunk[:need])
                self._chunks[0] = chunk[need:]
                need = 0
        self._size -= n
        return np.concatenate(parts)


if AVAILABLE:

    class RxTrack(MediaStreamTrack):
        kind = "audio"

        def __init__(self):
            super().__init__()
            self.buffer = PlayoutBuffer()
            self._resamplers: dict[tuple[int, int], object] = {}
            self._in_pts = 0
            self._start: float | None = None
            self._pts = 0

        def feed(self, pcm16: bytes, rate: int, channels: int) -> None:
            resampler = self._resamplers.get((rate, channels))
            if resampler is None:
                resampler = self._resamplers[(rate, channels)] = av.AudioResampler(format="s16", layout="stereo", rate=RATE)
            samples = np.frombuffer(pcm16, dtype="<i2")
            frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1).copy(), format="s16",
                                               layout="stereo" if channels == 2 else "mono")
            frame.sample_rate = rate
            frame.pts = self._in_pts
            self._in_pts += len(samples) // channels
            for out in resampler.resample(frame):
                self.buffer.push(out.to_ndarray().reshape(-1, 2).copy())

        async def recv(self):
            if self.readyState != "live":
                raise MediaStreamError
            now = time.monotonic()
            if self._start is None:
                self._start = now
            else:
                self._pts += FRAME
                wait = self._start + self._pts / RATE - now
                if wait > 0:
                    await asyncio.sleep(wait)
                elif wait < -0.5:  # the loop stalled: carry on from now instead of sending a burst
                    self._start = now - self._pts / RATE
            data = self.buffer.pop()
            frame = av.AudioFrame(format="s16", layout="stereo", samples=FRAME)
            frame.planes[0].update((data if data is not None else np.zeros((FRAME, 2), dtype=np.int16)).tobytes())
            frame.sample_rate = RATE
            frame.pts = self._pts
            frame.time_base = TIME_BASE
            return frame

    class LevelOpusEncoder(OpusEncoder):
        """aiortc's encoder uses a fixed 96 kbit/s stereo; this one follows the browser's data level."""

        def __init__(self, level_of):
            super().__init__()
            self._level_of = level_of      # () -> profiles.Level
            self._settings = None

        def encode(self, frame, *, config, force_keyframe=False):
            level = self._level_of()
            settings = (level.rx_bitrate, level.rx_frame_ms, level.stereo)
            if settings != self._settings or self.codec is None:
                self._settings = settings
                self.resampler = av.AudioResampler(format="s16", layout="stereo" if level.stereo else "mono",
                                                   rate=RATE, frame_size=RATE // 1000 * level.rx_frame_ms)
                codec = av.CodecContext.create("libopus", "w")
                codec.bit_rate = level.rx_bitrate
                codec.format = "s16"
                codec.layout = "stereo" if level.stereo else "mono"
                codec.sample_rate = RATE
                codec.time_base = TIME_BASE
                codec.options = {"application": "voip", "frame_duration": str(level.rx_frame_ms)}
                self.codec = codec
            packets = []
            for part in self.resampler.resample(frame):
                packets += self.codec.encode(part)
            if self.first_packet_pts is None and packets:
                self.first_packet_pts = packets[0].pts
            if not packets:
                return [], None
            return [bytes(p) for p in packets], packets[0].pts - self.first_packet_pts


class Peer:
    """One browser's connection. `on_mic(pcm16_mono_48k)` receives the microphone."""

    def __init__(self, level_of, on_mic):
        self._level_of = level_of
        self._on_mic = on_mic
        self.tracks: dict[int, object] = {}
        self.pc = None
        self._mic_task: asyncio.Task | None = None

    @property
    def connected(self) -> bool:
        return self.pc is not None and self.pc.connectionState == "connected"

    async def answer(self, offer_sdp: str) -> str:
        """The answer to the browser's offer: two receive-only audio lines (RX 1, RX 2), then the microphone."""
        if not AVAILABLE:
            raise RuntimeError("aiortc is not installed")
        pc = self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))

        @pc.on("track")
        def on_track(track):
            if track.kind == "audio":
                self._mic_task = asyncio.create_task(self._consume(track))

        await pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
        opus = [c for c in RTCRtpSender.getCapabilities("audio").codecs if c.mimeType.lower() == "audio/opus"]
        transceivers = [t for t in pc.getTransceivers() if t.kind == "audio"]
        for number, transceiver in zip(RECEIVERS, transceivers):
            track = self.tracks[number] = RxTrack()
            transceiver.setCodecPreferences(opus)
            transceiver.sender.replaceTrack(track)
            transceiver.sender._RTCRtpSender__encoder = LevelOpusEncoder(self._level_of)
            transceiver.direction = "sendonly"
        for transceiver in transceivers[len(RECEIVERS):]:
            transceiver.direction = "recvonly"
        await pc.setLocalDescription(await pc.createAnswer())
        return pc.localDescription.sdp

    def feed(self, rx: int, pcm16: bytes, rate: int, channels: int) -> None:
        track = self.tracks.get(rx)
        if track is not None:
            track.feed(pcm16, rate, channels)

    async def _consume(self, track) -> None:
        try:
            while True:
                frame = await track.recv()
                samples = frame.to_ndarray().reshape(-1)
                if frame.layout.nb_channels == 2:
                    samples = ((samples[0::2].astype(np.int32) + samples[1::2]) // 2).astype(np.int16)
                await self._on_mic(np.asarray(samples, dtype="<i2").tobytes(), frame.sample_rate)
        except MediaStreamError:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("reading the microphone track failed")

    async def close(self) -> None:
        if self._mic_task is not None:
            self._mic_task.cancel()
        pc, self.pc = self.pc, None
        for track in self.tracks.values():
            track.stop()
        self.tracks = {}
        if pc is not None:
            await pc.close()
