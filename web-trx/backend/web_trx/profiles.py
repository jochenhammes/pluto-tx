"""Data levels (UX concept section 11): what one connected browser gets, per level.

The level only changes what is seen and heard; decoding happens on the server from the full data. The browser chooses
the level (by hand, or automatically from ping and loss) and reports it with the `set_level` request.
"""
from __future__ import annotations

import dataclasses

import numpy as np


@dataclasses.dataclass(frozen=True)
class Level:
    spectrum_bins: int          # points per waterfall row, 0 = no waterfall
    spectrum_rows_s: float      # rows per second and receiver
    rx_bitrate: int             # Opus towards the browser, bit/s
    rx_frame_ms: int            # Opus packet length
    ws_audio_rate: int          # fallback path (PCM over the WebSocket): mono sample rate
    stereo: bool                # WFM in stereo


LEVELS = {
    "full": Level(spectrum_bins=1024, spectrum_rows_s=25.0, rx_bitrate=48_000, rx_frame_ms=20,
                  ws_audio_rate=16_000, stereo=True),
    "eco": Level(spectrum_bins=512, spectrum_rows_s=8.0, rx_bitrate=24_000, rx_frame_ms=20,
                 ws_audio_rate=16_000, stereo=False),
    "min": Level(spectrum_bins=0, spectrum_rows_s=0.0, rx_bitrate=12_000, rx_frame_ms=60,
                 ws_audio_rate=8_000, stereo=False),
}
DEFAULT_LEVEL = "full"


def reduce_pcm(pcm16: bytes, rate: int, channels: int, level: Level) -> tuple[bytes, int, int]:
    """(pcm16, rate, channels) as the fallback audio path sends it at this level."""
    if channels == 2 and level.stereo:
        return pcm16, rate, channels
    samples = np.frombuffer(pcm16, dtype="<i2")
    if channels == 2:
        samples = (samples[0::2].astype(np.int32) + samples[1::2].astype(np.int32)) // 2
    factor = max(1, rate // level.ws_audio_rate)
    if factor > 1:
        usable = len(samples) // factor * factor
        samples = samples[:usable].reshape(-1, factor).mean(axis=1)
        rate //= factor
    return np.asarray(samples, dtype="<i2").tobytes(), rate, 1
