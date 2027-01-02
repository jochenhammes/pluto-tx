"""C4FM (System Fusion, digital narrow): the coding (pluto_tx/ysf_codec.py), the receiver (pluto_advanced_rx/ysf_rx.py)
and their way through the flowgraphs and pluto-cli, with synthetic signals. The vocoder needs libplutodv.so
(./install.sh digital). No radio.

Recordings of real transmissions are not part of this repository. With PLUTO_DV_TESTDATA=<folder>, files there named
ysf*.s16 or ysf*.dis (FM discriminator audio, 16 bit, mono, 48 kHz) are decoded as well.
"""
import contextlib
import io
import json
import math
import os
import pathlib
import sys
import time
import unittest
from unittest import mock

import numpy as np

from pluto_advanced_rx.ysf_rx import YsfReceiver
from pluto_tx import dv_tx, dv_voice
from pluto_tx import ysf_codec as ysf
from tests.test_dstar import NOT_BUILT, RATE, channel, receive, resample, transmit


def bits(n: int, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 2, n).astype(np.uint8)


class CodingTests(unittest.TestCase):
    def test_fich_round_trip_and_repair(self):
        fich = ysf.Fich(fi=ysf.FI_COMMUNICATION, fn=5, dgid=42, narrow=True, cm=1, mr=2)
        coded = ysf.fich_encode(fich)
        self.assertEqual(len(coded), 200)
        soft = coded * 2.0 - 1.0
        soft[5::20] *= -1  # 10 of the 200 bits wrong
        self.assertEqual(ysf.fich_decode(soft), fich)
        self.assertIsNone(ysf.fich_decode(np.random.default_rng(3).standard_normal(200)))

    def test_header_round_trip(self):
        first, second = ysf.field("ALL") + ysf.field("N0CALL"), ysf.field("N0CALL-RP") * 2
        payload = ysf.header_payload(first, second)
        self.assertEqual(len(payload), ysf.PAYLOAD_BITS)
        soft = payload * 2.0 - 1.0
        soft[100:116] *= -1
        self.assertEqual(ysf.header_data(soft), [first, second])

    def test_voice_and_data_of_a_communication_frame(self):
        voices = [bits(49, n) for n in range(5)]
        payload = ysf.vd2_payload(ysf.field("N0CALL"), voices)
        self.assertEqual(len(payload), ysf.PAYLOAD_BITS)
        self.assertEqual(ysf.vd2_data(payload * 2.0 - 1.0), ysf.field("N0CALL"))
        for sent, (heard, errors) in zip(voices, ysf.vd2_voice(payload)):
            np.testing.assert_array_equal(heard, sent)
            self.assertEqual(errors, 0)
        broken = ysf.voice_encode(voices[0])
        broken[[10, 11, 12, 13]] ^= 1  # neighbours on the air are four different bits of the frame
        heard, errors = ysf.voice_decode(broken)
        np.testing.assert_array_equal(heard, voices[0])
        self.assertEqual(errors, 4)

    def test_symbols(self):
        np.testing.assert_array_equal(ysf.to_symbols(np.array([0, 1, 0, 0, 1, 0, 1, 1])), [3, 1, -1, -3])
        sent = bits(100)
        np.testing.assert_array_equal(ysf.soft_bits(ysf.to_symbols(sent.astype(float))) > 0, sent)

    def test_bad_fields_are_refused(self):
        for value in ("N0CALLTOOLONG", "N0CÄLL"):
            with self.subTest(value), self.assertRaises(ValueError):
                ysf.field(value)


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class LoopTests(unittest.TestCase):
    """What the transmitter sends, the receiver reads."""

    @classmethod
    def setUpClass(cls):
        cls.iq = transmit(ysf.YsfTransmitter(my="n0call"), 2.0)

    def check(self, iq, offset_hz=0, info="C4FM N0CALL → ALL"):
        audio, events, states = receive(YsfReceiver(), iq)
        self.assertEqual([(e["info"], e["text"]) for e in events], [(info, "")])
        self.assertGreater(np.count_nonzero(np.abs(audio) > 0.01) / RATE, 1.5)
        self.assertEqual((states[-1]["from"], states[-1]["kind"]), ("N0CALL", "DN"))
        self.assertAlmostEqual(states[-1]["offset_hz"], offset_hz, delta=100)

    def test_clean_signal(self):
        self.check(channel(self.iq))

    def test_noise_and_mistuning(self):
        self.check(channel(self.iq, snr_db=10, offset_hz=700), offset_hz=700)

    def test_inverted_signal_and_clock_error(self):
        self.check(channel(self.iq, snr_db=20, offset_hz=-600, inverted=True, ppm=20), offset_hz=-600)

    def test_narrow_deviation_repeater_and_group(self):
        tx = ysf.YsfTransmitter(my="N0CALL", downlink="N0CALL-RP", uplink="N0CALL-RP", dgid=7, narrow=True)
        iq = transmit(tx, 2.0)
        def peak(signal):  # Hz; the symbol filter swings beyond the 1350 or 2700 of the outer symbols
            return np.percentile(np.abs(np.angle(signal[1:] * np.conj(signal[:-1]))), 99) * RATE / (2 * math.pi)
        wide = transmit(ysf.YsfTransmitter(my="N0CALL"), 2.0)
        self.assertAlmostEqual(float(peak(iq) / peak(wide)), 0.5, delta=0.03)
        self.check(channel(iq, snr_db=20), info="C4FM N0CALL → ALL via N0CALL-RP (DG-ID 7)")

    def test_joining_late(self):
        _, events, states = receive(YsfReceiver(), channel(self.iq[int(0.45 * RATE):], lead=0.0))
        self.assertEqual(states[-1]["from"], "N0CALL")  # from frame number 1
        self.assertEqual([e["info"] for e in events], ["C4FM N0CALL → ALL"])

    def test_one_call_after_the_other(self):
        rx = YsfReceiver()
        second = transmit(ysf.YsfTransmitter(my="N1CALL"), 0.5)
        _, events, _ = receive(rx, np.concatenate((channel(self.iq, snr_db=20), channel(second, snr_db=20))))
        self.assertEqual([e["info"] for e in events], ["C4FM N0CALL → ALL", "C4FM N1CALL → ALL"])
        self.assertEqual(rx.read_status(), [])  # the terminator ends the call

    def test_a_lost_signal_ends_the_call(self):
        rx = YsfReceiver()
        receive(rx, channel(np.concatenate((self.iq[:RATE], np.zeros(RATE, np.complex64))), snr_db=20, tail=0.0))
        self.assertEqual(rx.read_status(), [])

    def test_lost_samples(self):
        """A receiver's buffer overrun takes a piece out of the signal: the call goes on, once."""
        iq = transmit(ysf.YsfTransmitter(my="N0CALL"), 4.0)
        whole = np.count_nonzero(np.abs(receive(YsfReceiver(), channel(iq, snr_db=20))[0]) > 0.01) / RATE
        for gap in (0.01, 0.033, 0.26):
            with self.subTest(gap=gap):
                cut = np.concatenate((iq[:int(1.5 * RATE)], iq[int((1.5 + gap) * RATE):]))
                audio, events, _ = receive(YsfReceiver(), channel(cut, snr_db=20))
                self.assertEqual([e["info"] for e in events], ["C4FM N0CALL → ALL"])
                self.assertLess(whole - gap - np.count_nonzero(np.abs(audio) > 0.01) / RATE, 0.4)

    def test_voice_wide_is_named_and_not_played(self):
        modulator = dv_tx.Modulator(dv_tx.rrc_pulse(), ysf.UNIT_HZ)
        frames = [ysf.frame(ysf.Fich(dt=ysf.DT_VOICE_FR, fn=n), bits(720, n)) for n in range(6)]
        iq = modulator.modulate(ysf.to_symbols(np.concatenate(frames).astype(float)))
        audio, events, states = receive(YsfReceiver(), channel(iq, snr_db=20))
        self.assertEqual([(e["info"], e["text"]) for e in events], [("C4FM ?", "VW: speech not decoded")])
        self.assertEqual(states[-1]["kind"], "VW")
        self.assertFalse(audio.any())

    def test_nothing_in_noise(self):
        rng = np.random.default_rng(5)
        noise = (rng.standard_normal(20 * RATE) + 1j * rng.standard_normal(20 * RATE)).astype(np.complex64)
        rx = YsfReceiver()
        audio, events, states = receive(rx, noise, 4800)
        self.assertEqual((events, states), ([], []))
        self.assertFalse(audio.any())
        self.assertLess(len(rx.samples), RATE)

    def test_the_other_mode_is_not_heard(self):
        from pluto_advanced_rx.dstar_rx import DstarReceiver
        from pluto_tx import dstar_codec
        self.assertEqual(receive(DstarReceiver(), channel(self.iq, snr_db=20))[1], [])
        dstar = transmit(dstar_codec.DstarTransmitter(my="N0CALL"), 1.0)
        self.assertEqual(receive(YsfReceiver(), channel(dstar, snr_db=20))[1], [])

    def test_any_piece_length(self):
        iq = channel(self.iq)
        for piece in (97, 4096):
            with self.subTest(piece):
                self.assertEqual(len(receive(YsfReceiver(), iq, piece)[1]), 1)


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class TransmitterTests(unittest.TestCase):
    def test_whole_frames_and_no_carrier_outside_a_call(self):
        tx = ysf.YsfTransmitter(my="N0CALL")
        silence = np.zeros(tx.period_in, np.float32)
        self.assertFalse(tx.period(silence).any())
        iq = transmit(tx, 0.5)
        on = np.flatnonzero(np.abs(iq) > 0.5)
        # header, 5 frames of speech and one for what was on its way, terminator, and the filter running out
        self.assertAlmostEqual((on[-1] - on[0]) / RATE, 0.8, delta=0.02)
        self.assertFalse(tx.period(silence).any())
        self.assertTrue(tx.done)

    def test_without_a_callsign_no_call(self):
        tx = ysf.YsfTransmitter()
        with self.assertRaises(ValueError):
            tx.start()
        with self.assertRaises(ValueError):
            tx.set_call("N0CALL", dgid=100)


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class FlowgraphTests(unittest.TestCase):
    """Through the GNU Radio flowgraphs, with devices that only collect or replay samples."""

    FREQUENCY = 433_450_000.0

    def test_ptt_sends_a_transmission_and_ends_it_cleanly(self):
        from pluto_tx import config
        from pluto_tx.flowgraph import PlutoTxFlowgraph as FG
        from tests import fakes
        fakes.register_tx()
        tb = FG(device_type="fake", connection="x", frequency=self.FREQUENCY, mode=FG.MODE_C4FM, source=FG.SRC_FILE,
                c4fm_callsign="N0CALL", c4fm_dgid=3)
        self.addCleanup(tb.shutdown_safe)
        self.assertEqual(tb.mode, FG.MODE_C4FM)
        tb.start()
        time.sleep(0.5)
        tb.key_ptt()
        time.sleep(1.5)
        tb.unkey_ptt()
        self.assertTrue(tb.dv_ending and tb.keyed)
        deadline = time.monotonic() + config.DV_TAIL_TIMEOUT_S
        while not tb.dv_done and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(tb.dv_done)
        time.sleep(config.DV_DRAIN_S)
        tb.finish_unkey_dv()
        self.assertFalse(tb.dv_ending or tb.keyed)
        tb.stop()
        tb.wait()
        iq = np.array(tb.device.sink.data(), np.complex64)
        on = np.flatnonzero(np.abs(iq) > 0.5)
        iq = resample(iq[max(on[0] - 25_000, 0):on[-1] + 25_000], 12, 625)  # 2.5 MS/s of the fake device to 48 kS/s
        rx = YsfReceiver()
        _, events, _ = receive(rx, channel(iq, lead=0.0))
        self.assertEqual([e["info"] for e in events], ["C4FM N0CALL → ALL (DG-ID 3)"])
        self.assertEqual(rx.read_status(), [])  # the terminator was on the air

    def device_signal(self):
        """A transmission as a receiving device delivers it at 1 MS/s: above zero by the LO offset."""
        from pluto_advanced_rx import config as rx_config
        iq = channel(transmit(ysf.YsfTransmitter(my="N0CALL"), 2.0), snr_db=25, offset_hz=400, tail=1.0)
        iq = resample(iq, 125, 6)
        t = np.arange(len(iq)) / 1_000_000
        return (iq * np.exp(2j * math.pi * rx_config.DMR_LO_OFFSET_HZ * t)).astype(np.complex64)

    def test_the_command_line_sends_and_receives(self):
        from pluto_cli import app
        from tests import fakes
        fakes.register_tx()

        def run(*args):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["pluto-cli", *args]), contextlib.redirect_stdout(out):
                try:
                    return app.main() or 0, out.getvalue()
                except SystemExit as e:
                    return e.code, out.getvalue()

        tx = ("tx", "c4fm", "--device", "fake", "--freq", "433450000")
        self.assertEqual(run(*tx)[0], 2)  # no callsign
        self.assertNotEqual(run(*tx, "--callsign", "N0CALL", "--dgid", "100")[0], 0)
        code, out = run(*tx, "--callsign", "N0CALL", "--yes", "--duration", "0.5", "--source", "file", "--json")
        self.assertEqual(code, 0, out)
        fakes.make_fake_rx(self.device_signal(), 1_000_000)
        code, out = run("rx", "c4fm", "--json", "--device", "fake", "--freq", "433450000", "--bandwidth", "1000000",
                        "--duration", "5")
        events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        self.assertIn("C4FM N0CALL → ALL", [e.get("info") for e in events if e["event"] == "c4fm_message"], out)


@unittest.skipUnless(os.environ.get("PLUTO_DV_TESTDATA"), "PLUTO_DV_TESTDATA not set (recordings)")
class RecordingTests(unittest.TestCase):
    def test_every_recording_gives_a_call(self):
        folder = pathlib.Path(os.environ["PLUTO_DV_TESTDATA"])
        files = sorted(p for p in folder.glob("ysf*") if p.suffix in (".s16", ".dis"))
        if not files:
            self.skipTest("no ysf*.s16 or ysf*.dis there")
        for path in files:
            with self.subTest(path.name):
                x = np.fromfile(path, "<i2").astype(float)
                x *= 2000 / np.percentile(np.abs(x - x.mean()), 70)  # back to frequency in Hz, then to FM
                iq = np.exp(2j * math.pi * np.cumsum(x) / RATE).astype(np.complex64)
                _, events, _ = receive(YsfReceiver(), iq)
                self.assertTrue([e for e in events if "source" in e])


if __name__ == "__main__":
    unittest.main()
