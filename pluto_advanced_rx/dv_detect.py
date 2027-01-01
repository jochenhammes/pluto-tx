"""Which digital voice mode is on the channel? Looks for the sync words of DMR, D-STAR, C4FM and M17 at the same time
in the FM discriminator, in both polarities. No GNU Radio, no library.

A sync word alone can turn up by chance, in noise or in somebody's data. A mode is reported only when its sync word
comes back at the distance that mode's frames have.
"""
import math

import numpy as np

from pluto_tx import dstar_codec, dv_bits, dv_tx
from pluto_tx import ysf_codec

from . import dv_rx
from .dv_rx import SAMPLE_RATE, SPS, correlate, levels, lowpass

_PEAK = 5 * SPS  # hits closer than this are one


class _Family:
    """The sync words of one mode. period: samples between frames that may carry one, at most `most` periods apart;
    need: hits in such a row; unit: limits of Hz per symbol unit."""

    def __init__(self, mode, gaussian, templates, period, most, need, threshold, unit, hold_s):
        self.mode, self.gaussian, self.templates = mode, gaussian, templates
        self.period, self.most, self.need, self.threshold, self.unit = period, most, need, threshold, unit
        self.hold = int(hold_s * SAMPLE_RATE)
        self.span = (max(len(t) for t in templates) - 1) * SPS + 1


def _four_level(word: int, bits: int) -> np.ndarray:
    return ysf_codec.to_symbols(dv_bits.uint_to_bits(word, bits).astype(float))


# DMR (ETSI TS 102 361-1): data sync of base and mobile station and of the two direct mode slots; the voice syncs are
# their inverse, which the correlation finds by itself. Voice has one every 360 ms, data every burst.
_DMR = [_four_level(w, 48) for w in (0xDFF57D75DF5D, 0xD5D7F77FD757, 0xF7FDD5DDFD55, 0xD7557F5FF7F5)]
# M17: link setup, stream and packet frames, every 40 ms. Only 8 symbols, which noise matches some twenty times a
# second: four frames one right after the other.
_M17 = [_four_level(w, 16) for w in (0x55F7, 0xFF5D, 0x75FF)]

FAMILIES = (
    _Family("dmr", False, _DMR, 30 * SAMPLE_RATE // 1000, 12, 2, 0.88, (350, 1000), 1.2),
    _Family("c4fm", False, [ysf_codec.SYNC_SYMBOLS], 100 * SAMPLE_RATE // 1000, 3, 2, 0.86, (250, 1400), 1.0),
    _Family("m17", False, _M17, 40 * SAMPLE_RATE // 1000, 1, 4, 0.94, (450, 1150), 1.0),
    # D-STAR: the data sync in every 21st frame of 20 ms
    _Family("dstar", True, [dstar_codec.to_symbols(dstar_codec.DATA_SYNC)], 420 * SAMPLE_RATE // 1000, 2, 2, 0.86,
            (350, 1800), 1.5),
)
MODES = tuple(f.mode for f in FAMILIES)
NAMES = {"dmr": "DMR", "dstar": "D-STAR", "c4fm": "C4FM", "m17": "M17"}


class Detector:
    """feed() complex samples at 48 kS/s with the channel at 0 Hz; `mode` is then one of MODES, or None."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._channel = dv_rx._Fir(lowpass(6000.0), complex)
        self._filters = {False: dv_rx._Fir(dv_tx.rrc_pulse() / SPS, float),
                         True: dv_rx._Fir(dv_tx.gaussian_pulse() / SPS, float)}
        self._last = 1 + 0j
        self._samples = {False: np.zeros(0), True: np.zeros(0)}
        self._start = 0      # the index of samples[...][0], counted from the reset
        self._searched = {f.mode: 0 for f in FAMILIES}
        self._hits = {f.mode: [] for f in FAMILIES}      # (index, hits in a row up to this one)
        self._confirmed = {}  # mode -> index of the latest confirmed hit
        self.mode = None

    def feed(self, iq: np.ndarray):
        if not len(iq):
            return self.mode
        x = self._channel(np.asarray(iq, complex))
        previous = np.concatenate(([self._last], x[:-1]))
        self._last = x[-1]
        frequency = np.angle(x * np.conj(previous)) * (SAMPLE_RATE / (2 * math.pi))
        for gaussian, symbol_filter in self._filters.items():
            self._samples[gaussian] = np.concatenate((self._samples[gaussian], symbol_filter(frequency)))
        end = self._start + len(self._samples[False])
        for family in FAMILIES:
            self._search(family, end)
        # keep what the longest sync word still needs
        cut = min(self._searched.values()) - self._start
        if cut > 0:
            self._samples = {key: value[cut:] for key, value in self._samples.items()}
            self._start += cut
        current = [(at, mode) for mode, at in self._confirmed.items()
                   if end - at <= next(f.hold for f in FAMILIES if f.mode == mode)]
        self.mode = max(current)[1] if current else None
        return self.mode

    def _search(self, family: _Family, end: int):
        """New start positions: those whose sync word and the samples to tell its peak are there."""
        first = self._searched[family.mode]
        last = end - family.span - _PEAK  # the positions before this one are complete
        if last - first < _PEAK:
            return
        samples = self._samples[family.gaussian][first - self._start:]
        correlations = np.stack([correlate(samples, t) for t in family.templates])
        strength = np.abs(correlations).max(axis=0)
        i = 0
        while True:
            above = np.flatnonzero(strength[i:last - first] > family.threshold)
            if not len(above):
                break
            i += int(above[0])
            i += int(np.argmax(strength[i:i + _PEAK]))
            template = family.templates[int(np.argmax(np.abs(correlations[:, i])))]
            gain, _offset = levels(samples[i:i + (len(template) - 1) * SPS + 1:SPS], template)
            if family.unit[0] <= abs(gain) <= family.unit[1]:
                self._hit(family, first + i)
            i += _PEAK
        self._searched[family.mode] = max(last, first + i)

    def _hit(self, family: _Family, at: int):
        hits = self._hits[family.mode]
        row = 1
        for earlier, its_row in hits:
            periods = round((at - earlier) / family.period)
            if 1 <= periods <= family.most and abs(at - earlier - periods * family.period) <= 3 + periods:
                row = max(row, its_row + 1)
        hits.append((at, row))
        del hits[:-24]
        if row >= family.need:
            self._confirmed[family.mode] = at
