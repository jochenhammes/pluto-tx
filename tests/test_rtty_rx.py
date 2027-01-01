"""RTTY receive: the AFC has to move onto a signal beside the nominal tones without losing the shift."""
import difflib
import time
import unittest

import numpy as np
from gnuradio import gr

from pluto_advanced_rx import config, rade_autotune
from pluto_advanced_rx import flowgraph as rxf
from pluto_tx import rtty
from tests import fakes

RATE = 500_000
TEXT = "CQ CQ DE N0CALL N0CALL THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG 1234567890 PSE K"


def transmission(offset_hz):
    """TEXT as RTTY (USB), `offset_hz` beside the nominal tones."""
    audio, _ = rtty.encode_text(TEXT, RATE, 2125.0, 170.0, 45.45, tail_s=0.5, preamble_s=1.0)
    spec = np.fft.fft(audio)
    spec[1:(len(audio) + 1) // 2] *= 2
    spec[len(audio) // 2 + 1:] = 0
    x = np.concatenate([np.zeros(RATE // 2), np.fft.ifft(spec) * 0.5])
    x = x * np.exp(2j * np.pi * offset_hz * np.arange(len(x)) / RATE)
    rng = np.random.default_rng(1)
    return (x + 0.005 * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))).astype(np.complex64)


class Play(gr.sync_block):
    """The AFC is polled once a second, so the signal has to arrive in real time."""

    def __init__(self, iq):
        gr.sync_block.__init__(self, "play", [], [np.complex64])
        self.iq, self.n, self.t0 = iq, 0, None

    def work(self, input_items, output_items):
        self.t0 = self.t0 or time.monotonic()
        k = min(len(output_items[0]), 8192, len(self.iq) - self.n)
        if k <= 0:
            return -1
        time.sleep(max(0.0, (self.n + k) / RATE - (time.monotonic() - self.t0)))
        output_items[0][:k] = self.iq[self.n:self.n + k]
        self.n += k
        return k


class PairTests(unittest.TestCase):
    def row(self, *tones, span=50_000, n=4096):
        t = np.arange(n) / span
        rng = np.random.default_rng(3)
        x = sum(a * np.exp(2j * np.pi * f * t) for f, a in tones) + 1e-3 * rng.standard_normal(n)
        return 20 * np.log10(np.abs(np.fft.fftshift(np.fft.fft(x * np.hanning(n)))) + 1e-12)

    def offset(self, row):
        return rade_autotune.estimate_tone_pair_offset(row, 0.0, 50_000, 2125.0, 2295.0, 300.0,
                                                       config.RTTY_AFC_THRESHOLD_DB)

    def test_finds_the_common_offset(self):
        for off in (-150.0, 0.0, 40.0, 150.0, 170.0):
            with self.subTest(off=off):
                self.assertAlmostEqual(self.offset(self.row((2125 + off, 1.0), (2295 + off, 0.6))), off, delta=10)

    def test_a_single_tone_says_nothing(self):
        self.assertIsNone(self.offset(self.row((2295.0, 1.0))))


class AfcTests(unittest.TestCase):
    def receive(self, offset_hz):
        iq = transmission(offset_hz)
        dev = fakes.make_fake_rx(iq, RATE)
        dev.build_source = lambda self: Play(iq)
        got = []
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=433_450_000.0, sample_rate=RATE, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_SSB, active_digimode="rtty",
                                     on_rtty_char=got.append)
        rx.start()
        end = time.monotonic() + len(iq) / RATE + 0.5
        while time.monotonic() < end:
            time.sleep(config.RTTY_AFC_POLL_INTERVAL_S)
            rx.rtty_afc_step()
        rx.stop()
        rx.wait()
        return rx, "".join(got)

    def test_reads_a_signal_150_hz_off(self):
        for off in (-150.0, 150.0):
            with self.subTest(off=off):
                rx, text = self.receive(off)
                self.assertEqual(rx.rtty_shift_center_hz, 170.0)
                self.assertAlmostEqual(rx.rtty_mark_center_hz, 2125.0 + off, delta=30)
                match = difflib.SequenceMatcher(None, text, TEXT, autojunk=False).get_matching_blocks()
                self.assertGreater(sum(b.size for b in match if b.size >= 3) / len(TEXT), 0.85, text)


if __name__ == "__main__":
    unittest.main()
