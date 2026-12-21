"""`pluto-cli rx wfm`: the receiver fed with the output of `pluto-cli tx wfm`'s signal chain (no hardware)."""
import contextlib
import io
import unittest

import numpy as np
from gnuradio import blocks, gr

from pluto_cli import app, wfm, wfm_rx


def transmit(source, seconds=1.0, rate=wfm.QUAD_RATES["pluto"], **kwargs):
    """IQ of the transmitter's signal chain, the PTT gate open."""
    sink = blocks.vector_sink_c()
    head = blocks.head(gr.sizeof_gr_complex, int(seconds * rate))

    class Tb(wfm.WfmTxFlowgraph):
        def connect(self, *blks):
            if blks and blks[-1] is sink:
                super().connect(blks[0], head, sink)
            else:
                super().connect(*blks)

    tb = Tb(source, sink=sink, quad_rate=rate, **kwargs)
    tb.gate.set_k(1.0 + 0j)
    tb.run()
    return np.array(sink.data(), dtype=np.complex64)


def receive(iq, rate=wfm.QUAD_RATES["pluto"], **kwargs):
    """(left, right, flowgraph) with the first 0.3 s (filters, PLL) cut off."""
    left, right = blocks.vector_sink_f(), blocks.vector_sink_f()
    tb = wfm_rx.WfmRxFlowgraph(source=blocks.vector_source_c(iq.tolist()), sample_rate=rate, sink=(left, right), **kwargs)
    tb.run()
    skip = int(0.3 * wfm_rx.AUDIO_RATE)
    return np.array(left.data())[skip:], np.array(right.data())[skip:], tb


def tone(x, hz, fs=wfm_rx.AUDIO_RATE):
    n = np.arange(len(x))
    w = np.hanning(len(x))
    return 2 * np.sum(x * w * np.exp(-2j * np.pi * hz * n / fs)) / np.sum(w)


def db(a, b):
    return 20 * np.log10(abs(a) / max(abs(b), 1e-12))


class WfmRoundTrip(unittest.TestCase):
    def test_left_channel_level_and_separation(self):
        iq = transmit(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0)
        left, right, tb = receive(iq, deemphasis_us=0)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.02)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 38)
        self.assertTrue(tb.stereo_active())
        self.assertAlmostEqual(tb.pilot_deviation_hz(), 7_500, delta=500)

    def test_right_channel_is_not_swapped(self):
        iq = transmit(("tone", 0.0, 3000.0, 0.5), preemphasis_us=0)
        left, right, _ = receive(iq, deemphasis_us=0)
        self.assertAlmostEqual(abs(tone(right, 3000)), 0.5, delta=0.02)
        self.assertGreater(db(tone(right, 3000), tone(left, 3000)), 38)

    def test_both_channels_different_tones(self):
        iq = transmit(("tone", 1000.0, 400.0, 0.5), preemphasis_us=0)
        left, right, _ = receive(iq, deemphasis_us=0)
        self.assertGreater(db(tone(left, 1000), tone(left, 400)), 38)
        self.assertGreater(db(tone(right, 400), tone(right, 1000)), 38)

    def test_mono_transmitter_is_mono_without_a_pilot(self):
        iq = transmit(("tone", 1000.0, 1000.0, 0.5), stereo=False, preemphasis_us=0)
        left, right, tb = receive(iq, deemphasis_us=0)
        self.assertFalse(tb.stereo_active())
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.02)
        np.testing.assert_allclose(left, right, atol=1e-6)

    def test_mono_option_on_a_stereo_signal(self):
        iq = transmit(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0)
        left, right, tb = receive(iq, deemphasis_us=0, stereo=False)
        self.assertFalse(tb.stereo_active())
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.9 * 0.25, delta=0.01)  # (L+R)/2 of a stereo signal's 90 % audio share
        np.testing.assert_allclose(left, right, atol=1e-6)

    def test_deemphasis_undoes_the_transmitters_preemphasis(self):
        level = {}
        for hz in (1000.0, 10_000.0):
            iq = transmit(("tone", hz, hz, 0.1), seconds=0.6)
            left, _, _ = receive(iq, deemphasis_us=50)
            level[hz] = abs(tone(left, hz))
        self.assertAlmostEqual(db(level[10_000.0], level[1000.0]), 0.0, delta=1.0)

    def test_deemphasis_alone_follows_the_curve(self):
        level = {}
        for hz in (1000.0, 10_000.0):
            iq = transmit(("tone", hz, hz, 0.1), seconds=0.6, preemphasis_us=0)
            left, _, _ = receive(iq, deemphasis_us=50)
            level[hz] = abs(tone(left, hz))
        expected = -db(abs(1 + 2j * np.pi * 10_000 * 50e-6), abs(1 + 2j * np.pi * 1000 * 50e-6))
        self.assertAlmostEqual(db(level[10_000.0], level[1000.0]), expected, delta=0.6)

    def test_hackrf_sample_rate(self):
        """2 MS/s is no multiple of the demodulator rate: rational resampling."""
        rate = wfm.QUAD_RATES["hackrf"]
        iq = transmit(("tone", 1000.0, 0.0, 0.5), rate=rate, preemphasis_us=0)
        left, right, tb = receive(iq, rate=rate, deemphasis_us=0)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.02)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 38)
        self.assertTrue(tb.stereo_active())

    def test_rtlsdr_sample_rate(self):
        rate = 2_400_000
        iq = transmit(("tone", 1000.0, 0.0, 0.5), rate=rate, preemphasis_us=0)
        left, right, _ = receive(iq, rate=rate, deemphasis_us=0)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.02)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 38)

    def test_lo_leakage_in_the_middle_of_the_band(self):
        """A device's DC spike stronger than the station: lost when the station is dead centre, fine when the device
        was tuned wfm_rx.LO_OFFSET_HZ below it (the way run_wfm_rx tunes every device)."""
        rate = wfm.QUAD_RATES["pluto"]
        iq = transmit(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0)
        weak = iq * np.complex64(0.05)
        spike = np.complex64(0.2)
        left, _, _ = receive(weak + spike, deemphasis_us=0)
        self.assertLess(abs(tone(left, 1000)), 0.1)  # the problem: the spike captures the demodulator
        shift = np.exp(2j * np.pi * wfm_rx.LO_OFFSET_HZ * np.arange(len(iq)) / rate).astype(np.complex64)
        left, right, tb = receive(weak * shift + spike, deemphasis_us=0, lo_offset_hz=wfm_rx.LO_OFFSET_HZ)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.03)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 38)
        self.assertTrue(tb.stereo_active())

    def test_tuned_off_centre(self):
        rate = wfm.QUAD_RATES["pluto"]
        iq = transmit(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0)
        shifted = iq * np.exp(2j * np.pi * 15_000 * np.arange(len(iq)) / rate).astype(np.complex64)
        left, right, tb = receive(shifted, deemphasis_us=0)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.03)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 30)
        self.assertLess(abs(np.mean(left)), 0.01)  # no constant from the offset
        self.assertTrue(tb.stereo_active())

    def test_stereo_survives_a_noisy_channel_and_is_off_in_a_hopeless_one(self):
        iq = transmit(("tone", 1000.0, 0.0, 0.5), preemphasis_us=0, seconds=1.5)
        rng = np.random.default_rng(2)
        power = np.mean(np.abs(iq) ** 2)
        results = {}
        for snr_db in (20, 0):
            sigma = np.sqrt(power / (2 * 10 ** (snr_db / 10)) * wfm.QUAD_RATES["pluto"] / 240_000)
            noise = (rng.normal(size=len(iq)) + 1j * rng.normal(size=len(iq))) * sigma
            left, right, tb = receive((iq + noise).astype(np.complex64), deemphasis_us=0)
            results[snr_db] = (tb.stereo_active(), db(tone(left, 1000), tone(right, 1000)))
        self.assertTrue(results[20][0])
        self.assertGreater(results[20][1], 35)
        self.assertFalse(results[0][0])

    def test_noise_alone_does_not_switch_stereo_on(self):
        rng = np.random.default_rng(1)
        noise = (rng.normal(size=1_152_000) + 1j * rng.normal(size=1_152_000)).astype(np.complex64) * 0.1
        _, _, tb = receive(noise)
        self.assertFalse(tb.stereo_active())

    def test_volume_and_overload_protection(self):
        iq = transmit(("tone", 1000.0, 1000.0, 0.9), preemphasis_us=0)
        left, _, _ = receive(iq, deemphasis_us=0, volume_db=20)
        self.assertLessEqual(np.max(np.abs(left)), 1.0001)


