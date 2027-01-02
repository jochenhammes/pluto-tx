"""D-STAR: the coding (pluto_tx/dstar_codec.py) and the receiver (pluto_advanced_rx/dstar_rx.py) with synthetic
signals. The vocoder needs libplutodv.so (./install.sh digital). No radio.

Recordings of real transmissions are not part of this repository. With PLUTO_DV_TESTDATA=<folder>, files there named
dstar*.s16 or dstar*.dis (FM discriminator audio, 16 bit, mono, 48 kHz) are decoded as well.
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

    def test_a_text_part_has_to_come_twice(self):
        rx = DstarReceiver()
        rx._begin(0, 1200.0, 0.0)

        def blocks(text):
            for number, block in enumerate(dstar.text_blocks(text)):
                rx._slow_data(2 * number + 1, block[:3])
                rx._slow_data(2 * number + 2, block[3:])

        blocks("Pest 3".ljust(20))  # one bit wrong, as heard over the air right after the start
        self.assertEqual(rx.status[-1]["text"], "")
        blocks("Test 3".ljust(20))
        self.assertEqual(rx.status[-1]["text"], "")
        blocks("Test 3".ljust(20))
        self.assertEqual(rx.status[-1]["text"], "Test 3")

    def test_a_short_call_still_shows_its_text(self):
        _, events, _ = receive(DstarReceiver(), channel(transmit(dstar.DstarTransmitter(my="N0CALL", text="Kurz"), 0.6)))
        self.assertIn("Kurz", [e["text"] for e in events])

    def test_lost_samples(self):
        """A receiver's buffer overrun takes a piece out of the signal: the call goes on, once."""
        iq = transmit(dstar.DstarTransmitter(my="N0CALL"), 4.0)
        whole = np.count_nonzero(np.abs(receive(DstarReceiver(), channel(iq, snr_db=20))[0]) > 0.01) / RATE
        for gap in (0.01, 0.033, 0.26):
            with self.subTest(gap=gap):
                cut = np.concatenate((iq[:int(1.5 * RATE)], iq[int((1.5 + gap) * RATE):]))
                audio, events, _ = receive(DstarReceiver(), channel(cut, snr_db=20))
                self.assertEqual([e["info"] for e in events], ["D-STAR N0CALL → CQCQCQ"])
                self.assertLess(whole - gap - np.count_nonzero(np.abs(audio) > 0.01) / RATE, 0.4)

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


