"""D-STAR: the coding (pluto_tx/dstar_codec.py) and the receiver (pluto_advanced_rx/dstar_rx.py) with synthetic
signals. The vocoder needs libplutodv.so (./install.sh digital). No radio.

Recordings of real transmissions are not part of this repository. With PLUTO_DV_TESTDATA=<folder>, files there named
dstar*.s16 or dstar*.dis (FM discriminator audio, 16 bit, mono, 48 kHz) are decoded as well.
"""
import math
import os
import pathlib
import unittest

import numpy as np

from pluto_advanced_rx.dstar_rx import DstarReceiver, position
from pluto_tx import dstar_codec as dstar
from pluto_tx import dv_bits, dv_tx, dv_voice

NOT_BUILT = "libplutodv.so not built -- ./install.sh digital"
RATE = 48_000


def speech(samples: int) -> np.ndarray:
    t = np.arange(samples) / dv_voice.AUDIO_RATE
    return (0.4 * np.sin(2 * math.pi * 200 * t) * (1 + np.sin(2 * math.pi * 3 * t)) / 2
            + 0.2 * np.sin(2 * math.pi * 700 * t)).astype(np.float32)


def transmit(tx, seconds: float) -> np.ndarray:
    tx.start()
    audio = speech(int(seconds * dv_voice.AUDIO_RATE))
    out, i = [], 0
    while not tx.done:
        piece = audio[i:i + tx.period_in]
        out.append(tx.period(np.pad(piece, (0, tx.period_in - len(piece)))))
        i += tx.period_in
        if i >= len(audio):
            tx.end()
    return np.concatenate(out)


def channel(iq: np.ndarray, snr_db=None, offset_hz=0.0, inverted=False, ppm=0.0, lead=0.3, tail=0.5) -> np.ndarray:
    """A radio path: silence before and after, mistuning, sample clock error, noise (SNR within 12.5 kHz)."""
    if ppm:
        at = np.arange(0, len(iq) - 1, 1 + ppm * 1e-6)
        iq = np.interp(at, np.arange(len(iq)), iq.real) + 1j * np.interp(at, np.arange(len(iq)), iq.imag)
    if inverted:
        iq = np.conj(iq)
    x = np.concatenate((np.zeros(int(lead * RATE)), iq, np.zeros(int(tail * RATE))))
    x = x * np.exp(2j * math.pi * offset_hz * np.arange(len(x)) / RATE)
    rng = np.random.default_rng(3)
    sigma = math.sqrt(10 ** (-(60 if snr_db is None else snr_db) / 10) * RATE / 12_500 / 2)
    x = x + sigma * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
    return x.astype(np.complex64)


def receive(rx, iq: np.ndarray, piece: int = 1200):
    """-> (speech at 48 kHz, log entries, the status entries seen while a call ran)"""
    audio, events, states = [], [], []
    for a in range(0, len(iq), piece):
        part = iq[a:a + piece]
        rx.feed(part, 433.45)
        out = np.zeros(len(part), np.float32)
        rx.read_audio(out)
        audio.append(out)
        events += rx.read_events()
        states += rx.read_status()[:1]
    return np.concatenate(audio), events, states


