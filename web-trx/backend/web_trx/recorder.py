"""Recording of the received audio as clips (UX concept section 8).

Fed with the audio the receivers deliver (which is already gated by the squelch), independent of any connected
browser's data level. "manual": one clip from switching on to switching off. "squelch": one clip per opening of the
squelch (a pause of GAP_S ends it). Clips are MP3 if PyAV is installed, else WAV; the oldest are deleted when the
storage limit is reached.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import wave

import numpy as np

try:
    import av
except ImportError:  # optional: comes with aiortc
    av = None

logger = logging.getLogger("web_trx.recorder")

MODES = ("off", "manual", "squelch")
GAP_S = 1.5                  # squelch mode: silence that ends a clip
MIN_CLIP_S = 0.6             # shorter ones (squelch crackle) are thrown away
MAX_CLIP_S = 600.0           # a stuck squelch still gives files of a usable size
DEFAULT_MAX_MB = 500.0
_NAME = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9]+-rx[12]\.(mp3|wav)$")


class _Clip:
    def __init__(self, rx: int, rate: int, channels: int, meta: dict):
        self.rx, self.rate, self.channels, self.meta = rx, rate, channels, meta
        self.started = time.time()
        self.last = time.monotonic()
        self.chunks: list[bytes] = []
        self.samples = 0

    @property
    def duration_s(self) -> float:
        return self.samples / self.rate


class Recorder:
    def __init__(self, directory: str | None, max_mb: float = DEFAULT_MAX_MB, on_clip=None):
        """`on_clip(entry)` after a clip was written, `entry` as in list()."""
        self.directory = directory
        self.max_bytes = int(max_mb * 1_000_000)
        self.mode: dict[int, str] = {}
        self._clips: dict[int, _Clip] = {}
        self._on_clip = on_clip
        self._counter = 0

    @property
    def available(self) -> bool:
        return self.directory is not None

    def set_mode(self, rx: int, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"record mode must be one of {MODES}")
        self.finish(rx)
        self.mode[rx] = mode

    def recording(self, rx: int) -> bool:
        return rx in self._clips

    def feed(self, rx: int, pcm16: bytes, rate: int, channels: int, meta: dict) -> None:
        if not self.available or self.mode.get(rx, "off") == "off":
            return
        clip = self._clips.get(rx)
        if clip is not None and (clip.rate, clip.channels) != (rate, channels):
            self.finish(rx)
            clip = None
        if clip is not None and (clip.meta.get("freq_hz"), clip.meta.get("mode")) != (meta.get("freq_hz"), meta.get("mode")):
            self.finish(rx)  # retuned or another mode: a new clip
            clip = None
        if clip is None:
            clip = self._clips[rx] = _Clip(rx, rate, channels, dict(meta))
        clip.chunks.append(pcm16)
        clip.samples += len(pcm16) // 2 // channels
        clip.last = time.monotonic()
        if meta.get("call"):
            clip.meta["call"] = meta["call"]
        if clip.duration_s >= MAX_CLIP_S:
            self.finish(rx)

    def tick(self) -> None:
        """Ends squelch clips whose pause is long enough (call a few times per second)."""
        now = time.monotonic()
        for rx, clip in list(self._clips.items()):
            if self.mode.get(rx) == "squelch" and now - clip.last >= GAP_S:
                self.finish(rx)

    def finish(self, rx: int) -> dict | None:
        clip = self._clips.pop(rx, None)
        if clip is None or clip.duration_s < MIN_CLIP_S:
            return None
        try:
            entry = self._write(clip)
        except Exception:
            logger.exception("could not write a clip")
            return None
        self._trim()
        if self._on_clip is not None:
            self._on_clip(entry)
        return entry

    def close(self) -> None:
        for rx in list(self._clips):
            self.finish(rx)

    def _write(self, clip: _Clip) -> dict:
        os.makedirs(self.directory, exist_ok=True)
        self._counter += 1
        stem = f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(clip.started))}-{self._counter}-rx{clip.rx}"
        pcm = np.frombuffer(b"".join(clip.chunks), dtype="<i2")
        if av is not None:
            name = stem + ".mp3"
            self._write_mp3(os.path.join(self.directory, name), pcm, clip.rate, clip.channels)
        else:
            name = stem + ".wav"
            with wave.open(os.path.join(self.directory, name), "wb") as f:
                f.setnchannels(clip.channels)
                f.setsampwidth(2)
                f.setframerate(clip.rate)
                f.writeframes(pcm.tobytes())
        entry = {**clip.meta, "file": name, "rx": clip.rx, "start": clip.started,
                 "duration_s": round(clip.duration_s, 1)}
        with open(os.path.join(self.directory, name + ".json"), "w") as f:
            json.dump(entry, f)
        entry["bytes"] = os.path.getsize(os.path.join(self.directory, name))
        return entry

    @staticmethod
    def _write_mp3(path: str, pcm: np.ndarray, rate: int, channels: int) -> None:
        layout = "stereo" if channels == 2 else "mono"
        with av.open(path, "w", format="mp3") as container:
            stream = container.add_stream("libmp3lame", rate=rate, layout=layout)
            stream.codec_context.bit_rate = 64_000 if channels == 2 else 32_000
            block = rate // 10 * channels
            for start in range(0, len(pcm), block):
                part = pcm[start:start + block]
                frame = av.AudioFrame.from_ndarray(part.reshape(1, -1).copy(), format="s16", layout=layout)
                frame.sample_rate = rate
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)

    def path(self, name: str) -> str | None:
        """Full path of a clip, only for a name this recorder writes (no path traversal)."""
        if not self.available or not _NAME.match(name):
            return None
        full = os.path.join(self.directory, name)
        return full if os.path.isfile(full) else None

    def list(self) -> list[dict]:
        """Newest first."""
        if not self.available or not os.path.isdir(self.directory):
            return []
        entries = []
        for name in os.listdir(self.directory):
            if not _NAME.match(name):
                continue
            full = os.path.join(self.directory, name)
            try:
                with open(full + ".json") as f:
                    entry = json.load(f)
            except (OSError, ValueError):
                entry = {"file": name, "start": os.path.getmtime(full)}
            entry["bytes"] = os.path.getsize(full)
            entries.append(entry)
        return sorted(entries, key=lambda e: e.get("start", 0), reverse=True)

    def delete(self, name: str) -> None:
        full = self.path(name)
        if full is None:
            return
        for victim in (full, full + ".json"):
            if os.path.exists(victim):
                os.unlink(victim)

    def _trim(self) -> None:
        entries = self.list()
        total = sum(e["bytes"] for e in entries)
        while entries and total > self.max_bytes:
            oldest = entries.pop()
            total -= oldest["bytes"]
            self.delete(oldest["file"])
