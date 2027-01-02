"""RADE Auto Fine-Tune in the receive GUI: a RADE V2 signal lies 1.1-1.9 kHz ABOVE the tuned frequency."""
import os
import time
import unittest
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from gnuradio import blocks, filter, gr

from pluto_advanced_rx import config, rade_autotune, rade_ctypes


def spectrum(dial_offset_hz, dc, fft_size=2048, rate=62_500, frames=20):
    """A waterfall row in dB of 15 carriers 50 Hz apart, from 1150 Hz above `dial_offset_hz` on."""
    rng = np.random.default_rng(2)
    t = np.arange(fft_size * frames) / rate
    x = sum(np.exp(2j * (np.pi * (dial_offset_hz + 1150 + 50 * k) * t + np.pi * rng.random())) for k in range(15))
    x = x / 15 + dc + 0.002 * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
    parts = x.reshape(frames, fft_size) * np.hanning(fft_size)
    return 10 * np.log10(np.mean(np.abs(np.fft.fftshift(np.fft.fft(parts), axes=1)) ** 2, axis=0) + 1e-20)


class EstimateTests(unittest.TestCase):
    def test_the_dial_lands_below_the_signal_not_on_it(self):
        for offset in (-400.0, 0.0, 151.0, 600.0):
            with self.subTest(offset=offset):
                got = rade_autotune.estimate_dial_hz(
                    spectrum(offset, dc=0.5), 0.0, 62_500, 0.0, 0.0, config.RADE_OFDM_CENTER_HZ,
                    config.FINE_TUNE_RANGE_HZ, exclude_radius_hz=config.RADE_AUTOTUNE_NOISE_EXCLUDE_HZ)
                self.assertAlmostEqual(got, offset, delta=50.0)

    def test_the_sweep_leaves_no_gaps(self):
        tried = sorted((0,) + config.RADE_AUTOTUNE_FREQ_SWEEP_STEPS_HZ)
        self.assertLessEqual(max(np.diff(tried)), 1200)  # the decoder's own +-600 Hz


@unittest.skipUnless(rade_ctypes.RADE_AVAILABLE, "librade.so not built -- ./install.sh rade")
class GuiTests(unittest.TestCase):
    RATE = 1_000_000
    DIAL = 432_150_000.0

    def test_auto_fine_tune_finds_a_transmission_1151_hz_off(self):
        self.auto_fine_tune()  # beyond the +-600 Hz the decoder finds by itself

    def test_a_lock_off_centre_is_centred(self):
        # The estimate lands 300 Hz low: the decoder locks there, and the dial is moved the rest of the way.
        with mock.patch.object(rade_autotune, "estimate_dial_hz", return_value=self.DIAL + 851.0):
            self.auto_fine_tune()

    def auto_fine_tune(self):
        from PyQt5 import QtWidgets
        from pluto_advanced_rx import gui, flowgraph as rxf
        from tests import fakes
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        signal = self.transmission()
        rate, transmitted = self.RATE, self.DIAL + 1151.0

        class Radio(gr.sync_block):
            """Plays the transmission in real time as a receiver tuned to device.frequency_hz hears it."""

            def __init__(self, device):
                gr.sync_block.__init__(self, "radio", [], [np.complex64])
                self.device, self.n, self.phase, self.t0 = device, 0, 0.0, None

            def work(self, input_items, output_items):
                self.t0 = self.t0 or time.monotonic()
                n = min(len(output_items[0]), 8192)
                time.sleep(max(0.0, (self.n + n) / rate - (time.monotonic() - self.t0)))
                step = 2 * np.pi * (transmitted - self.device.frequency_hz) / rate
                x = signal[(self.n + np.arange(n)) % len(signal)] * np.exp(1j * (self.phase + step * np.arange(n)))
                output_items[0][:n] = x + 0.05  # and the receiver's own DC spike
                self.phase = (self.phase + step * n) % (2 * np.pi)
                self.n += n
                return n

        device = fakes.make_fake_rx(np.zeros(1, np.complex64), rate)
        device.build_source = lambda self: Radio(self)
        device.set_frequency = lambda self, hz: setattr(self, "frequency_hz", hz)
        window = gui.MainWindow("x")
        window.tb = rxf.AdvancedRxFlowgraph(uri="x", frequency=self.DIAL, sample_rate=rate, device_type="fake",
                                            demod_mode=rxf.AdvancedRxFlowgraph.MODE_RADE)
        window.demod_combo.setCurrentIndex(window.demod_combo.findData(rxf.AdvancedRxFlowgraph.MODE_RADE))
        window.tb.start()
        self.addCleanup(lambda: (window.tb.stop(), window.tb.wait()))
        time.sleep(1.0)
        window._on_autotune_clicked()
        deadline = time.monotonic() + 60
        while window._autotune_token is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertTrue(window.tb.rade_decoder.locked, window.rade_status_label.text())
        self.assertAlmostEqual(window.tb.fine_offset_hz, 1151.0, delta=20.0)
        window._poll_fft()  # the next poll must not write over the result
        self.assertIn("locked", window.rade_status_label.text())

    def transmission(self):
        """12 s of RADE V2 at the device's sample rate."""
        tx = rade_ctypes.RadeSession()
        rng = np.random.default_rng(1)
        iq = np.concatenate([tx.tx((rng.standard_normal(tx.n_features_in_out) * 0.3).astype(np.float32))
                             for _ in range(300)])
        tb = gr.top_block()
        sink = blocks.vector_sink_c()
        tb.connect(blocks.vector_source_c(iq.tolist()), filter.rational_resampler_ccc(self.RATE // 8000, 1), sink)
        tb.run()
        noise = 0.002 * (rng.standard_normal(len(sink.data())) + 1j * rng.standard_normal(len(sink.data())))
        return (0.3 * np.array(sink.data()) + noise).astype(np.complex64)