class CodingTests(unittest.TestCase):
    def test_header_round_trip_and_repair(self):
        header = dstar.Header(my="N0CALL", ur="CQCQCQ", rpt1="N0CALL B", rpt2="N0CALL G", suffix="ID51", flags=0x40)
        raw = header.pack()
        self.assertEqual(len(raw), 41)
        self.assertEqual(dstar.Header.unpack(raw), header)
        coded = dstar.header_encode(raw)
        self.assertEqual(len(coded), 660)
        soft = coded * 2.0 - 1.0
        soft[300:320] *= -1  # a burst of 20 wrong bits: the interleaver spreads it
        self.assertEqual(dstar.header_decode(soft), header)
        self.assertIsNone(dstar.header_decode(np.random.default_rng(2).standard_normal(660)))

    def test_crc_of_a_known_value(self):
        self.assertEqual(dv_bits.crc_x25(b"123456789"), bytes([0x6E, 0x90]))  # CRC-16/X-25: 0x906E

    def test_the_data_sync_and_filler_as_specified(self):
        self.assertEqual("".join(map(str, dstar.DATA_SYNC)), "101010101011010001101000")
        self.assertEqual("".join(map(str, dstar.FRAME_SYNC)), "111011001010000")

    def test_slow_data_blocks(self):
        header = dstar.Header(my="N0CALL").pack()
        for number, kind in ((0, 0x40), (1, 0x50)):
            pieces = dstar.superframe_slow_data(header, "Hallo", number)
            self.assertEqual(len(pieces), 20)
            plain = b"".join(dstar.scramble(p) for p in pieces)
            self.assertEqual(plain[0] & 0xF0, kind)
        self.assertEqual(b"".join(b[1:1 + (b[0] & 0x0F)] for b in dstar.header_blocks(header)), header)

    def test_bad_fields_are_refused(self):
        for call in (dict(my="N0CALLTOOLONG"), dict(my="N0CÄLL"), dict(my="N0CALL", suffix="12345"),
                     dict(my="N0CALL", text="x" * 21)):
            with self.subTest(call), self.assertRaises(ValueError):
                dstar.DstarTransmitter(**call) if dv_voice.VOICE_AVAILABLE else dstar.Header(**call).pack()

    def test_position_of_a_gps_line(self):
        lat, lon = position("N0CALL>API510,DSTAR*:!4319.00N/00641.10E>")
        self.assertAlmostEqual(lat, 43 + 19 / 60, 4)
        self.assertAlmostEqual(lon, 6 + 41.1 / 60, 4)
        self.assertIsNone(position("no position here"))


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class LoopTests(unittest.TestCase):
    """What the transmitter sends, the receiver reads."""

    @classmethod
    def setUpClass(cls):
        cls.iq = transmit(dstar.DstarTransmitter(my="N0CALL", suffix="TEST", text="Hallo D-STAR 123"), 2.0)

    def check(self, iq, offset_hz=0, sign=1, **channel_args):
        audio, events, states = receive(DstarReceiver(), iq)
        self.assertEqual([(e["info"], e["text"]) for e in events],
                         [("D-STAR N0CALL/TEST → CQCQCQ", ""), ("D-STAR N0CALL/TEST", "Hallo D-STAR 123")])
        self.assertGreater(np.count_nonzero(np.abs(audio) > 0.01) / RATE, 1.5)
        self.assertEqual(states[-1]["from"], "N0CALL/TEST")
        self.assertAlmostEqual(states[-1]["offset_hz"], offset_hz, delta=120)

    def test_clean_signal(self):
        self.check(channel(self.iq))

    def test_noise_and_mistuning(self):
        self.check(channel(self.iq, snr_db=12, offset_hz=700), offset_hz=700)

    def test_inverted_signal_and_clock_error(self):
        self.check(channel(self.iq, snr_db=20, offset_hz=-500, inverted=True, ppm=30), offset_hz=-500)

    def test_a_bit_one_is_the_higher_frequency(self):
        frequency = np.angle(self.iq[1:] * np.conj(self.iq[:-1])) * RATE / (2 * math.pi)
        # the frame sync starts with three ones, after 97 bits of bit sync; the symbol filter delays by 2 symbols
        self.assertGreater(frequency[98 * 10 + 20], 1000)

    def test_joining_late(self):
        rx = DstarReceiver()
        _, events, states = receive(rx, channel(self.iq[int(0.5 * RATE):], lead=0.0))
        self.assertEqual(states[-1]["from"], "N0CALL/TEST")  # from the header copy in the slow data
        self.assertIn("D-STAR N0CALL/TEST → CQCQCQ", [e["info"] for e in events])

    def test_one_call_after_the_other(self):
        rx = DstarReceiver()
        second = transmit(dstar.DstarTransmitter(my="N1CALL", ur="N0CALL"), 1.0)
        _, events, _ = receive(rx, np.concatenate((channel(self.iq, snr_db=20), channel(second, snr_db=20))))
        self.assertEqual([e["info"] for e in events if "→" in e["info"]],
                         ["D-STAR N0CALL/TEST → CQCQCQ", "D-STAR N1CALL → N0CALL"])
        self.assertEqual(rx.read_status(), [])

    def test_a_lost_signal_ends_the_call(self):
        rx = DstarReceiver()
        cut = channel(np.concatenate((self.iq[:RATE], np.zeros(RATE, np.complex64))), snr_db=20, tail=0.0)
        receive(rx, cut)
        self.assertEqual(rx.read_status(), [])

    def test_nothing_in_noise(self):
        rng = np.random.default_rng(5)
        noise = (rng.standard_normal(20 * RATE) + 1j * rng.standard_normal(20 * RATE)).astype(np.complex64)
        rx = DstarReceiver()
        audio, events, states = receive(rx, noise, 4800)
        self.assertEqual((events, states), ([], []))
        self.assertFalse(audio.any())
        self.assertLess(len(rx.samples), RATE)  # the buffer does not grow

    def test_any_piece_length(self):
        iq = channel(self.iq)
        for piece in (97, 4096):
            with self.subTest(piece):
                events = receive(DstarReceiver(), iq, piece)[1]
                self.assertEqual(len(events), 2)


