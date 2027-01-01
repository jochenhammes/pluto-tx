"""DMR receive: the decoder library (./install.sh digital) and its branch of the RX flowgraph, with synthetic signals."""
import contextlib
import io
import json
import locale
import subprocess
import sys
import time
import unittest
from pathlib import Path

import numpy as np

from gnuradio import blocks, filter, gr

from pluto_advanced_rx import dmr_ctypes

ROOT = Path(__file__).resolve().parents[1]
RATE = 1_000_000  # sample rate of the fake device, one the CLI offers for a Pluto
LO_OFFSET_HZ = 250_000.0  # config.DMR_LO_OFFSET_HZ: how far below the channel the device is tuned


def upsample(iq, factor):
    tb = gr.top_block()
    sink = blocks.vector_sink_c()
    tb.connect(blocks.vector_source_c(iq.tolist(), False), filter.rational_resampler_ccf(factor, 1, [], 0.4), sink)
    tb.run()
    return np.array(sink.data(), dtype=np.complex64)


def received(repeater, offset_hz=0.0, noise=0.0):
    """The test signal as a device tuned for DMR would deliver it at RATE (LO_OFFSET_HZ + offset_hz above zero), with a
    second of carrier-less noise after it."""
    iq = upsample(dmr_ctypes.testsignal(repeater), RATE // dmr_ctypes.SAMPLE_RATE)
    iq = np.concatenate([iq, np.zeros(RATE, dtype=np.complex64)])
    t = np.arange(len(iq)) / RATE
    rng = np.random.default_rng(1)
    hiss = noise * (rng.standard_normal(len(iq)) + 1j * rng.standard_normal(len(iq)))
    return (iq * np.exp(2j * np.pi * (LO_OFFSET_HZ + offset_hz) * t) + hiss).astype(np.complex64)


@unittest.skipUnless(dmr_ctypes.DMR_AVAILABLE, "libplutodv.so not built -- ./install.sh digital")
class LibraryTests(unittest.TestCase):
    def test_upstream_self_test(self):
        code = "from pluto_advanced_rx import dmr_ctypes as d; raise SystemExit(d._lib.pluto_dmr_selftest())"
        run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("ok  ", run.stdout)

    def test_entries_are_read_with_a_decimal_comma_locale(self):
        # Qt sets the locale from the environment, the command line does not: only the GUI ever saw this.
        before = locale.setlocale(locale.LC_NUMERIC)
        self.addCleanup(locale.setlocale, locale.LC_NUMERIC, before)
        for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "nl_NL.UTF-8"):
            with contextlib.suppress(locale.Error):
                locale.setlocale(locale.LC_NUMERIC, name)
                break
        else:
            self.skipTest("no locale with a decimal comma installed")
        dmr_ctypes.reset()
        iq = np.ascontiguousarray(dmr_ctypes.testsignal(False), np.complex64)
        events = []
        for i in range(0, len(iq), 5000):
            dmr_ctypes.feed(np.ascontiguousarray(iq[i:i + 5000]), 438_500.0)
            events += dmr_ctypes.read_events()
        self.assertTrue(any(e["text"] == "Voice call start" for e in events), events)

    def test_voice_is_built_in(self):
        self.assertTrue(dmr_ctypes.has_voice())