def resample(iq, interpolation, decimation):
    from gnuradio import blocks, filter, gr
    tb = gr.top_block()
    sink = blocks.vector_sink_c()
    tb.connect(blocks.vector_source_c(np.asarray(iq).tolist(), False),
               filter.rational_resampler_ccf(interpolation, decimation, [], 0.4), sink)
    tb.run()
    return np.array(sink.data(), np.complex64)


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class FlowgraphTests(unittest.TestCase):
    """Through the GNU Radio flowgraphs, with devices that only collect or replay samples."""

    FREQUENCY = 433_450_000.0

    def test_ptt_sends_a_transmission_and_ends_it_cleanly(self):
        from pluto_tx import config
        from pluto_tx.flowgraph import PlutoTxFlowgraph as FG
        from tests import fakes
        fakes.register_tx()
        tb = FG(device_type="fake", connection="x", frequency=self.FREQUENCY, mode=FG.MODE_DSTAR, source=FG.SRC_FILE,
                dstar_callsign="N0CALL", dstar_text="Flowgraph")
        self.addCleanup(tb.shutdown_safe)
        self.assertEqual(tb.mode, FG.MODE_DSTAR)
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
        end = int(np.flatnonzero(np.abs(iq) > 0.5)[-1])
        tail = np.angle(iq[end - 460:end - 60] * np.conj(iq[end - 461:end - 61])) * RATE / (2 * math.pi)
        self.assertGreater(np.abs(tail).max(), 600)  # the end pattern was still on the air
        _, events, states = receive(DstarReceiver(), channel(iq, lead=0.0))
        self.assertEqual([(e["info"], e["text"]) for e in events],
                         [("D-STAR N0CALL → CQCQCQ", ""), ("D-STAR N0CALL", "Flowgraph")])
        self.assertEqual(states[-1]["to"], "CQCQCQ")

    def test_without_a_callsign_ptt_is_refused(self):
        from pluto_tx.flowgraph import PlutoTxFlowgraph as FG
        from tests import fakes
        fakes.register_tx()
        tb = FG(device_type="fake", connection="x", frequency=self.FREQUENCY, mode=FG.MODE_DSTAR, source=FG.SRC_FILE)
        self.addCleanup(tb.shutdown_safe)
        tb.start()
        with self.assertRaises(ValueError):
            tb.key_ptt()
        self.assertFalse(tb.keyed)

    def device_signal(self, rate, lo_offset=None):
        """A transmission as a receiving device delivers it: above zero by the LO offset of the digital voice modes
        (lo_offset=0: as the plain FM mode tunes)."""
        from pluto_advanced_rx import config as rx_config
        iq = channel(transmit(dstar.DstarTransmitter(my="N0CALL", text="Empfang"), 2.0), snr_db=25, offset_hz=400,
                     tail=1.0)
        iq = resample(iq, 125, 6)  # 48 kS/s to 1 MS/s
        t = np.arange(len(iq)) / rate
        lo_offset = rx_config.DMR_LO_OFFSET_HZ if lo_offset is None else lo_offset
        return (iq * np.exp(2j * math.pi * lo_offset * t)).astype(np.complex64)

    def test_the_receive_flowgraph_reads_the_call(self):
        from gnuradio import blocks
        from pluto_advanced_rx import flowgraph as rxf
        from tests import fakes
        fakes.make_fake_rx(self.device_signal(1_000_000), 1_000_000)
        events = []
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=self.FREQUENCY, sample_rate=1_000_000, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_DSTAR, on_dstar_event=events.append)
        audio = blocks.vector_sink_f()
        rx.connect(rx.dstar_decoder, audio)
        rx.start()
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and len(events) < 2:
                time.sleep(0.01)
            time.sleep(0.5)
        finally:
            rx.stop()
            rx.wait()
        self.assertEqual([e["text"] for e in events], ["", "Empfang"])
        self.assertAlmostEqual(events[0]["khz"], 433_450.0, delta=0.1)
        self.assertGreater(np.count_nonzero(np.abs(np.array(audio.data())) > 0.01), 48_000)

    def test_only_the_selected_branch_gets_the_signal(self):
        """An unused Python block still costs processor time for whatever arrives at it, so nothing does."""
        from pluto_advanced_rx import flowgraph as rxf
        from tests import fakes
        FG = rxf.AdvancedRxFlowgraph
        fakes.make_fake_rx(self.device_signal(1_000_000, lo_offset=0), 1_000_000)
        events, detected = [], []
        rx = FG(uri="x", frequency=self.FREQUENCY, sample_rate=1_000_000, device_type="fake", demod_mode=FG.MODE_FM,
                on_dstar_event=events.append, on_dv_detected=detected.append)
        rx.start()
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not detected:
                time.sleep(0.01)
            self.assertEqual(detected[:1], ["dstar"])
            self.assertEqual([d.nitems_read(0) for d in rx.dv_decoders.values()], [0, 0, 0][:len(rx.dv_decoders)])
        finally:
            rx.stop()
            rx.wait()
        fakes.make_fake_rx(np.concatenate([self.device_signal(1_000_000)] * 3), 1_000_000)
        rx = FG(uri="x", frequency=self.FREQUENCY, sample_rate=1_000_000, device_type="fake", demod_mode=FG.MODE_FM,
                on_dstar_event=events.append)
        rx.start()
        try:
            rx.set_demod_mode(FG.MODE_DSTAR)  # switched while it runs
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not events:
                time.sleep(0.01)
        finally:
            rx.stop()
            rx.wait()
        self.assertTrue(events)
        self.assertEqual(events[0]["info"], "D-STAR N0CALL → CQCQCQ")

    def test_dragging_the_waterfall_aside_keeps_receiving(self):
        """The device is then tuned elsewhere (here 100 kHz above the channel), and the difference is mixed back."""
        from pluto_advanced_rx import flowgraph as rxf
        from tests import fakes
        FG = rxf.AdvancedRxFlowgraph
        fakes.make_fake_rx(np.concatenate([self.device_signal(1_000_000, lo_offset=-100e3)] * 3), 1_000_000)
        events = []
        rx = FG(uri="x", frequency=self.FREQUENCY, sample_rate=1_000_000, device_type="fake", demod_mode=FG.MODE_DSTAR,
                on_dstar_event=events.append)
        rx.start()
        try:
            rx.set_view_center(self.FREQUENCY + 100e3)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not events:
                time.sleep(0.01)
        finally:
            rx.stop()
            rx.wait()
        self.assertTrue(events)
        self.assertEqual(events[0]["info"], "D-STAR N0CALL → CQCQCQ")

    def test_the_command_line(self):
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

        self.assertEqual(run("tx", "dstar", "--device", "fake", "--freq", "433450000")[0], 2)  # no callsign
        self.assertNotEqual(run("tx", "dstar", "--device", "fake", "--freq", "433450000", "--callsign", "TOOLONGCALL")[0], 0)
        code, out = run("tx", "dstar", "--device", "fake", "--freq", "433450000", "--callsign", "N0CALL", "--yes",
                        "--duration", "0.5", "--source", "file", "--json")
        self.assertEqual(code, 0, out)
        fakes.make_fake_rx(self.device_signal(1_000_000), 1_000_000)
        code, out = run("rx", "dstar", "--json", "--device", "fake", "--freq", "433450000", "--bandwidth", "1000000",
                        "--duration", "5")
        events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        self.assertIn("Empfang", [e.get("text") for e in events if e["event"] == "dstar_message"], out)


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
