"""DMR transmit in direct mode: the link control, the signal, a loop through our own receiver, and the ways to key it.
No radio: a fake device collects what would have been sent. The library comes from ./install.sh digital."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

from gnuradio import blocks, filter, gr

from pluto_advanced_rx import dmr_ctypes
from pluto_tx import config, dmr_codec
from pluto_tx import flowgraph as txf
from tests import fakes

FG = txf.PlutoTxFlowgraph
SOURCE, CALLSIGN = 1234567, "N0CALL Test"
built = dmr_codec.DMR_TX_AVAILABLE and dmr_ctypes.DMR_AVAILABLE
NOT_BUILT = "libplutodv.so not built -- ./install.sh digital"


class LinkControlTests(unittest.TestCase):
    def test_group_and_private_call(self):
        self.assertEqual(dmr_codec.call_lc(0x010203, 9), bytes([0, 0, 0, 0, 0, 9, 1, 2, 3]))
        self.assertEqual(dmr_codec.call_lc(0x010203, 0x040506, group=False), bytes([3, 0, 0, 4, 5, 6, 1, 2, 3]))
        for source, destination in ((0, 9), (1 << 24, 9), (1, 0), (1, 1 << 24)):
            with self.assertRaises(ValueError):
                dmr_codec.call_lc(source, destination)

    def test_talker_alias_is_split_into_header_and_blocks(self):
        self.assertEqual(dmr_codec.alias_lcs(""), [])
        self.assertEqual(dmr_codec.alias_lcs("N0CALL"), [bytes([4, 0, 0x4c]) + b"N0CALL"])
        lcs = dmr_codec.alias_lcs("N0CALL Testoperator")
        self.assertEqual([lc[0] for lc in lcs], [4, 5, 6])
        self.assertEqual(lcs[0][3:] + lcs[1][2:] + lcs[2][2:], b"N0CALL Testoperator\0")
        self.assertEqual(len(dmr_codec.alias_lcs("x" * 27)), 4)
        for text in ("x" * 28, "Jörg", "a\nb"):
            with self.assertRaises(ValueError):
                dmr_codec.alias_lcs(text)


def speech(seconds):
    """Something a vocoder has work with: a pulsed buzz with a moving pitch, at 8 kHz."""
    t = np.arange(int(seconds * dmr_codec.AUDIO_RATE)) / dmr_codec.AUDIO_RATE
    phase = 2 * np.pi * np.cumsum(130 + 20 * np.sin(2 * np.pi * 0.7 * t)) / dmr_codec.AUDIO_RATE
    buzz = sum(np.sin(k * phase) / k for k in range(1, 12))
    return (0.25 * buzz * (np.sin(2 * np.pi * 1.3 * t) > -0.2)).astype(np.float32)


def send(transmitter, audio):
    """One call with the key held for the length of `audio`."""
    out, at = [], 0
    transmitter.start()
    while not transmitter.done:
        chunk = audio[at:at + dmr_codec.PERIOD_IN]
        out.append(transmitter.period(np.pad(chunk, (0, dmr_codec.PERIOD_IN - len(chunk)))))
        at += dmr_codec.PERIOD_IN
        if at >= len(audio):
            transmitter.end()
        assert at < len(audio) + 3 * dmr_codec.AUDIO_RATE, "the call does not end"
    return np.concatenate(out)


def resample(iq, interpolation, decimation):
    tb = gr.top_block()
    sink = blocks.vector_sink_c()
    tb.connect(blocks.vector_source_c(iq.tolist(), False),
               filter.rational_resampler_ccf(interpolation, decimation, [], 0.4), sink)
    tb.run()
    return np.array(sink.data(), np.complex64)


def receive(iq):
    """iq at the decoder's 100 kS/s -> (log entries, speech at 48 kHz, states seen)."""
    iq = np.concatenate((iq, np.zeros(dmr_ctypes.SAMPLE_RATE, np.complex64)))
    dmr_ctypes.reset()
    events, audio, states = [], [], []
    for at in range(0, len(iq), 2000):
        dmr_ctypes.feed(np.ascontiguousarray(iq[at:at + 2000]), 433450.0)
        events += dmr_ctypes.read_events()
        states += dmr_ctypes.read_status()
        block = np.zeros(960, np.float32)
        dmr_ctypes.read_audio(block)
        audio.append(block)
    return events, np.concatenate(audio), states


