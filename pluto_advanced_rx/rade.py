"""RadeDecoder: a custom gr.basic_block wrapping the two-stage RADE V2 RX pipeline (librade.so's rade_rx()
IQ->features, then lpcnet_demo features->speech): complex64 IQ in (8kHz) -> int16 speech out (16kHz).

Unlike RadeEncoder (pluto_tx/rade.py) this block has NO fixed relative_rate: rade_nin(), the exact IQ sample count the
NEXT rade_rx() call needs, is not constant -- it follows the transmitter's sample clock -- and is queried afresh every
time, so at most ONE rade_rx() call is made per general_work(). A second source of irregular output: lpcnet_demo's
"-fargan-synthesis" mode consumes its first 5 feature frames as warm-up with no PCM output at all (see
lpcnet_subprocess.py). _pcm_queue absorbs both.

What the V2 modem needs around it (all measured in software against rade_c 2.0):

- A sensible level. It has its own AGC for +-20dB; far below that it still reports sync, with noise for speech. The
  input is brought to its nominal level first (LevelControl).
- The signal within +-31Hz of where it belongs. With auto_tune the block finds the signal in the spectrum (BandFinder)
  and shifts it there.
- A check of the sync. 125Hz (250, 375, ...) beside the signal the modem reports sync, with a good SNR, and decodes
  nonsense. Where the sync says the signal is, the spectrum has to show one, centred there; else it is not a lock and
  no audio comes out.
- The modem's own tuning hint. Between 31 and 94Hz off it does not sync on purpose (it would do so a carrier off) and
  says after 1.5s which way the signal lies. A step of one carrier spacing then brings it into range.
- The last few Hz. The spectrum places the signal only to some 30Hz, and near the edge of its range the modem loses
  sync again in the middle of an over. Half a second into a sync the shift is moved by what the modem itself measures.

Exposes synced/freq_offset_hz/snr_db (synced only for a real lock), and for auto-tune users `locked` and `offset_hz`,
where the locked signal is relative to the tuned frequency.
"""
import threading

import numpy as np
from gnuradio import gr

from . import rade_ctypes as rade
from .lpcnet_subprocess import LpcnetDemoProcess, MODE_FARGAN_SYNTHESIS, NB_TOTAL_FEATURES

SIGNAL_CENTER_HZ = 1505.0  # the middle of a V2 signal's spectrum at the modem's input
SIGNAL_WIDTH_HZ = 750.0    # the band it fills (about 1.1 to 1.9 kHz)
INPUT_RMS = 0.7            # the modem's nominal level


class LevelControl:
    """Brings the input to the modem's nominal level: slowly down and up, at once when something much stronger starts."""

    def __init__(self):
        self.power = None

    def apply(self, iq):
        now = float(np.mean(iq.real ** 2 + iq.imag ** 2))
        if self.power is None or now > 4 * self.power:
            self.power = now
        else:
            self.power += 0.1 * (now - self.power)
        if self.power <= 0:
            return iq
        return (iq * (INPUT_RMS / np.sqrt(self.power))).astype(np.complex64)


