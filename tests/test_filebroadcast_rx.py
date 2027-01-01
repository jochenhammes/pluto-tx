"""File Broadcast reception at a sample rate that is no multiple of the decoder's 500 kHz (RTL-SDR: 2.4 MS/s)."""
import os
import time
import unittest

import numpy as np
from scipy import signal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pluto_advanced_rx import flowgraph as rxf
from pluto_tx import flowgraph as txf
from tests import fakes

TX_RATE = 2_500_000
SIGNAL_HZ = 235_000  # what the 100 kbit/s GFSK occupies


class NoisyReceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fakes.register_tx()
        fg = txf.PlutoTxFlowgraph(device_type="fake", mode=txf.PlutoTxFlowgraph.MODE_FILEBROADCAST)
        fg.filebroadcast_planner.add_file("a.bin", bytes(range(256)) * 40)
        fg.start()
        time.sleep(0.3)
        fg.key_ptt()
        time.sleep(1.5)
        fg.unkey_ptt()
        fg.stop()
        fg.wait()
        x = np.array(fg.device.sink.data(), dtype=np.complex64)
        start = np.flatnonzero(np.abs(x) > 0.5)[0]
        cls.iq = x[start:start + TX_RATE]  # one second on the air

    def received(self, rate, snr_db):
        """Frames decoded at `rate` with the noise within the signal's own width snr_db below the signal."""
        x = signal.resample_poly(self.iq, rate // 20_000, TX_RATE // 20_000)
        noise = np.mean(np.abs(x) ** 2) / 10 ** (snr_db / 10) * rate / SIGNAL_HZ
        rng = np.random.default_rng(1)
        x = x + np.sqrt(noise / 2) * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
        fakes.make_fake_rx(x.astype(np.complex64), rate)
        frames = []
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=433_450_000.0, sample_rate=rate, device_type="fake",
                                     on_filebroadcast_frame=frames.append)
        rx.start()
        rx.wait()
        return len(frames)

    def test_rtl_sdr_rate_hears_as_well_as_the_pluto_rate(self):
        pluto = self.received(TX_RATE, 20)
        self.assertGreater(pluto, 100)
        self.assertGreater(self.received(2_400_000, 20), 0.9 * pluto)


if __name__ == "__main__":
    unittest.main()
