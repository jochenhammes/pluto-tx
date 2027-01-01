"""What the D-STAR and C4FM receivers share, without GNU Radio: channel filter, FM discriminator, symbol filter and
sync search on the way in; speech, log entries and status on the way out. The block for the flowgraph is
dv_decoder.py. Same interface as dmr_ctypes: feed(), read_audio(), read_events(), read_status().
"""
import math
import time

import numpy as np

from pluto_tx import dv_voice

SAMPLE_RATE = 48_000  # I/Q in, the channel at 0 Hz
AUDIO_RATE = 48_000   # speech out
SPS = 10
_UP = AUDIO_RATE // dv_voice.AUDIO_RATE


def lowpass(cutoff_hz: float, taps: int = 121, rate: int = SAMPLE_RATE) -> np.ndarray:
    t = np.arange(taps) - taps // 2
    h = np.sinc(2 * cutoff_hz / rate * t) * np.hamming(taps)
    return h / h.sum()


class _Fir:
    """A filter that runs on across pieces of any length."""

    def __init__(self, taps: np.ndarray, dtype):
        self.taps = taps
        self._history = np.zeros(len(taps) - 1, dtype)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        x = np.concatenate((self._history, x))
        self._history = x[len(x) - len(self._history):]
        return np.convolve(x, self.taps, "valid")


def correlate(samples: np.ndarray, template: np.ndarray) -> np.ndarray:
    """Normalized correlation of the symbol template with the samples, for every start position: -1 (inverted) to 1.
    Level and offset of the signal do not matter."""
    span = (len(template) - 1) * SPS + 1
    if len(samples) < span:
        return np.zeros(0)
    windows = np.lib.stride_tricks.sliding_window_view(samples, span)[:, ::SPS]
    windows = windows - windows.mean(axis=1, keepdims=True)
    t = template - template.mean()
    norm = np.linalg.norm(windows, axis=1) * np.linalg.norm(t)
    return np.divide(windows @ t, norm, out=np.zeros(len(windows)), where=norm > 0)


def levels(samples: np.ndarray, template: np.ndarray):
    """(gain, offset) with samples ~ gain * template + offset, from a sync word. A negative gain: inverted signal."""
    t = template - template.mean()
    gain = float((samples - samples.mean()) @ t / (t @ t))
    return gain, float(samples.mean() - gain * template.mean())


class _Speech:
    """8 kHz speech in, 48 kHz out with a slow volume control, queued until it is read."""

    PAD = AUDIO_RATE * 30 // 1000  # silence ahead of a talk spurt, so that jitter does not cut into it
    LIMIT = AUDIO_RATE * 2         # more than this waiting: something is wrong, drop the oldest

    def __init__(self):
        self._upsample = _Fir(lowpass(3700, 145) * _UP, float)
        self.clear()

    def clear(self):
        self._queue = np.zeros(0, np.float32)
        self._peak = 0.15

    def add(self, pcm: np.ndarray):
        x = pcm.astype(float) / 32768.0
        self._peak = max(float(np.abs(x).max()), self._peak * 0.98, 0.05)
        stuffed = np.zeros(len(x) * _UP)
        stuffed[::_UP] = x * min(0.5 / self._peak, 8.0)
        out = np.clip(self._upsample(stuffed), -1.0, 1.0).astype(np.float32)
        if not len(self._queue):
            out = np.concatenate((np.zeros(self.PAD, np.float32), out))
        self._queue = np.concatenate((self._queue, out))[-self.LIMIT:]

    def read(self, out: np.ndarray) -> int:
        n = min(len(out), len(self._queue))
        out[:n], out[n:] = self._queue[:n], 0
        self._queue = self._queue[n:]
        return n


class DvReceiver:
    """A subclass sets the filters and looks at self.samples (the discriminator behind the symbol filter, in Hz)
    in _process(), where it calls self.drop(n) for what it is done with."""

    MODE = ""

    def __init__(self, cutoff_hz: float, symbol_filter: np.ndarray):
        self._cutoff, self._pulse = cutoff_hz, symbol_filter / symbol_filter.sum()
        self.speech = _Speech()
        self.khz = 0.0
        self.reset()

    def reset(self):
        """Forget the call in progress, e.g. after retuning. Entries not yet read stay."""
        self._channel = _Fir(lowpass(self._cutoff), complex)
        self._symbol = _Fir(self._pulse, float)
        self._last = 1 + 0j
        self.samples = np.zeros(0)
        self.speech.clear()
        self.status = []
        if not hasattr(self, "_events"):
            self._events = []

    def feed(self, iq: np.ndarray, khz: float = 0.0):
        """iq: complex samples at SAMPLE_RATE, any scale; khz: the tuned frequency, for the log entries."""
        if not len(iq):
            return
        self.khz = khz
        x = self._channel(np.asarray(iq, complex))
        previous = np.concatenate(([self._last], x[:-1]))
        self._last = x[-1]
        frequency = np.angle(x * np.conj(previous)) * (SAMPLE_RATE / (2 * math.pi))
        self.samples = np.concatenate((self.samples, self._symbol(frequency)))
        self._process()

    def drop(self, n: int):
        self.samples = self.samples[max(n, 0):]

    def _process(self):
        raise NotImplementedError

    def emit(self, info: str, text: str = "", **more):
        self._events.append({"at": time.time(), "khz": round(self.khz, 3), "info": info, "text": text, "crc_ok": True,
                             **more})
        del self._events[:-200]

    def read_audio(self, out: np.ndarray) -> int:
        """Fills all of `out` (float32 at AUDIO_RATE), silence where there is no speech -> number of speech samples."""
        return self.speech.read(out)

    def read_events(self) -> list:
        events, self._events = self._events, []
        return events

    def read_status(self) -> list:
        return [dict(entry) for entry in self.status]
