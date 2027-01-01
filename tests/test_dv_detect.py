"""Which digital voice mode is on the channel (pluto_advanced_rx/dv_detect.py), with synthetic signals of the four
modes, noise and analog FM. No radio."""
import contextlib
import io
import json
import math
import sys
import unittest
from unittest import mock

import numpy as np

from pluto_advanced_rx import dv_detect
from pluto_tx import dstar_codec, dv_tx, dv_voice
from pluto_tx import ysf_codec as ysf
from tests.test_dstar import NOT_BUILT, RATE, channel, resample, transmit


def m17_signal(seconds: float) -> np.ndarray:
    """What the detector looks at of an M17 stream: the sync word every 40 ms, random symbols in between."""
    rng = np.random.default_rng(7)
    modulator = dv_tx.Modulator(dv_tx.rrc_pulse(alpha=0.5), 800.0)
    sync = dv_detect._four_level(0xFF5D, 16)
    frames = [np.concatenate((sync, rng.choice([-3.0, -1.0, 1.0, 3.0], 184))) for _ in range(int(seconds / 0.04))]
    return modulator.modulate(np.concatenate(frames))


def dmr_signal(repeater: bool) -> np.ndarray:
    from pluto_advanced_rx import dmr_ctypes
    return resample(dmr_ctypes.testsignal(repeater), 12, 25)


def heard(iq: np.ndarray, piece: int = 960):
    """-> (the modes reported, seconds until the first report)"""
    detector = dv_detect.Detector()
    modes, first = set(), None
    for a in range(0, len(iq), piece):
        mode = detector.feed(iq[a:a + piece])
        if mode:
            modes.add(mode)
            first = (a + piece) / RATE if first is None else first
    return modes, first


class ModeTests(unittest.TestCase):
    def check(self, iq, expected, within_s=1.5):
        for name, kw in (("clean", {}), ("noisy, off by 800 Hz", dict(snr_db=12, offset_hz=800)),
                         ("inverted", dict(snr_db=20, offset_hz=-400, inverted=True))):
            with self.subTest(name):
                modes, first = heard(channel(iq, lead=0.0, **kw))
                self.assertEqual(modes, {expected})
                self.assertLess(first, within_s)

    @unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
    def test_dstar(self):
        self.check(transmit(dstar_codec.DstarTransmitter(my="N0CALL"), 3.0), "dstar")

    @unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
    def test_c4fm_wide_and_narrow(self):
        self.check(transmit(ysf.YsfTransmitter(my="N0CALL"), 3.0), "c4fm")
        self.check(transmit(ysf.YsfTransmitter(my="N0CALL", narrow=True), 3.0), "c4fm")

    def test_m17(self):
        self.check(m17_signal(3.0), "m17")

    def test_dmr_direct_mode_and_repeater(self):
        from pluto_advanced_rx import dmr_ctypes
        if not dmr_ctypes.DMR_AVAILABLE:
            self.skipTest(NOT_BUILT)
        for repeater in (False, True):
            with self.subTest(repeater=repeater):
                self.check(dmr_signal(repeater), "dmr")

    def test_it_lets_go_when_the_signal_is_gone(self):
        detector = dv_detect.Detector()
        iq = channel(m17_signal(2.0), snr_db=20, lead=0.0, tail=2.5)
        seen = [detector.feed(iq[a:a + 960]) for a in range(0, len(iq), 960)]
        self.assertIn("m17", seen)
        self.assertIsNone(seen[-1])


class NothingTests(unittest.TestCase):
    def test_noise(self):
        rng = np.random.default_rng(11)
        detector = dv_detect.Detector()
        for _ in range(120):  # two minutes
            noise = rng.standard_normal(RATE) + 1j * rng.standard_normal(RATE)
            for a in range(0, RATE, 4800):
                self.assertIsNone(detector.feed(noise[a:a + 4800]))
        self.assertLess(len(detector._samples[False]), RATE // 10)

    def test_analog_fm(self):
        """Speech-like tones, a steady tone, and a CTCSS tone under speech."""
        t = np.arange(20 * RATE) / RATE
        voice = (np.sin(2 * math.pi * 437 * t) * np.sin(2 * math.pi * 2.3 * t) + 0.6 * np.sin(2 * math.pi * 1210 * t
                 + 3 * np.sin(2 * math.pi * 5 * t)) + 0.3 * np.random.default_rng(2).standard_normal(len(t)))
        for name, audio, deviation in (("speech", voice, 1800), ("tone", np.sin(2 * math.pi * 1000 * t), 2500),
                                       ("CTCSS", voice + 0.5 * np.sin(2 * math.pi * 88.5 * t), 1500),
                                       ("1200 Hz squarish", np.sign(np.sin(2 * math.pi * 1200 * t)), 2400)):
            with self.subTest(name):
                iq = np.exp(2j * math.pi * np.cumsum(audio * deviation) / RATE).astype(np.complex64)
                self.assertEqual(heard(channel(iq, snr_db=25, lead=0.0))[0], set())


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class FlowgraphTests(unittest.TestCase):
    def test_pluto_cli_says_which_mode_is_on_the_channel(self):
        from pluto_advanced_rx import config as rx_config
        from pluto_cli import app
        from tests import fakes
        iq = resample(channel(transmit(dstar_codec.DstarTransmitter(my="N0CALL"), 2.5), snr_db=25, tail=1.0), 125, 6)
        t = np.arange(len(iq)) / 1_000_000
        # in FM the receiver is tuned to the frequency itself, in the digital modes below it by the LO offset
        for mode, offset in (("fm", 0.0), ("c4fm", rx_config.DMR_LO_OFFSET_HZ)):
            with self.subTest(mode):
                fakes.make_fake_rx((iq * np.exp(2j * math.pi * offset * t)).astype(np.complex64), 1_000_000)
                out = io.StringIO()
                with mock.patch.object(sys, "argv", ["pluto-cli", "rx", mode, "--json", "--device", "fake", "--freq",
                                                     "433450000", "--bandwidth", "1000000", "--duration", "5"]), \
                        contextlib.redirect_stdout(out):
                    self.assertFalse(app.main())
                events = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]
                self.assertIn("dstar", [e.get("mode") for e in events if e["event"] == "dv_detected"], out.getvalue())


if __name__ == "__main__":
    unittest.main()
