"""The TX flowgraph's own pacing: a reserve queued for audio from a file, and no long sleeps that hold up unlock()."""
import os
import tempfile
import time
import unittest
import wave

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pluto_tx import config, devices
from pluto_tx import flowgraph as txf
from tests import fakes
from tests.test_dmr_tx import DacSink


class QueueingDevice(fakes.FakeTxDevice):
    """Takes samples in real time and can queue a second of them, as a HackRF's 15 buffers do."""

    def build_sink(self):
        self.sink = DacSink(rate=self.sample_rate_hz, queue_s=1.0)
        return self.sink


class ReserveTests(unittest.TestCase):
    def test_file_audio_runs_ahead_of_the_device(self):
        fakes.register_tx()
        path = os.path.join(tempfile.mkdtemp(), "tone.wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48_000)
            w.writeframes((12_000 * np.sin(2 * np.pi * np.arange(48_000) / 48)).astype("<i2").tobytes())
        real, devices.DEVICE_REGISTRY["fake"] = devices.DEVICE_REGISTRY["fake"], QueueingDevice
        self.addCleanup(devices.DEVICE_REGISTRY.__setitem__, "fake", real)
        fg = txf.PlutoTxFlowgraph(device_type="fake", mode=txf.PlutoTxFlowgraph.MODE_FM,
                                  source=txf.PlutoTxFlowgraph.SRC_FILE, wav_path=path)
        fg.start()
        self.addCleanup(lambda: (fg.stop(), fg.wait()))
        fg.key_ptt()
        sink = fg.device.sink
        time.sleep(1.5)
        self.assertGreater(sink.end - time.monotonic(), config.FILE_LEAD_S - 0.1)
        gaps = len(sink.gaps)
        time.sleep(2.0)
        self.assertEqual(len(sink.gaps), gaps)
        fg.lock()  # as when a HackRF's sink is rebuilt: the flowgraph restarts with nothing queued
        sink.end, restarted = None, time.monotonic()
        fg.unlock()
        time.sleep(1.5)
        self.assertGreater(sink.end - time.monotonic(), config.FILE_LEAD_S - 0.1,
                           f"{time.monotonic() - restarted:.1f} s after the restart")

    def test_unlock_does_not_wait_for_a_sleeping_throttle(self):
        fakes.register_tx()
        fg = txf.PlutoTxFlowgraph(device_type="fake", mode=txf.PlutoTxFlowgraph.MODE_FM)
        fg.start()
        self.addCleanup(lambda: (fg.stop(), fg.wait()))
        took = []
        for pause in (0.4, 1.1, 0.7, 1.6, 0.5, 1.3):  # any moment in a throttle's sleep
            time.sleep(pause)
            t0 = time.monotonic()
            fg.lock()
            fg.unlock()
            took.append(time.monotonic() - t0)
        self.assertLess(max(took), 0.5, took)


if __name__ == "__main__":
    unittest.main()