class WfmRxSession(unittest.TestCase):
    def test_events_of_a_session(self):
        import json
        import types
        iq = transmit(("tone", 1000.0, 400.0, 0.5), seconds=1.5)
        left, right = blocks.vector_sink_f(), blocks.vector_sink_f()
        tb = wfm_rx.WfmRxFlowgraph(source=blocks.vector_source_c(iq.tolist()), sample_rate=wfm.QUAD_RATES["pluto"],
                                   sink=(left, right))
        args = types.SimpleNamespace(duration=1.2, status_interval=0.5)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = wfm_rx.run_session(tb, args, wfm_rx.runtime.Emitter(True))
        self.assertEqual(code, 0)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        names = [e["event"] for e in events]
        self.assertEqual(names[0], "started")
        self.assertEqual(names[-1], "shutdown")
        stereo = [e for e in events if e["event"] == "wfm_stereo"]
        self.assertEqual([e["stereo"] for e in stereo], [True])
        self.assertAlmostEqual(stereo[0]["pilot_khz"], 7.5, delta=0.6)
        levels = [e for e in events if e["event"] == "wfm_level"]
        self.assertGreaterEqual(len(levels), 1)
        self.assertTrue(levels[0]["stereo"])
        self.assertAlmostEqual(levels[0]["channel_dbfs"], 0.0, delta=1.0)  # the transmitter chain is full scale


class WfmRxCommand(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app.main(["rx", "wfm", *argv])
        return code, out.getvalue()

    def test_frequency_outside_the_device(self):
        code, out = self.run_cli("--device", "rtlsdr", "--freq", "2e9")
        self.assertEqual(code, 1)
        self.assertIn("receives", out)

    def test_bandwidth_the_device_does_not_offer(self):
        code, out = self.run_cli("--device", "hackrf", "--freq", "100e6", "--bandwidth", "3000000")
        self.assertEqual(code, 1)
        self.assertIn("not available", out)

    def test_needs_a_frequency(self):
        with self.assertRaises(SystemExit):
            self.run_cli("--device", "hackrf")

    def test_gain_option_the_device_does_not_have(self):
        code, out = self.run_cli("--device", "hackrf", "--freq", "100e6", "--gain", "30")
        self.assertEqual(code, 1)
        self.assertIn("no effect", out)


if __name__ == "__main__":
    unittest.main()