@unittest.skipUnless(dmr_ctypes.DMR_AVAILABLE, "libplutodv.so not built -- ./install.sh digital")
class FlowgraphTests(unittest.TestCase):
    def run_rx(self, iq, mode=None, switch_to=None, done=None):
        from pluto_advanced_rx import flowgraph as rxf
        from tests import fakes
        fakes.make_fake_rx(iq, RATE)
        events = []
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=438_500_000.0, sample_rate=RATE, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_DMR if mode is None else mode,
                                     on_dmr_event=events.append)
        audio = blocks.vector_sink_f()
        rx.connect(rx.dmr_decoder, audio)
        if switch_to is not None:
            rx.set_demod_mode(switch_to)
        states = []
        rx.start()
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not (done or (lambda e: False))(events):
                states.extend(s for s in rx.dmr_decoder.status if "from" in s)
                time.sleep(0.002)
            time.sleep(0.5)
        finally:
            rx.stop()
            rx.wait()
        return events, states, np.array(audio.data(), dtype=np.float32)

    @staticmethod
    def call_ended(events):
        return any(e["text"].startswith("Voice call end") for e in events)

    def test_device_is_tuned_beside_the_channel_in_dmr_mode_only(self):
        from pluto_advanced_rx import flowgraph as rxf
        from tests import fakes
        tuned = []
        device = fakes.make_fake_rx(received(False), RATE)
        device.set_frequency = lambda self, hz: tuned.append(hz)
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=438_500_000.0, sample_rate=RATE, device_type="fake")
        self.assertEqual(rx.spectrum_center_hz(), 438_500_000.0)
        rx.start()  # switching back to FM needs a running graph (the selector knows its inputs only then)
        self.addCleanup(lambda: (rx.stop(), rx.wait()))
        rx.set_demod_mode(rxf.AdvancedRxFlowgraph.MODE_DMR)
        self.assertEqual((tuned[-1], rx.spectrum_center_hz()), (438_250_000.0, 438_250_000.0))
        rx.set_frequency(439_000_000.0)
        self.assertEqual(tuned[-1], 438_750_000.0)
        rx.set_demod_mode(rxf.AdvancedRxFlowgraph.MODE_FM)
        self.assertEqual((tuned[-1], rx.spectrum_center_hz()), (439_000_000.0, 439_000_000.0))

    def test_direct_mode_call(self):
        events, _states, audio = self.run_rx(received(False, offset_hz=1500, noise=0.05), done=self.call_ended)
        texts = [e["text"] for e in events]
        self.assertIn("Voice call start", texts)
        self.assertIn("Radio 1, Test", texts)
        self.assertTrue(self.call_ended(events), texts)
        start = events[texts.index("Voice call start")]
        self.assertIn("color code 5, call 1234567 to group 2407", start["info"])
        self.assertAlmostEqual(start["khz"], 438501.8, delta=0.4)  # tuned + offset (1500 Hz and the signal's 300 Hz)
        self.assertGreater(np.count_nonzero(audio), 48_000 // 2)  # the speech decoder put out audio

    def test_repeater_both_slots(self):
        def done(events):
            return self.call_ended(events) and any(e["text"] == "in the other slot" for e in events)
        events, _states, _audio = self.run_rx(received(True), done=done)
        self.assertTrue(done(events), events)
        self.assertTrue(any("slot 1, call" in e["info"] for e in events), events)
        self.assertTrue(any("slot 2, data" in e["info"] for e in events), events)

    def test_inactive_in_other_modes(self):
        from pluto_advanced_rx import flowgraph as rxf
        events, _states, audio = self.run_rx(received(False), mode=rxf.AdvancedRxFlowgraph.MODE_FM)
        self.assertEqual(events, [])
        self.assertEqual(np.count_nonzero(audio), 0)

    def test_selected_while_running_graph_exists(self):
        from pluto_advanced_rx import flowgraph as rxf
        events, _states, audio = self.run_rx(received(False), mode=rxf.AdvancedRxFlowgraph.MODE_FM,
                                             switch_to=rxf.AdvancedRxFlowgraph.MODE_DMR, done=self.call_ended)
        self.assertTrue(self.call_ended(events), events)


@unittest.skipUnless(dmr_ctypes.DMR_AVAILABLE, "libplutodv.so not built -- ./install.sh digital")
class CliTests(unittest.TestCase):
    def test_rx_dmr_prints_the_messages(self):
        from pluto_cli import app
        from tests import fakes
        fakes.make_fake_rx(received(False), RATE)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            app.main(["rx", "dmr", "--json", "--device", "fake", "--freq", "438500000", "--bandwidth", str(RATE),
                      "--duration", "6"])
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]
        texts = [e.get("text") for e in events if e["event"] == "dmr_message"]
        self.assertIn("Voice call start", texts, out.getvalue())
        self.assertIn("Radio 1, Test", texts, out.getvalue())


class LineTests(unittest.TestCase):
    def test_log_and_slot_lines(self):
        from pluto_advanced_rx import gui
        event = {"at": 0.0, "khz": 438500.0, "info": "color code 5, slot 1, call 1 to group 2", "text": "position",
                 "crc_ok": True, "lat": 59.3, "lon": 18.1}
        self.assertTrue(gui.dmr_log_line(event).endswith("call 1 to group 2: position (59.30000, 18.10000)"))
        self.assertTrue(gui.dmr_log_line(dict(event, crc_ok=False)).endswith("[unverified]"))
        slot = {"slot": 2, "color_code": 5, "offset_hz": -120, "repeater": True, "from": 1, "to": 2, "group": True,
                "encrypted": True}
        self.assertEqual(gui.dmr_slot_line(slot), "Slot 2  CC 5  1 -> TG 2  (encrypted)  offset -120 Hz")
        self.assertEqual(gui.dmr_slot_line({"slot": 0, "color_code": -1, "offset_hz": 40, "repeater": False}),
                         "Direct  offset +40 Hz")


@unittest.skipUnless(dmr_ctypes.DMR_AVAILABLE, "libplutodv.so not built -- ./install.sh digital")
class GuiTests(unittest.TestCase):
    def test_dmr_mode_shows_the_call(self):
        from PyQt5 import QtWidgets
        from pluto_advanced_rx import gui, flowgraph as rxf
        from tests import fakes
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        window = gui.MainWindow("x")
        fakes.make_fake_rx(received(False), RATE)
        window.tb = rxf.AdvancedRxFlowgraph(uri="x", frequency=438_500_000.0, sample_rate=RATE, device_type="fake",
                                            on_dmr_event=window._on_dmr_event)
        window.demod_combo.setCurrentIndex(window.demod_combo.findData(rxf.AdvancedRxFlowgraph.MODE_DMR))
        self.assertTrue(window.dmr_row_widget.isVisibleTo(window))
        self.assertFalse(window.width_slider.isVisibleTo(window))
        window.tb.start()
        self.addCleanup(lambda: (window.tb.stop(), window.tb.wait()))
        lines = set()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and "Voice call end" not in window.dmr_log.toPlainText():
            app.processEvents()
            window._poll_dmr()
            lines.add(window.dmr_status_label.text())
            time.sleep(0.002)
        self.assertIn("call 1234567 to group 2407: Radio 1, Test", window.dmr_log.toPlainText())
        self.assertTrue(any("CC 5  1234567 -> TG 2407" in line for line in lines), lines)
        window.demod_combo.setCurrentIndex(window.demod_combo.findData(rxf.AdvancedRxFlowgraph.MODE_FM))
        self.assertFalse(window.dmr_row_widget.isVisibleTo(window))
        self.assertTrue(window.width_slider.isVisibleTo(window))


if __name__ == "__main__":
    unittest.main()