class TransmitterTests(unittest.TestCase):
    @unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
    def test_the_carrier_is_on_only_during_a_call(self):
        tx = dstar.DstarTransmitter(my="N0CALL")
        silence = np.zeros(tx.period_in, np.float32)
        self.assertFalse(tx.period(silence).any())
        iq = transmit(tx, 0.5)
        on = np.flatnonzero(np.abs(iq) > 0.5)
        self.assertEqual(len(iq) % tx.period_out, 0)
        self.assertAlmostEqual(float(np.abs(iq[on[100:-100]]).min()), 1.0, 5)
        self.assertLess(abs(iq[on[0]]), 1.0)
        self.assertFalse(tx.period(silence).any())
        self.assertTrue(tx.done)

    @unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
    def test_without_a_callsign_no_call(self):
        tx = dstar.DstarTransmitter()
        self.assertFalse(tx.ready)
        with self.assertRaises(ValueError):
            tx.start()
        self.assertTrue(tx.done)

    def test_the_symbol_filters_keep_the_level(self):
        for pulse in (dv_tx.gaussian_pulse(), dv_tx.rrc_pulse()):
            self.assertAlmostEqual(float(pulse.sum()), 10.0)


@unittest.skipUnless(os.environ.get("PLUTO_DV_TESTDATA"), "PLUTO_DV_TESTDATA not set (recordings)")
class RecordingTests(unittest.TestCase):
    def test_every_recording_gives_a_call(self):
        folder = pathlib.Path(os.environ["PLUTO_DV_TESTDATA"])
        files = sorted(p for p in folder.glob("dstar*") if p.suffix in (".s16", ".dis"))
        if not files:
            self.skipTest("no dstar*.s16 or dstar*.dis there")
        for path in files:
            with self.subTest(path.name):
                x = np.fromfile(path, "<i2").astype(float)
                x *= 1200 / np.percentile(np.abs(x - x.mean()), 70)  # back to frequency in Hz, then to FM
                iq = np.exp(2j * math.pi * np.cumsum(x) / RATE).astype(np.complex64)
                _, events, _ = receive(DstarReceiver(), iq)
                self.assertTrue([e for e in events if "→" in e["info"]])


if __name__ == "__main__":
    unittest.main()
