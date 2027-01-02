"""A device tuned beside its channel (LO offset): the zoomed waterfall must still show the channel."""
import unittest

import numpy as np

from pluto_advanced_rx import flowgraph as rxf
from pluto_advanced_rx import dmr_ctypes
from tests import fakes

RATE = 2_000_000
CHANNEL = 438_500_000.0


@unittest.skipUnless(dmr_ctypes.DMR_AVAILABLE, "libplutodv.so not built -- ./install.sh digital")
class ZoomedViewTests(unittest.TestCase):
    def view_center(self, rx):
        return rx.spectrum_center_hz() + rx.fft_probe.view_offset_hz

    def test_the_zoom_stays_on_the_channel(self):
        fakes.make_fake_rx(np.zeros(1000, np.complex64), RATE)
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=CHANNEL, sample_rate=RATE, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_DMR)
        rx.start()  # the mode can only be changed on a running flowgraph
        self.addCleanup(rx.wait)
        self.addCleanup(rx.stop)
        rx.fft_probe.set_zoom(16)
        self.assertNotEqual(rx.lo_offset_hz, 0.0)
        self.assertAlmostEqual(self.view_center(rx), CHANNEL, delta=200)
        rx.set_demod_mode(rxf.AdvancedRxFlowgraph.MODE_FM)
        self.assertEqual(rx.lo_offset_hz, 0.0)
        self.assertAlmostEqual(self.view_center(rx), CHANNEL, delta=200)


class MovedViewTests(unittest.TestCase):
    """The waterfall dragged sideways: the receiver stays on its frequency."""

    FG = rxf.AdvancedRxFlowgraph

    def receiver(self, mode=None, rate=RATE, dc_avoid=0.0, **kwargs):
        device = fakes.make_fake_rx(np.zeros(1000, np.complex64), rate)
        device.dc_avoid_offset_hz = dc_avoid  # as on a HackRF
        device.set_frequency = lambda self, hz: setattr(self, "frequency_hz", hz)  # remembers where it was tuned
        rx = self.FG(uri="x", frequency=CHANNEL, sample_rate=rate, device_type="fake",
                     demod_mode=self.FG.MODE_FM if mode is None else mode, **kwargs)
        rx.start()
        self.addCleanup(rx.wait)
        self.addCleanup(rx.stop)
        return rx

    def view_center(self, rx):
        return rx.spectrum_center_hz() + rx.fft_probe.view_offset_hz

    def channel(self, rx):
        """The frequency the demodulator gets: what the device is tuned to plus what is mixed back."""
        return rx.device.frequency_hz + rx.lo_offset_hz

    def test_the_view_moves_and_the_frequency_stays(self):
        rx = self.receiver()
        for wanted, shown in ((CHANNEL + 300e3, CHANNEL + 300e3), (CHANNEL - 500e3, CHANNEL - 500e3),
                              (CHANNEL + 5e6, CHANNEL + 0.4 * RATE), (CHANNEL - 5e6, CHANNEL - 0.4 * RATE)):
            self.assertAlmostEqual(rx.set_view_center(wanted), shown, delta=1)
            self.assertAlmostEqual(self.view_center(rx), shown, delta=1)
            self.assertEqual(rx.nominal_freq_hz, CHANNEL)
            self.assertAlmostEqual(self.channel(rx), CHANNEL, delta=1)
        self.assertAlmostEqual(rx.set_view_center(None), CHANNEL, delta=1)
        self.assertEqual(rx.lo_offset_hz, 0.0)

    def test_the_lo_leakage_stays_out_of_the_channel(self):
        rx = self.receiver(dc_avoid=250e3)
        for wanted in (CHANNEL + 2e3, CHANNEL, CHANNEL - 2e3):
            rx.set_view_center(wanted)
            self.assertGreaterEqual(abs(rx.lo_offset_hz), 25e3)
            self.assertAlmostEqual(self.channel(rx), CHANNEL, delta=1)
        rx.set_view_center(None)
        self.assertEqual(rx.lo_offset_hz, 250e3)

    def test_zoomed_the_crop_moves_and_the_device_stays(self):
        rx = self.receiver()
        rx.set_fft_zoom(8)
        self.assertAlmostEqual(rx.set_view_center(CHANNEL + 300e3), CHANNEL + 300e3, delta=200)
        self.assertEqual(rx.lo_offset_hz, 0.0)
        far = rx.set_view_center(CHANNEL + 5e6)  # crop at the edge and the device moved as far as it may
        self.assertAlmostEqual(far, CHANNEL + 0.4 * RATE + (RATE - RATE / 8) / 2, delta=200)
        self.assertAlmostEqual(self.channel(rx), CHANNEL, delta=1)

    def test_tuning_brings_the_view_back(self):
        rx = self.receiver()
        rx.set_view_center(CHANNEL + 300e3)
        rx.set_frequency(CHANNEL + 100e3)
        self.assertIsNone(rx.view_shift_hz)
        self.assertEqual(rx.lo_offset_hz, 0.0)
        self.assertAlmostEqual(self.view_center(rx), CHANNEL + 100e3, delta=1)

    def test_the_mode_that_tunes_itself_does_not_move(self):
        rx = self.receiver(active_digimode="adsb", rate=2_400_000)
        self.assertIsNone(rx.set_view_center(CHANNEL + 300e3))
        self.assertEqual(rx.device.frequency_hz, CHANNEL)

    def test_wfm(self):
        rx = self.receiver(self.FG.MODE_WFM)
        base = rx.lo_offset_hz
        self.assertAlmostEqual(rx.set_view_center(CHANNEL + 400e3), CHANNEL + 400e3, delta=1)
        self.assertAlmostEqual(self.channel(rx), CHANNEL, delta=1)
        self.assertAlmostEqual(rx.wfm.oscillator.frequency(), -rx.lo_offset_hz, delta=1)
        rx.set_view_center(CHANNEL + base)
        self.assertGreaterEqual(abs(rx.lo_offset_hz), rx.wfm.channel_width_hz / 2)
        rx.set_view_center(None)
        self.assertEqual(rx.lo_offset_hz, base)