class BandFinder:
    """Where in the input a signal as wide as a RADE V2 one is, from the spectrum of the last half second."""

    SEARCH_HZ = 600.0       # how far from its place a signal is looked for
    MIN_CONTRAST_DB = 3.0   # the band has to stand out by this much; a signal at the modem's limit gives about 5
    N_FFT = 512

    def __init__(self, rate=rade.RADE_MODEM_SAMPLE_RATE):
        self.rate = rate
        self.block = rate // 2
        self._window = np.hanning(self.N_FFT)
        self._freqs = np.fft.fftshift(np.fft.fftfreq(self.N_FFT, 1.0 / rate))
        self.reset()

    def reset(self):
        self._pending = np.empty(0, dtype=np.complex64)
        self.center_hz = None  # None: no signal found in the last block
        self._spectrum = None  # (power, floor) of the last block

    def feed(self, iq):
        """-> True if center_hz was measured anew."""
        self._pending = np.concatenate([self._pending, iq])
        if len(self._pending) < self.block:
            return False
        block, self._pending = self._pending[-self.block:], np.empty(0, dtype=np.complex64)
        self.center_hz = self.find(block)
        return True

    def find(self, iq):
        """-> the middle of the signal in Hz, or None."""
        frames = np.lib.stride_tricks.sliding_window_view(iq, self.N_FFT)[::self.N_FFT // 2]
        power = np.fft.fftshift(np.mean(np.abs(np.fft.fft(frames * self._window, axis=1)) ** 2, axis=0))
        floor = float(np.percentile(power[np.abs(self._freqs) < 3000], 25))
        if floor <= 0:
            floor = float(power.max()) * 1e-6
        if floor <= 0:
            self._spectrum = None
            return None
        self._spectrum = power, floor
        width = int(round(SIGNAL_WIDTH_HZ * self.N_FFT / self.rate))
        band = np.convolve(power, np.ones(width) / width, mode="same")
        searched = np.flatnonzero(np.abs(self._freqs - SIGNAL_CENTER_HZ) <= self.SEARCH_HZ)
        peak = searched[np.argmax(band[searched])]
        center = self.center_near(float(self._freqs[peak]))
        # (the centre of mass may walk out of the range searched, to a carrier or a neighbour: that is not ours)
        if center is None or abs(center - SIGNAL_CENTER_HZ) > self.SEARCH_HZ + 50:
            return None
        return center

    def center_near(self, hint_hz):
        """-> the middle of the signal found around hint_hz in the last block, or None if there is none there."""
        if self._spectrum is None:
            return None
        power, floor = self._spectrum
        inside = np.abs(self._freqs - hint_hz) <= SIGNAL_WIDTH_HZ / 2
        if not inside.any() or 10 * np.log10(max(float(power[inside].mean()), floor) / floor) < self.MIN_CONTRAST_DB:
            return None
        center = hint_hz
        excess = np.maximum(power - 2 * floor, 0)
        for _ in range(4):  # the centre of mass, followed until it sits on the signal
            near = np.abs(self._freqs - center) <= SIGNAL_WIDTH_HZ * 0.75
            total = excess[near].sum()
            if total <= 0:
                return None
            center = float((self._freqs[near] * excess[near]).sum() / total)
        return center

    @property
    def measured(self):
        return self._spectrum is not None


class Tuner:
    """Shifts the input so that the modem finds the signal, and says whether a sync is a real one."""

    RETUNE_HZ = 25.0     # the shift follows the spectrum only beyond this; the modem itself takes +-31
    DISAGREE_HZ = 70.0   # between the modem's offset and the spectrum's; the false syncs are 125 apart
    FINE_HZ = 20.0       # a sync further off than this is not safe: on air it was lost mid-over at 26, held at 20
    FINE_AFTER = 25      # calls in sync (0.5s) before the modem's frequency measurement is used
    FINE_SETTLE = 150    # and this many more after a correction: the measurement lags behind the shift
    TRUSTED_BLOCKS = 4   # for 2s after a sync the spectrum moves the shift only on a clearer disagreement
    HINT_HZ = 62.5       # the modem's carrier spacing: takes its hint's range of 31..94Hz into the +-31 it can hold

    def __init__(self, auto_tune, rate=rade.RADE_MODEM_SAMPLE_RATE):
        self.auto_tune = auto_tune
        self.rate = rate
        self.band = BandFinder(rate)
        self.shift_hz = 0.0
        self._phase = 0.0
        self._held = 0
        self._trusted = 0

    def rotate(self, iq):
        """`iq` shifted up by shift_hz, with the phase running on from call to call."""
        step = 2 * np.pi * self.shift_hz / self.rate
        out = (iq * np.exp(1j * (self._phase + step * np.arange(len(iq))))).astype(np.complex64)
        self._phase = (self._phase + step * len(iq)) % (2 * np.pi)
        return out

    def plausible(self, freq_offset_hz):
        """False if the spectrum shows no signal, or one somewhere else, where the modem's sync says it is."""
        if not self.band.measured:  # the first half second: nothing to compare with yet
            return True
        claimed = SIGNAL_CENTER_HZ + freq_offset_hz - self.shift_hz
        seen = self.band.center_near(claimed)
        return seen is not None and abs(seen - claimed) <= self.DISAGREE_HZ

    def follow(self, locked, freq_offset_hz):
        """To be called after every call of the modem. Moves the shift once a sync has been held for a while near the
        edge of the modem's range. Only in steps: a shift that creeps costs the modem its sync again and again. Until
        the modem has synced anew (or for a few seconds) its measurement is still the one from before the step."""
        self._held = self._held + 1 if locked else 0
        if self._held < self.FINE_AFTER or not self.auto_tune or abs(freq_offset_hz) <= self.FINE_HZ:
            return
        self.shift_hz -= freq_offset_hz
        self._held = -self.FINE_SETTLE
        self._trusted = self.TRUSTED_BLOCKS

    def hint(self, mistune):
        """`mistune` is the modem's: +1 signal too high, -1 too low. -> True if the shift changed, after which the modem
        has to start anew (its evidence is from before the step)."""
        if not mistune or not self.auto_tune or self.band.center_hz is None:  # nothing to be seen: nothing to follow
            return False
        self.shift_hz -= mistune * self.HINT_HZ
        self._trusted = self.TRUSTED_BLOCKS
        return True

    def update(self, iq, locked):
        """`iq` is the input before the shift. -> True if the shift changed, after which the modem has to start anew."""
        if not self.band.feed(iq):
            return False
        if locked:
            self._trusted = self.TRUSTED_BLOCKS
            return False
        limit = self.RETUNE_HZ
        if self._trusted:
            self._trusted -= 1
            limit = 2 * self.RETUNE_HZ
        if not self.auto_tune or self.band.center_hz is None:
            return False
        wanted = SIGNAL_CENTER_HZ - self.band.center_hz
        if abs(wanted - self.shift_hz) <= limit:
            return False
        self.shift_hz = wanted
        return True


class RadeDecoder(gr.basic_block):
    def __init__(self, auto_tune=True):
        gr.basic_block.__init__(
            self, name="rade_decoder",
            in_sig=[np.complex64], out_sig=[np.int16],
        )
        self._lock = threading.Lock()
        self._session = rade.RadeSession()
        self._lpcnet = LpcnetDemoProcess(MODE_FARGAN_SYNTHESIS)
        self._pcm_queue = np.empty(0, dtype=np.int16)  # decoded audio not yet emitted downstream

        self._auto_tune = auto_tune
        self._level = LevelControl()
        self._tuner = Tuner(auto_tune)
        self._restart = False
        self.synced = False   # a real lock, not one of the false syncs
        self.locked = False   # the same; kept for the auto-tune users
        self.offset_hz = 0.0  # where the locked signal is, relative to the tuned frequency
        self.freq_offset_hz = 0.0
        self.snr_db = 0.0

    def forecast(self, noutput_items, ninputs):
        return [self._session.nin()] * ninputs

    def general_work(self, input_items, output_items):
        in0 = input_items[0]
        out0 = output_items[0]

        with self._lock:
            if self._restart:
                self._restart = False
                self._tuner = Tuner(self._auto_tune)
                self._new_session()
            needed = self._session.nin()
            if len(in0) < needed:
                self.consume_each(0)
                return 0

            raw = np.array(in0[:needed], dtype=np.complex64)
            shift = self._tuner.shift_hz
            features_out, _has_eoo = self._session.rx(self._tuner.rotate(self._level.apply(raw)))
            self.consume_each(needed)

            synced = self._session.sync()
            offset = self._session.freq_offset() if synced else 0.0
            self.synced = self.locked = synced and self._tuner.plausible(offset)
            if self.synced:
                self.freq_offset_hz = offset - shift
                self.offset_hz = offset - shift
                self.snr_db = self._session.snr_db()
            self._tuner.follow(self.synced, offset)
            if self._tuner.update(raw, self.locked) or (not synced and self._tuner.hint(self._session.mistune())):
                self._new_session()  # a receiver stuck in a false sync would not search again

            if features_out is not None and self.synced:
                for frame in features_out.reshape(-1, NB_TOTAL_FEATURES):
                    pcm_frame = self._lpcnet.synthesize_frame(frame)
                    if pcm_frame is not None:
                        self._pcm_queue = np.concatenate([self._pcm_queue, pcm_frame])

            n_out = min(len(out0), len(self._pcm_queue))
            if n_out > 0:
                out0[:n_out] = self._pcm_queue[:n_out]
                self._pcm_queue = self._pcm_queue[n_out:]
            return n_out

    def _new_session(self):
        self._session.close()
        self._session = rade.RadeSession()
        self.synced = self.locked = False

    def restart(self):
        """Search afresh, after the receiver was retuned."""
        self._restart = True

    def close(self):
        with self._lock:
            self._lpcnet.close()
            self._session.close()
