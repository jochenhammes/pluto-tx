"""The HackRF source must only be read in whole USB transfers (SoapyHackRF serves stale samples otherwise)."""
import unittest
from unittest import mock

from pluto_advanced_rx.devices import hackrf


class WholeTransferTests(unittest.TestCase):
    def test_the_source_reads_whole_usb_transfers(self):
        with mock.patch.object(hackrf.soapy, "source") as source:
            hackrf.HackRFDevice("", 433_450_000.0, 4_000_000, None).build_source()
        self.assertEqual(hackrf.TRANSFER_SAMPLES, 262_144 // 2)  # libhackrf's transfer, int8 I and Q
        source.return_value.set_output_multiple.assert_called_once_with(hackrf.TRANSFER_SAMPLES)
        source.return_value.set_min_output_buffer.assert_called_once_with(4 * hackrf.TRANSFER_SAMPLES)


if __name__ == "__main__":
    unittest.main()
