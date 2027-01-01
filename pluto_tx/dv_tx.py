"""What D-STAR's and C4FM's transmitters share, without GNU Radio: the FM modulator with its symbol filters and the
sequence of a transmission. The block for the flowgraph is pluto_tx/dmr.py (DvEncoder).

Like DmrTransmitter (dmr_codec.py): start() and end() may come from another thread, period() is called for every piece
of speech and returns as much time of baseband, silence (all zero, no carrier) unless a call is running.
"""
import math
import threading

import numpy as np

from . import dv_voice

SAMPLE_RATE = 48_000  # complex baseband out
SPS = 10              # samples per symbol: both modes send 4800 symbols/s
RAMP = 48             # samples: 1 ms to switch the carrier on and off


def gaussian_pulse(bt: float = 0.5, span: int = 2) -> np.ndarray:
    """One symbol of GMSK: a rectangle through a Gaussian filter, as frequency over time."""
    t = np.arange(-span * SPS, span * SPS + 1) / SPS
    k = math.pi * bt * math.sqrt(2 / math.log(2))
    pulse = np.array([math.erf(k * (x + 0.5)) - math.erf(k * (x - 0.5)) for x in t])
    return pulse * SPS / pulse.sum()


def rrc_pulse(alpha: float = 0.2, span: int = 8) -> np.ndarray:
    """Root raised cosine, the symbol filter of C4FM (and of DMR)."""
    t = np.arange(-span * SPS, span * SPS + 1) / SPS
    pulse = np.empty(len(t))
    for i, x in enumerate(t):
        if abs(x) < 1e-9:
            pulse[i] = 1 - alpha + 4 * alpha / math.pi
        elif abs(abs(x) - 1 / (4 * alpha)) < 1e-9:
            pulse[i] = alpha / math.sqrt(2) * ((1 + 2 / math.pi) * math.sin(math.pi / (4 * alpha))
                                               + (1 - 2 / math.pi) * math.cos(math.pi / (4 * alpha)))
        else:
            pulse[i] = ((math.sin(math.pi * x * (1 - alpha)) + 4 * alpha * x * math.cos(math.pi * x * (1 + alpha)))
                        / (math.pi * x * (1 - (4 * alpha * x) ** 2)))
    return pulse * SPS / pulse.sum()


class Modulator:
    """Symbols in, FM baseband out, SPS samples for each; the filter runs on across calls."""

    def __init__(self, pulse: np.ndarray, hz_per_unit: float):
        self.pulse, self.hz_per_unit = pulse, hz_per_unit
        self.reset()

    def reset(self):
        self._tail = np.zeros(len(self.pulse) - 1)
        self._phase = 0.0

    def modulate(self, symbols: np.ndarray) -> np.ndarray:
        impulses = np.zeros(len(symbols) * SPS)
        impulses[::SPS] = symbols
        shaped = np.convolve(impulses, self.pulse)
        shaped[:len(self._tail)] += self._tail
        self._tail = shaped[len(impulses):].copy()
        phase = self._phase + np.cumsum(shaped[:len(impulses)]) * (2 * math.pi * self.hz_per_unit / SAMPLE_RATE)
        if len(phase):
            self._phase = float(phase[-1] % (2 * math.pi))
        return np.exp(1j * phase).astype(np.complex64)


class VoiceTransmitter:
    """One call after the other. A subclass names its period (period_symbols symbols for period_in speech samples,
    the same time) and queues symbols: _begin() at the start of a call, _voice(pcm) for a period of speech, _finish()
    once the speech is over. The speech is delayed by what _begin() queues."""

    codec = dv_voice.DSTAR
    period_symbols = 96
    lead_periods = 6   # silence the block puts ahead, a reserve against hiccups (see dmr_codec.LEAD_PERIODS)

    def __init__(self, modulator: Modulator):
        self.period_in = self.period_symbols * SPS * dv_voice.AUDIO_RATE // SAMPLE_RATE
        self.period_out = self.period_symbols * SPS
        self._modulator = modulator
        self._encoder = dv_voice.Encoder(self.codec)
        self._lock = threading.Lock()
        self._state = "idle"
        self._lead = 0
        self._queue = np.zeros(0)

    # --- for the subclasses ---------------------------------------------------------------------------------
    def _send(self, symbols: np.ndarray):
        self._queue = np.concatenate((self._queue, symbols))

    def _begin(self):
        raise NotImplementedError

    def _voice(self, pcm: np.ndarray):
        raise NotImplementedError

    def _finish(self):
        raise NotImplementedError

    def _check_ready(self):
        """Raise ValueError with the reason if a call cannot be started."""

    # --- the sequence ----------------------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        try:
            self._check_ready()
        except ValueError:
            return False
        return True

    def start(self):
        with self._lock:
            self._check_ready()
            self._encoder.reset()
            self._modulator.reset()
            self._queue = np.zeros(0)
            self._ramp_up = True
            self._take = 0  # periods of speech still accepted after end()
            self._state = "voice"
            self._lead = self.lead_periods
            self._begin()

    def take_lead(self) -> int:
        """Periods of silence to send ahead of a call that has just started, once per call."""
        with self._lock:
            lead, self._lead = self._lead, 0
        return lead

    def end(self):
        with self._lock:
            if self._state == "voice":
                self._state = "ending"
                self._take = 1  # the speech that was on its way when the key was released

    def abort(self):
        """Nothing more after the samples already returned."""
        with self._lock:
            self._state = "idle"

    @property
    def done(self) -> bool:
        return self._state == "idle"

    def period(self, speech: np.ndarray) -> np.ndarray:
        """speech: period_in samples at 8 kHz, +-1 -> period_out complex64 samples at 48 kHz, amplitude 1."""
        out = np.zeros(self.period_out, np.complex64)
        with self._lock:
            if self._state == "idle":
                return out
            if self._state == "voice" or self._take > 0:
                self._voice((np.clip(speech, -1.0, 1.0) * 32767.0).astype(np.int16))
                if self._state == "ending":
                    self._take -= 1
                    if not self._take:
                        self._finish()
            symbols, self._queue = self._queue[:self.period_symbols], self._queue[self.period_symbols:]
            n = len(symbols) * SPS
            out[:n] = self._modulator.modulate(symbols)
            ramp = np.sin(np.pi / 2 * (np.arange(RAMP) + 0.5) / RAMP) ** 2
            if self._ramp_up and n >= RAMP:
                out[:RAMP] *= ramp
                self._ramp_up = False
            if self._state == "ending" and not self._take and not len(self._queue):
                if n >= RAMP:
                    out[n - RAMP:n] *= ramp[::-1]
                self._state = "idle"
        return out
