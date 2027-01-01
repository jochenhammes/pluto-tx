"""The HackRF source must only be read in whole USB transfers (SoapyHackRF serves stale samples otherwise)."""
import unittest
from unittest import mock

import numpy as np
from gnuradio import blocks

from pluto_advanced_rx import flowgraph as rxf
from pluto_advanced_rx.devices import hackrf
from tests import fakes


class WholeTransferTests(unittest.TestCase):
    def test_the_source_reads_whole_usb_transfers(self):
        with mock.patch.object(hackrf.soapy, "source") as source:
            hackrf.HackRFDevice("", 433_450_000.0, 4_000_000, None).build_source()
        self.assertEqual(hackrf.TRANSFER_SAMPLES, 262_144 // 2)  # libhackrf's transfer, int8 I and Q
        source.return_value.set_output_multiple.assert_called_once_with(hackrf.TRANSFER_SAMPLES)
        source.return_value.set_min_output_buffer.assert_called_once_with(4 * hackrf.TRANSFER_SAMPLES)


class DcAvoidTests(unittest.TestCase):
    """A device with a dc_avoid_offset_hz is tuned beside the channel, and the branches get the channel back at 0 Hz."""
    RATE, OFFSET, F = 1_000_000, 250_000.0, 433_450_000.0

    def build(self, iq, **kwargs):
        self.tuned = []
        device = fakes.make_fake_rx(iq, self.RATE)
        device.dc_avoid_offset_hz = self.OFFSET
        device.set_frequency = lambda dev, hz: self.tuned.append(hz)
        return rxf.AdvancedRxFlowgraph(uri="x", frequency=self.F, sample_rate=self.RATE, device_type="fake", **kwargs)

    def test_hackrf_asks_for_it(self):
        self.assertEqual(hackrf.HackRFDevice.dc_avoid_offset_hz, self.OFFSET)

    def test_narrowband_modes_are_tuned_beside_the_channel(self):
        tone = np.exp(2j * np.pi * (self.OFFSET + 1000) * np.arange(self.RATE) / self.RATE).astype(np.complex64)
        rx = self.build(tone, demod_mode=rxf.AdvancedRxFlowgraph.MODE_FM)
        sink = blocks.vector_sink_c()
        rx.connect(rx.if_filter, sink)
        self.assertEqual(rx.spectrum_center_hz(), self.F - self.OFFSET)
        rx.set_frequency(self.F + 1e6)
        self.assertEqual(self.tuned[-1], self.F + 1e6 - self.OFFSET)
        rx.start()
        rx.wait()
        x = np.array(sink.data(), np.complex64)[1000:]
        measured = np.median(np.angle(x[1:] * np.conj(x[:-1]))) * rx.if_rate / (2 * np.pi)
        self.assertAlmostEqual(measured, 1000.0, delta=5.0)

    def test_wideband_digimodes_keep_the_raw_spectrum(self):
        offset = rxf.AdvancedRxFlowgraph._lo_offset_for
        self.assertEqual(offset(hackrf.HackRFDevice, 4_000_000, rxf.AdvancedRxFlowgraph.MODE_FM, "adsb"), 0.0)
        self.assertEqual(offset(hackrf.HackRFDevice, 4_000_000, rxf.AdvancedRxFlowgraph.MODE_FM, "adsl"), 0.0)
        self.assertEqual(offset(hackrf.HackRFDevice, 4_000_000, rxf.AdvancedRxFlowgraph.MODE_FM, "pocsag"), self.OFFSET)


if __name__ == "__main__":
    unittest.main()
