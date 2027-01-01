"""Wire protocol shared between the server and the browser.

Text frames: JSON. Client -> server: {"request": "<name>", ...params}.
Server -> client: {"event": "<name>", ...fields} -- a superset of pluto-cli's
own --json event schema (see pluto_cli/README.md section 6),
extended with session/control events (hello, scanned, connected, mode,
tuned, error) that pluto-cli has no equivalent for (it is a one-shot process,
Web-TRX is a long-lived session). Requests and events that concern one
receiver carry "rx" (1 if absent).

Binary frames: a 1-byte BinaryFrameType prefix followed by a type-specific
payload -- kept out of the JSON channel because spectrum rows and audio are
sent far more often than control events and gain nothing from JSON's
overhead. Spectrum rows are quantised to 8 bit: dB = db_min + value * db_step.
"""
from __future__ import annotations

import enum
import struct

import numpy as np


class BinaryFrameType(enum.IntEnum):
    RX_AUDIO = 0x02  # server -> client (fallback path without WebRTC)
    TX_AUDIO = 0x03  # client -> server (microphone, fallback path)
    RX_AUDIO_STEREO = 0x04  # server -> client: like RX_AUDIO, but interleaved left/right (WFM)
    SPECTRUM_ROW = 0x05  # server -> client


SPECTRUM_DB_MIN = -160.0
SPECTRUM_DB_STEP = 0.75  # 256 steps up to +31 dB

_SPECTRUM_HEADER = struct.Struct("<BBIddff")  # type, rx, generation, center_hz, span_hz, db_min, db_step
_AUDIO_HEADER = struct.Struct("<BBI")  # type, rx, sample_rate_hz
_TX_AUDIO_HEADER = struct.Struct("<BI")  # type, sample_rate_hz


def max_pool(row: np.ndarray, bins: int) -> np.ndarray:
    """`row` reduced to at most `bins` values, each the strongest of the ones it stands for (a narrow signal stays)."""
    if bins <= 0 or len(row) <= bins:
        return row
    edges = np.linspace(0, len(row), bins + 1).astype(int)[:-1]
    return np.maximum.reduceat(row, edges)


def encode_spectrum_row(row: np.ndarray, center_hz: float, span_hz: float, generation: int,
                        rx: int = 1, bins: int = 0) -> bytes:
    """`row`: float32 dB magnitudes, ordered low-to-high frequency. `bins` > 0 limits the number of points sent.
    `generation` lets a client detect dropped/duplicate rows without relying on frame arrival order."""
    values = max_pool(np.asarray(row, dtype=np.float32), bins)
    scaled = np.clip(np.rint((values - SPECTRUM_DB_MIN) / SPECTRUM_DB_STEP), 0, 255).astype(np.uint8)
    header = _SPECTRUM_HEADER.pack(BinaryFrameType.SPECTRUM_ROW, rx, generation & 0xFFFFFFFF, center_hz, span_hz,
                                   SPECTRUM_DB_MIN, SPECTRUM_DB_STEP)
    return header + scaled.tobytes()


def decode_spectrum_row(frame: bytes) -> dict:
    frame_type, rx, generation, center_hz, span_hz, db_min, db_step = _SPECTRUM_HEADER.unpack_from(frame)
    assert frame_type == BinaryFrameType.SPECTRUM_ROW
    values = np.frombuffer(frame, dtype=np.uint8, offset=_SPECTRUM_HEADER.size)
    return {"rx": rx, "generation": generation, "center_hz": center_hz, "span_hz": span_hz,
            "row": db_min + values.astype(np.float32) * db_step}


def encode_rx_audio(pcm16: bytes, sample_rate_hz: int, channels: int = 1, rx: int = 1) -> bytes:
    """`pcm16`: little-endian int16, interleaved left/right when `channels` is 2."""
    frame_type = BinaryFrameType.RX_AUDIO_STEREO if channels == 2 else BinaryFrameType.RX_AUDIO
    return _AUDIO_HEADER.pack(frame_type, rx, sample_rate_hz) + pcm16


def decode_rx_audio(frame: bytes) -> dict:
    frame_type, rx, sample_rate_hz = _AUDIO_HEADER.unpack_from(frame)
    assert frame_type in (BinaryFrameType.RX_AUDIO, BinaryFrameType.RX_AUDIO_STEREO)
    return {"rx": rx, "sample_rate_hz": sample_rate_hz,
            "channels": 2 if frame_type == BinaryFrameType.RX_AUDIO_STEREO else 1,
            "pcm16": frame[_AUDIO_HEADER.size:]}


def encode_tx_audio(pcm16: bytes, sample_rate_hz: int) -> bytes:
    return _TX_AUDIO_HEADER.pack(BinaryFrameType.TX_AUDIO, sample_rate_hz) + pcm16


def decode_tx_audio(frame: bytes) -> tuple[int, bytes]:
    """Caller has already checked frame[0] == BinaryFrameType.TX_AUDIO."""
    frame_type, sample_rate_hz = _TX_AUDIO_HEADER.unpack_from(frame)
    assert frame_type == BinaryFrameType.TX_AUDIO
    return sample_rate_hz, frame[_TX_AUDIO_HEADER.size:]


def peek_frame_type(frame: bytes) -> int:
    return frame[0]
