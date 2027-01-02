"""RADE V2's modem takes +-31Hz only and reports sync at offsets where it decodes nonsense. The receiver finds the
signal in the spectrum, shifts it into place and believes a sync only if the spectrum agrees with it."""
import unittest
from unittest import mock

import numpy as np
from gnuradio import blocks, gr

from pluto_advanced_rx import rade, rade_ctypes

RATE = 8000


def carriers(offset_hz=0.0, seconds=1.0, noise=0.002):
    """A stand-in with a RADE V2 signal's spectrum: carriers from 1155 to 1855 Hz, moved by offset_hz."""
    rng = np.random.default_rng(2)
    t = np.arange(int(RATE * seconds)) / RATE
    x = sum(np.exp(2j * np.pi * ((hz + offset_hz) * t + rng.random())) for hz in range(1155, 1856, 50)) / 15
    return (x + noise * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))).astype(np.complex64)


def heard(iq):
    finder = rade.BandFinder(RATE)
    finder.feed(iq[:finder.block])
    return finder


class BandFinderTests(unittest.TestCase):
    def test_it_finds_the_middle_of_the_signal(self):
        for offset in (-550.0, -125.0, 0.0, 250.0, 550.0):
            with self.subTest(offset=offset):
                self.assertAlmostEqual(heard(carriers(offset)).center_hz, rade.SIGNAL_CENTER_HZ + offset, delta=25.0)

    def test_a_signal_beyond_the_search_range_is_left_alone(self):
        for offset in (-1000.0, 1000.0):
            with self.subTest(offset=offset):
                self.assertIsNone(heard(carriers(offset)).center_hz)

    def test_noise_alone_is_no_signal(self):
        rng = np.random.default_rng(3)
        noise = (rng.standard_normal(RATE) + 1j * rng.standard_normal(RATE)).astype(np.complex64)
        self.assertIsNone(heard(noise).center_hz)


class TunerTests(unittest.TestCase):
    def test_it_shifts_the_signal_into_place(self):
        tuner = rade.Tuner(auto_tune=True)
        signal = carriers(300.0)
        self.assertTrue(tuner.update(signal[:tuner.band.block], False))
        self.assertAlmostEqual(tuner.shift_hz, -300.0, delta=25.0)

    def test_it_stays_while_locked_and_without_auto_tune(self):
        for auto_tune, locked in ((True, True), (False, False)):
            with self.subTest(auto_tune=auto_tune):
                tuner = rade.Tuner(auto_tune=auto_tune)
                self.assertFalse(tuner.update(carriers(300.0)[:tuner.band.block], locked))
                self.assertEqual(tuner.shift_hz, 0.0)

    def test_a_sync_near_the_edge_is_moved_to_the_middle(self):
        tuner = rade.Tuner(auto_tune=True)
        tuner.shift_hz = -151.0
        for _ in range(tuner.FINE_AFTER - 1):
            tuner.follow(True, -26.0)
        self.assertEqual(tuner.shift_hz, -151.0)  # not on the first measurements
        tuner.follow(True, -26.0)
        self.assertEqual(tuner.shift_hz, -125.0)
        for _ in range(2 * tuner.FINE_AFTER):
            tuner.follow(True, -3.0)
        self.assertEqual(tuner.shift_hz, -125.0)  # near enough: a sync is not disturbed

    def test_the_old_measurement_does_not_move_it_twice(self):
        tuner = rade.Tuner(auto_tune=True)
        tuner.shift_hz = -151.0
        for _ in range(3 * tuner.FINE_AFTER):  # the modem still reports what it measured before the step
            tuner.follow(True, -26.0)
        self.assertEqual(tuner.shift_hz, -125.0)
        tuner.follow(False, 0.0)  # it synced anew: its measurement counts again
        for _ in range(tuner.FINE_AFTER):
            tuner.follow(True, 22.0)
        self.assertEqual(tuner.shift_hz, -147.0)

    def test_the_modems_hint_moves_it_by_a_carrier(self):
        tuner = rade.Tuner(auto_tune=True)
        tuner.update(carriers()[:tuner.band.block], True)  # a signal to be seen
        self.assertTrue(tuner.hint(+1))  # too high: down
        self.assertEqual(tuner.shift_hz, -62.5)
        self.assertTrue(tuner.hint(-1))
        self.assertEqual(tuner.shift_hz, 0.0)
        self.assertFalse(tuner.hint(0))
        self.assertFalse(rade.Tuner(auto_tune=False).hint(+1))

    def test_without_auto_tune_nothing_is_followed(self):
        tuner = rade.Tuner(auto_tune=False)
        for _ in range(3 * tuner.FINE_AFTER):
            tuner.follow(True, -26.0)
        self.assertEqual(tuner.shift_hz, 0.0)

    def test_a_sync_beside_the_signal_is_not_believed(self):
        tuner = rade.Tuner(auto_tune=False)
        tuner.update(carriers(125.0)[:tuner.band.block], False)
        self.assertTrue(tuner.plausible(125.0))
        self.assertFalse(tuner.plausible(0.0))
        self.assertFalse(tuner.plausible(500.0))

    def test_the_shift_keeps_its_phase_from_call_to_call(self):
        tuner = rade.Tuner(auto_tune=True)
        tuner.shift_hz = 123.0
        parts = np.concatenate([tuner.rotate(np.ones(n, np.complex64)) for n in (100, 7, 893)])
        np.testing.assert_allclose(parts, np.exp(2j * np.pi * 123.0 * np.arange(1000) / RATE), atol=1e-5)