def envelope(x, rate):
    """RMS over 50 ms, at 100 values a second."""
    n = rate // 20
    return np.sqrt(np.convolve(x.astype(float) ** 2, np.ones(n) / n, "same"))[::rate // 100]


@unittest.skipUnless(built, NOT_BUILT)
class SignalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audio = speech(4.0)
        cls.iq = send(dmr_codec.DmrTransmitter(source_id=SOURCE, alias=CALLSIGN), cls.audio)

    def test_bursts_and_gaps(self):
        level = np.abs(self.iq).reshape(-1, dmr_codec.PERIOD_OUT)
        burst = level[:, 60:1380]
        np.testing.assert_allclose(burst, 1.0, atol=1e-5)  # 27.5 ms at full level
        self.assertEqual(level[:, 1440:].max(), 0.0)  # the other timeslot: no carrier
        # 2 headers, the speech in whole superframes (the headers delayed it by 120 ms), 1 terminator
        periods = len(level) - dmr_codec.HEADERS - dmr_codec.TERMINATORS
        self.assertEqual(periods % dmr_codec.BURSTS, 0)
        self.assertGreaterEqual(periods * 0.06, 4.0)
        self.assertLess(periods * 0.06, 4.0 + 0.42)

    def test_occupied_bandwidth_is_that_of_dmr(self):
        n = 4096
        power = sum(np.abs(np.fft.fftshift(np.fft.fft(self.iq[k:k + n] * np.hanning(n)))) ** 2
                    for k in range(0, len(self.iq) - n, n // 2))
        f = np.fft.fftshift(np.fft.fftfreq(n, 1 / dmr_codec.SAMPLE_RATE))
        below = np.cumsum(power) / power.sum()
        width = f[np.searchsorted(below, .995)] - f[np.searchsorted(below, .005)]
        self.assertTrue(6500 < width < 8500, width)  # 7K60
        adjacent = (np.abs(f - 12500) < 3800) | (np.abs(f + 12500) < 3800)
        self.assertLess(10 * np.log10(power[adjacent].sum() / power.sum()), -55)

    def test_our_receiver_hears_the_call(self):
        events, audio, states = receive(resample(self.iq, 25, 12))
        texts = [e["text"] for e in events]
        self.assertEqual(texts[0], "Voice call start", events)
        self.assertIn(CALLSIGN, texts)
        self.assertTrue(texts[-1].startswith("Voice call end"), events)
        for event in events:
            self.assertEqual(event["info"], f"color code 1, call {SOURCE} to group 9")
            self.assertTrue(event["crc_ok"])
        # One slot all the way: speech data looks like a repeater's sync word once, and that must not show.
        self.assertTrue(states)
        self.assertEqual({(s["slot"], s["repeater"]) for s in states}, {(0, False)})
        self.assertTrue(all(abs(s["offset_hz"]) < 50 for s in states), states[:3])
        if not dmr_ctypes.has_voice():
            return
        sent, heard = envelope(self.audio, dmr_codec.AUDIO_RATE), envelope(audio, dmr_ctypes.AUDIO_RATE)
        length = len(sent) - 20
        best = max(np.corrcoef(sent[:length], heard[lag:lag + length])[0, 1] for lag in range(0, 100))
        self.assertGreater(best, 0.85)

    def test_private_call_and_color_code(self):
        tx = dmr_codec.DmrTransmitter(source_id=SOURCE, destination_id=2345678, color_code=7, group=False)
        events, _, _ = receive(resample(send(tx, speech(1.0)), 25, 12))
        self.assertEqual(events[0]["info"], f"color code 7, call {SOURCE} to 2345678", events)

    def test_without_an_id_nothing_starts(self):
        tx = dmr_codec.DmrTransmitter()
        self.assertFalse(tx.ready)
        with self.assertRaises(ValueError):
            tx.start()
        self.assertTrue(tx.done)
        self.assertEqual(np.abs(tx.period(speech(0.06))).max(), 0.0)
        with self.assertRaises(ValueError):
            tx.set_call(SOURCE, 9, color_code=16)


class DacSink(gr.sync_block):
    """Takes samples in real time like the Pluto: blocks of 32768 with some 50 ms queued, and when it runs dry the
    time passes all the same. `bursts` gives the times on the air."""

    def __init__(self, rate=2_500_000, queue_s=0.052):
        gr.sync_block.__init__(self, "dac", [np.complex64], None)
        self.set_output_multiple(0x8000)
        self.rate, self.queue_s = rate, queue_s
        self.end, self.count, self.gaps, self.level = None, 0, [], []

    def work(self, input_items, output_items):
        x, now = input_items[0], time.monotonic()
        if self.end is None:
            self.end = now
        if now > self.end:
            self.gaps.append((self.count, now - self.end))
            self.end = now
        self.end += len(x) / self.rate
        self.level.append(np.abs(x[::256]) > 0.5)  # 256 divides the block
        self.count += len(x)
        if self.end - now > self.queue_s:
            time.sleep(self.end - now - self.queue_s)
        return len(x)

    def bursts(self):
        """Seconds of air time at which a burst begins."""
        on = np.concatenate(self.level)
        at = np.arange(len(on)) * 256 / self.rate
        for count, gap in self.gaps:
            at[count // 256:] += gap
        return at[1:][on[1:] & ~on[:-1]]


class Hiccup(gr.sync_block):
    """Passes the audio on, and once stands still for `stall` seconds when told to: a busy computer."""

    def __init__(self):
        gr.sync_block.__init__(self, "hiccup", [np.float32], [np.float32])
        self.stall = 0.0

    def work(self, input_items, output_items):
        stall, self.stall = self.stall, 0.0
        time.sleep(stall)
        output_items[0][:] = input_items[0]
        return len(output_items[0])


class DacDevice(fakes.FakeTxDevice):
    def build_sink(self):
        self.sink = DacSink()
        return self.sink


@unittest.skipUnless(built, NOT_BUILT)
class TimingTests(unittest.TestCase):
    def test_bursts_come_every_60_ms_at_a_device_that_plays_in_real_time(self):
        from pluto_tx import devices
        devices.DEVICE_REGISTRY["dac"] = DacDevice
        self.addCleanup(devices.DEVICE_REGISTRY.pop, "dac")
        tb = FG(device_type="dac", connection="x", frequency=433_450_000.0, mode=FG.MODE_DMR, source=FG.SRC_FILE,
                dmr_source_id=SOURCE)
        hiccup = tb.hiccup = Hiccup()  # kept with the graph: it must not be collected while that runs
        tb.disconnect(tb.dmr_audio_resampler, tb.dmr_encoder)
        tb.connect(tb.dmr_audio_resampler, hiccup, tb.dmr_encoder)
        self.addCleanup(tb.shutdown_safe)
        tb.start()
        time.sleep(1.0)
        for _call in range(2):
            sent = len(tb.device.sink.bursts())
            tb.key_ptt()
            time.sleep(1.5)
            hiccup.stall = 0.12
            time.sleep(1.5)
            tb.unkey_ptt()
            while not tb.dmr_done:
                time.sleep(0.02)
            time.sleep(config.DMR_DRAIN_S)
            tb.finish_unkey_dmr()
            time.sleep(0.5)
            apart = np.diff(tb.device.sink.bursts()[sent:]) * 1000
            self.assertGreater(len(apart), 40)
            np.testing.assert_allclose(apart, 60.0, atol=1.0)
            self.assertEqual(tb.dmr_encoder._reserve, 0, "the reserve of a call is given back")


@unittest.skipUnless(built, NOT_BUILT)
class FlowgraphTests(unittest.TestCase):
    def setUp(self):
        fakes.register_tx()

    def build(self, **kwargs):
        tb = FG(device_type="fake", connection="x", frequency=433_450_000.0, mode=FG.MODE_DMR, source=FG.SRC_FILE,
                **kwargs)
        self.addCleanup(tb.shutdown_safe)
        return tb

    def sent(self, tb):
        return np.array(tb.device.sink.data(), np.complex64)

    def test_ptt_sends_a_call_and_ends_it_cleanly(self):
        tb = self.build(dmr_source_id=SOURCE, dmr_callsign=CALLSIGN)
        tb.start()
        time.sleep(0.5)
        tb.key_ptt()
        time.sleep(1.5)
        tb.unkey_ptt()
        self.assertTrue(tb.dmr_ending and tb.keyed)
        deadline = time.monotonic() + config.DMR_TAIL_TIMEOUT_S
        while not tb.dmr_done and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(tb.dmr_done)
        time.sleep(config.DMR_DRAIN_S)
        tb.finish_unkey_dmr()
        self.assertFalse(tb.dmr_ending or tb.keyed)
        tb.stop()
        tb.wait()
        iq = self.sent(tb)
        on = np.flatnonzero(np.abs(iq) > 0.5)
        iq = iq[on[0] - 25_000:on[-1] + 25_000]
        events, _, _ = receive(resample(iq, 1, 25))  # 2.5 MS/s of the fake device to 100 kS/s
        self.assertEqual(events[0]["text"], "Voice call start", events)
        self.assertTrue(events[-1]["text"].startswith("Voice call end"), events)
        self.assertIn(f"call {SOURCE} to group 9", events[-1]["info"])
        self.assertIn(CALLSIGN, [e["text"] for e in events])

    def test_the_audio_gain_reaches_dmr(self):
        tb = self.build(dmr_source_id=SOURCE)
        tb.set_nf_gain(2.5)
        self.assertEqual(tb.dmr_gain.k(), 2.5)

    def test_without_ptt_no_signal(self):
        tb = self.build(dmr_source_id=SOURCE)
        tb.start()
        time.sleep(1.0)
        tb.stop()
        tb.wait()
        self.assertEqual(np.abs(self.sent(tb)).max(initial=0.0), 0.0)

    def test_without_an_id_ptt_is_refused(self):
        tb = self.build()
        tb.start()
        with self.assertRaises(ValueError):
            tb.key_ptt()
        self.assertFalse(tb.keyed)

    def test_emergency_stop_and_mode_change_end_the_tail(self):
        tb = self.build(dmr_source_id=SOURCE)
        tb.start()
        tb.key_ptt()
        time.sleep(0.3)
        tb.unkey_ptt()
        tb.set_mode(FG.MODE_FM)
        self.assertFalse(tb.dmr_ending or tb.keyed)
        tb.set_mode(FG.MODE_DMR)
        tb.key_ptt()
        time.sleep(0.3)
        tb.emergency_stop()
        self.assertFalse(tb.dmr_ending or tb.keyed)
        self.assertTrue(tb.dmr_done)


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        from pluto_cli import app
        with mock.patch.object(sys, "argv", ["pluto-cli", "tx", "dmr", *args]):
            try:
                return app.main() or 0
            except SystemExit as e:
                return e.code

    def test_the_id_is_required_and_checked_before_a_device_is_opened(self):
        with mock.patch("pluto_cli.tx._run") as run:
            self.assertEqual(self.run_cli(), 2)
            self.assertNotEqual(self.run_cli("--src-id", "0"), 0)
            self.assertNotEqual(self.run_cli("--src-id", "1234567", "--color-code", "16"), 0)
            run.assert_not_called()

    @unittest.skipUnless(built, NOT_BUILT)
    def test_a_keyed_run(self):
        fakes.register_tx()
        self.assertEqual(self.run_cli("--device", "fake", "--src-id", str(SOURCE), "--freq", "433450000", "--yes",
                                      "--duration", "0.5", "--source", "file", "--json"), 0)


@unittest.skipUnless(built, NOT_BUILT)
class GuiTests(unittest.TestCase):
    def test_dmr_needs_the_id_and_shows_its_row(self):
        from PyQt5 import QtCore, QtWidgets
        from pluto_tx import gui
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        fakes.register_tx()
        with tempfile.TemporaryDirectory() as home:
            QtCore.QSettings.setPath(QtCore.QSettings.NativeFormat, QtCore.QSettings.UserScope, home)
            window = gui.MainWindow("x")
            self.assertFalse(window.dmr_row_widget.isVisibleTo(window))
            window.mode_combo.setCurrentIndex(window.mode_combo.findData(FG.MODE_DMR))
            self.assertTrue(window.dmr_row_widget.isVisibleTo(window))
            self.assertFalse(window._dmr_ptt_allowed())
            window.dmr_id_edit.setText(str(SOURCE))
            self.assertTrue(window._dmr_ptt_allowed())
            self.assertEqual(window._dmr_call(), (SOURCE, 9, 1, True, ""))
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
