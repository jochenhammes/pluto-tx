"""`pluto-cli tx wfm`: the signal chain demodulated offline (no hardware)."""
import contextlib
import io
import os
import threading
import unittest

import numpy as np
from gnuradio import blocks, gr
from scipy.signal import resample_poly

from pluto_cli import app, wfm
from tests import wfm_demod


RATE = wfm.QUAD_RATES["pluto"]


def run(source, **kwargs):
    sink = blocks.vector_sink_c()
    head = blocks.head(gr.sizeof_gr_complex, int(0.5 * RATE))

    class Tb(wfm.WfmTxFlowgraph):
        def connect(self, *blks):
            if blks and blks[-1] is sink:
                super().connect(blks[0], head, sink)
            else:
                super().connect(*blks)

    tb = Tb(source, sink=sink, **kwargs)
    tb.gate.set_k(1.0 + 0j)
    tb.run()
    iq = np.array(sink.data(), dtype=np.complex64)
    mpx, offset = wfm_demod.discriminate(iq, RATE)
    return mpx[19_200:-4_800], offset


def db(a, b):
    return 20 * np.log10(abs(a) / max(abs(b), 1e-12))


class WfmSignal(unittest.TestCase):
    def test_stereo_separation_pilot_and_deviation(self):
        mpx, offset = run(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0)
        left, right, pilot = wfm_demod.decode(mpx)
        self.assertLess(abs(offset), 200)
        self.assertAlmostEqual(pilot, 7_500, delta=150)
        self.assertAlmostEqual(abs(wfm_demod.tone(left, 1000)), 0.9 * 0.5 * 75_000, delta=700)
        self.assertGreater(db(wfm_demod.tone(left, 1000), wfm_demod.tone(right, 1000)), 40)

    def test_hackrf_sample_rate(self):
        """2 MS/s is no multiple of the multiplex rate: rational resampling, checked after resampling back."""
        rate = wfm.QUAD_RATES["hackrf"]
        sink, head = blocks.vector_sink_c(), blocks.head(gr.sizeof_gr_complex, rate // 2)

        class Tb(wfm.WfmTxFlowgraph):
            def connect(self, *blks):
                if blks and blks[-1] is sink:
                    super().connect(blks[0], head, sink)
                else:
                    super().connect(*blks)

        tb = Tb(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0, sink=sink, quad_rate=rate)
        tb.gate.set_k(1.0 + 0j)
        tb.run()
        iq = resample_poly(np.array(sink.data()), 144, 125)  # -> 2.304 MS/s
        mpx, _ = wfm_demod.discriminate(iq, RATE)
        left, right, pilot = wfm_demod.decode(mpx[19_200:-4_800])
        self.assertAlmostEqual(pilot, 7_500, delta=150)
        self.assertAlmostEqual(abs(wfm_demod.tone(left, 1000)), 0.9 * 0.5 * 75_000, delta=700)
        self.assertGreater(db(wfm_demod.tone(left, 1000), wfm_demod.tone(right, 1000)), 40)

    def test_right_channel(self):
        mpx, _ = run(("tone", 0.0, 3000.0, 0.5))
        left, right, _ = wfm_demod.decode(mpx)
        self.assertGreater(db(wfm_demod.tone(right, 3000), wfm_demod.tone(left, 3000)), 40)

    def test_mono_has_no_pilot(self):
        mpx, _ = run(("tone", 1000.0, 1000.0, 0.5), stereo=False, preemphasis_us=0)
        self.assertLess(abs(wfm_demod.tone(mpx, 19_000)), 10)
        self.assertAlmostEqual(abs(wfm_demod.tone(mpx, 1000)), 0.5 * 75_000, delta=700)

    def test_preemphasis_50us(self):
        level = {}
        for hz in (1000.0, 10_000.0):
            mpx, _ = run(("tone", hz, hz, 0.1), stereo=False)
            level[hz] = abs(wfm_demod.tone(mpx, hz))
        expected = db(abs(1 + 2j * np.pi * 10_000 * 50e-6), abs(1 + 2j * np.pi * 1000 * 50e-6))
        self.assertAlmostEqual(db(level[10_000.0], level[1000.0]), expected, delta=0.6)

    def test_overdrive_stays_within_the_deviation(self):
        mpx, _ = run(("tone", 5000.0, 7000.0, 1.0), audio_gain_db=12)
        self.assertLess(np.max(np.abs(mpx)), 1.05 * 75_000)


class WfmStdin(unittest.TestCase):
    def test_pcm_pipe_then_silence(self):
        t = np.arange(wfm.AUDIO_RATE // 2) / wfm.AUDIO_RATE
        pcm = np.stack([0.5 * np.sin(2 * np.pi * 1000 * t), 0.25 * np.sin(2 * np.pi * 3000 * t)], 1)
        data = (pcm * 32767).astype("<i2").tobytes()
        read_fd, write_fd = os.pipe()

        def feed():
            with os.fdopen(write_fd, "wb", buffering=0) as pipe:
                for i in range(1, len(data), 4001):  # odd chunk sizes split frames
                    pipe.write(data[i:i + 4001])

        writer = threading.Thread(target=feed)
        writer.start()
        block = wfm.PcmStdinSource(read_fd, data[:1])
        sinks = [blocks.vector_sink_f(), blocks.vector_sink_f()]
        heads = [blocks.head(gr.sizeof_float, len(t) + 1000) for _ in sinks]
        tb = gr.top_block()
        for ch in (0, 1):
            tb.connect((block, ch), heads[ch], sinks[ch])
        tb.run()
        writer.join()
        os.close(read_fd)
        for ch in (0, 1):
            out = np.array(sinks[ch].data())
            np.testing.assert_allclose(out[:len(t)], pcm[:, ch], atol=1e-4)
            self.assertFalse(out[len(t):].any())
        self.assertTrue(block.ended.is_set())

    def test_needs_yes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app.main(["tx", "wfm", "--freq", "433e6", "--source", "stdin"])
        self.assertEqual(code, 1)
        self.assertIn("--yes", out.getvalue())


if __name__ == "__main__":
    unittest.main()
