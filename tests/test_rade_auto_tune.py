"""RADE looks +-50Hz around the tuned frequency only; with auto_tune the decoder finds a signal further off."""
import unittest

import numpy as np
from gnuradio import blocks, gr

from pluto_advanced_rx import rade, rade_ctypes


class SweepTests(unittest.TestCase):
    def test_it_steps_until_locked_and_waits_there_for_the_next_over(self):
        sweep = rade.AcquisitionSweep(rate=8000)
        second = 8000
        self.assertFalse(sweep.update(second, False))
        self.assertTrue(sweep.update(second, False))  # past the dwell time
        self.assertEqual(sweep.shift_hz, 100.0)
        self.assertTrue(sweep.update(2 * second, False))
        self.assertEqual(sweep.shift_hz, -100.0)
        self.assertFalse(sweep.update(second, True))
        self.assertFalse(sweep.update(9 * second, False))  # the over has ended: stay
        self.assertTrue(sweep.update(2 * second, False))  # nothing came: search on
        self.assertEqual(sweep.shift_hz, 200.0)

    def test_the_steps_leave_no_gap_for_the_modems_own_range(self):
        shifts = sorted(rade.AcquisitionSweep.SHIFTS_HZ)
        self.assertLessEqual(max(np.diff(shifts)), 100.0)
        self.assertEqual(shifts[0], -shifts[-1])

    def test_the_shift_keeps_its_phase_from_call_to_call(self):
        sweep = rade.AcquisitionSweep(rate=8000)
        sweep.shift_hz = 123.0
        parts = np.concatenate([sweep.rotate(np.ones(n, np.complex64)) for n in (100, 7, 893)])
        np.testing.assert_allclose(parts, np.exp(2j * np.pi * 123.0 * np.arange(1000) / 8000), atol=1e-5)


@unittest.skipUnless(rade_ctypes.RADE_AVAILABLE, "librade.so not built -- ./install.sh rade")
class DecoderTests(unittest.TestCase):
    def decode(self, offset_hz, auto_tune=True):
        tx = rade_ctypes.RadeSession()
        rng = np.random.default_rng(1)
        iq = np.concatenate([tx.tx((rng.standard_normal(tx.n_features_in_out) * 0.3).astype(np.float32))
                             for _ in range(100)])  # 12 s
        iq = iq * np.exp(2j * np.pi * offset_hz * np.arange(len(iq)) / 8000)
        decoder = rade.RadeDecoder(auto_tune=auto_tune)
        self.addCleanup(decoder.close)
        tb = gr.top_block()
        tb.connect(blocks.vector_source_c(iq.astype(np.complex64).tolist()), decoder, blocks.null_sink(gr.sizeof_short))
        tb.run()
        return decoder

    def test_a_signal_far_off_is_found(self):
        for offset in (20.0, 150.0, -220.0):
            with self.subTest(offset=offset):
                decoder = self.decode(offset)
                self.assertTrue(decoder.locked)
                self.assertAlmostEqual(decoder.offset_hz, offset, delta=3.0)

    def test_without_it_there_is_no_lock_out_there(self):
        self.assertFalse(self.decode(150.0, auto_tune=False).locked)