@unittest.skipUnless(rade_ctypes.RADE_AVAILABLE, "librade.so not built -- ./install.sh rade")
class DecoderTests(unittest.TestCase):
    def decode(self, offset_hz, auto_tune=True, level=1.0):
        tx = rade_ctypes.RadeSession()
        self.addCleanup(tx.close)
        rng = np.random.default_rng(1)
        iq = np.concatenate([tx.tx((rng.standard_normal(tx.n_features_in_out) * 0.3).astype(np.float32))
                             for _ in range(300)])  # 12 s
        iq = level * iq * np.exp(2j * np.pi * offset_hz * np.arange(len(iq)) / RATE)
        decoder = rade.RadeDecoder(auto_tune=auto_tune)
        self.addCleanup(decoder.close)
        tb = gr.top_block()
        sink = blocks.vector_sink_s()
        tb.connect(blocks.vector_source_c(iq.astype(np.complex64).tolist()), decoder, sink)
        tb.run()
        return decoder, len(sink.data()) / 16000

    def test_a_signal_off_the_frequency_is_found(self):
        for offset in (20.0, 125.0, -375.0, 550.0):
            with self.subTest(offset=offset):
                decoder, seconds = self.decode(offset)
                self.assertTrue(decoder.locked)
                self.assertAlmostEqual(decoder.offset_hz, offset, delta=5.0)
                self.assertGreater(seconds, 9.0)

    def test_the_modem_says_which_way_it_is_off(self):
        for offset, sign in ((60.0, 1), (-60.0, -1)):
            with self.subTest(offset=offset):
                tx, rx = rade_ctypes.RadeSession(), rade_ctypes.RadeSession()
                self.addCleanup(tx.close), self.addCleanup(rx.close)
                rng = np.random.default_rng(1)
                iq = np.concatenate([tx.tx((rng.standard_normal(tx.n_features_in_out) * 0.3).astype(np.float32))
                                     for _ in range(100)])
                iq = (iq * np.exp(2j * np.pi * offset * np.arange(len(iq)) / RATE)).astype(np.complex64)
                said, pos = set(), 0
                while pos + rx.nin() <= len(iq):
                    n = rx.nin()
                    rx.rx(iq[pos:pos + n])
                    pos += n
                    said.add(rx.mistune())
                self.assertEqual(said - {0}, {sign})

    def test_the_hint_brings_in_what_the_spectrum_leaves(self):
        with mock.patch.object(rade.Tuner, "RETUNE_HZ", 80.0):  # as if the spectrum saw the signal in its place
            decoder, seconds = self.decode(55.0)
        self.assertTrue(decoder.locked)
        self.assertAlmostEqual(decoder.offset_hz, 55.0, delta=5.0)

    def test_a_weak_and_a_strong_input_decode_alike(self):
        for level in (0.001, 20.0):
            with self.subTest(level=level):
                self.assertTrue(self.decode(20.0, level=level)[0].locked)

    def test_without_auto_tune_the_false_sync_gives_no_audio(self):
        decoder, seconds = self.decode(125.0, auto_tune=False)
        self.assertFalse(decoder.locked)
        self.assertLess(seconds, 1.0)


if __name__ == "__main__":
    unittest.main()
