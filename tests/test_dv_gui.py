"""D-STAR, C4FM and the "switch mode" hint in both Qt apps, offscreen with fake devices. No radio."""
import os
import tempfile
import time
import unittest

import numpy as np

from pluto_tx import dv_voice
from tests.test_dstar import NOT_BUILT


@unittest.skipUnless(dv_voice.VOICE_AVAILABLE, NOT_BUILT)
class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5 import QtCore, QtWidgets
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.home = tempfile.TemporaryDirectory()  # the apps remember callsigns: not in the real configuration
        QtCore.QSettings.setPath(QtCore.QSettings.NativeFormat, QtCore.QSettings.UserScope, cls.home.name)
        QtCore.QStandardPaths.setTestModeEnabled(True)

    @classmethod
    def tearDownClass(cls):
        cls.home.cleanup()

    def test_transmitter_rows_and_callsign(self):
        from pluto_tx import gui
        from pluto_tx.flowgraph import PlutoTxFlowgraph as FG
        from tests import fakes
        fakes.register_tx()
        window = gui.MainWindow("x")
        self.addCleanup(window.close)
        self.assertEqual(window.mode_combo.currentData(), FG.MODE_FM)  # the new entries do not change what it starts in
        self.assertEqual(gui.MainWindow("x", mode=FG.MODE_LSB).mode_combo.currentData(), FG.MODE_LSB)
        for mode, row, edit, name in ((FG.MODE_DSTAR, window.dstar_row_widget, window.dstar_callsign_edit, "dstar"),
                                      (FG.MODE_C4FM, window.c4fm_row_widget, window.c4fm_callsign_edit, "c4fm")):
            with self.subTest(name):
                self.assertFalse(row.isVisibleTo(window))
                window.mode_combo.setCurrentIndex(window.mode_combo.findData(mode))
                self.assertTrue(row.isVisibleTo(window))
                window._current_mode = mode
                edit.setText("")
                self.assertFalse(window._dmr_ptt_allowed())
                edit.setText("N0CALL")
                self.assertTrue(window._dmr_ptt_allowed())
        window.dstar_text_edit.setText("Hi")
        self.assertEqual(window._dstar_call(), ("N0CALL", "CQCQCQ", "", "", "", "Hi"))
        window.c4fm_dgid_spin.setValue(7)
        self.assertEqual(window._c4fm_call(), ("N0CALL", "ALL", "", "", 7, False))
        again = gui.MainWindow("x")  # remembered
        self.addCleanup(again.close)
        self.assertEqual((again.dstar_callsign_edit.text(), again.c4fm_dgid_spin.value()), ("N0CALL", 7))
        self.app.processEvents()

    def test_receiver_hint_switches_only_when_asked(self):
        from pluto_advanced_rx import flowgraph as rxf
        from pluto_advanced_rx import gui
        from tests import fakes
        FG = rxf.AdvancedRxFlowgraph
        fakes.make_fake_rx(np.zeros(4096, np.complex64), 1_000_000)
        window = gui.MainWindow("x")
        self.addCleanup(window.close)
        self.assertEqual(window.demod_combo.currentData(), FG.MODE_FM)
        window.device_type_combo.blockSignals(True)
        window.device_type_combo.addItem("fake", "fake")
        window.device_type_combo.setCurrentIndex(window.device_type_combo.findData("fake"))
        window.device_type_combo.blockSignals(False)
        window.tb = FG(uri="x", frequency=433.45e6, sample_rate=1_000_000, device_type="fake", **window._dv_kwargs())
        window.tb.start()  # only a running flowgraph lets the audio selector be switched
        self.addCleanup(window.tb.wait)
        self.addCleanup(window.tb.stop)
        time.sleep(0.2)
        window._on_demod_changed(0)
        combo = window.demod_combo
        window._on_dv_detected("dstar")  # the detector's report, while FM is selected
        window._poll_dv()
        self.assertTrue(window.dv_hint_widget.isVisibleTo(window))
        self.assertIn("D-STAR", window.dv_hint_label.text())
        self.assertEqual(combo.currentData(), FG.MODE_FM)  # nothing happens by itself
        window.dv_hint_button.click()
        self.assertEqual(combo.currentData(), FG.MODE_DSTAR)
        self.assertEqual(window.tb.demod_mode, FG.MODE_DSTAR)
        self.assertTrue(window.dv_row_widget.isVisibleTo(window))
        window._on_dv_detected("dstar")
        window._poll_dv()
        self.assertFalse(window.dv_hint_widget.isVisibleTo(window))  # the mode fits now
        window.tb.dstar_decoder.status = [{"mode": "dstar", "offset_hz": 120, "from": "N0CALL", "to": "CQCQCQ",
                                           "rpt1": "DIRECT", "rpt2": "DIRECT", "text": "Hi"}]
        window._on_dv_event({"at": 0, "info": "D-STAR N0CALL", "text": "Hi", "crc_ok": True})
        window._poll_dv()
        self.assertEqual(window.dv_status_label.text(), 'D-STAR  N0CALL -> CQCQCQ  "Hi"  offset +120 Hz')
        self.assertIn("D-STAR N0CALL: Hi", window.dv_log.toPlainText())
        combo.setCurrentIndex(combo.findData(FG.MODE_SSB))
        window._poll_dv()
        self.assertFalse(window.dv_hint_widget.isVisibleTo(window))  # no hint in modes without digital voice
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
