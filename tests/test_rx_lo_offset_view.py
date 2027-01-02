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
