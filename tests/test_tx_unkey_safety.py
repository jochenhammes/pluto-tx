"""Unkeying: RADE's End-of-Over tail (also when it is interrupted), and E-STOP / shutdown_safe() when unkeying itself fails."""
import os
import time
import unittest
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pluto_tx import flowgraph as txf
from pluto_tx.flowgraph import PlutoTxFlowgraph as FG
from tests import fakes


class _Device:
    """What the flowgraph told the device to do, in order."""

    def __init__(self, fg):
        self.calls = []
        for name in ("set_power", "post_unkey", "force_safe_state"):
            real = getattr(fg.device, name)
            setattr(fg.device, name, lambda *a, _name=name, _real=real: (self.calls.append((_name,) + a), _real(*a))[1])

    def names(self):
        return [c[0] for c in self.calls]


def _on_air(fg, seconds):
    """Samples with a signal that reached the sink during the next `seconds`."""
    before = len(fg.device.sink.data())
    time.sleep(seconds)
    return int((np.abs(np.array(fg.device.sink.data()[before:], dtype=np.complex64)) > 1e-3).sum())


class Base(unittest.TestCase):
    mode = FG.MODE_FM

    def setUp(self):
        fakes.register_tx()
        self.fg = FG(device_type="fake", mode=self.mode, source=FG.SRC_FILE)
        self.addCleanup(self.fg.shutdown_safe)
        self.fg.start()
        time.sleep(0.3)


@unittest.skipUnless(txf.RADE_AVAILABLE, "RADE is not installed")
class RadeEndOfOverTests(Base):
    mode = FG.MODE_RADE

    def setUp(self):
        super().setUp()
        self.fg.set_rade_eoo_enabled(True)
        self.device = _Device(self.fg)

    def over(self):
        self.fg.key_ptt()
        self.assertGreater(_on_air(self.fg, 1.0), 0)

    def test_unkey_sends_the_tail_and_turns_the_transmitter_off(self):
        self.over()
        self.fg.unkey_ptt()
        self.assertTrue(self.fg.keyed)                          # up for the tail
        time.sleep(self.fg.rade_eoo_hold_s + 0.1)
        self.fg.finish_unkey_rade()
        self.assertFalse(self.fg.keyed)
        self.assertIn("post_unkey", self.device.names())

    def test_the_next_over_transmits_again(self):
        for _ in range(2):
            self.over()
            self.fg.unkey_ptt()
            time.sleep(self.fg.rade_eoo_hold_s + 0.1)
            self.fg.finish_unkey_rade()
        self.over()

    def test_keying_again_during_the_tail(self):
        self.over()
        self.fg.unkey_ptt()
        self.over()                                             # no finish_unkey_rade() in between
        self.fg.finish_unkey_rade()                             # the late timer: nothing to do
        self.assertTrue(self.fg.keyed)

    def test_changing_the_mode_during_the_tail(self):
        self.over()
        self.fg.unkey_ptt()
        self.fg.set_mode(FG.MODE_FM)
        self.fg.finish_unkey_rade()
        self.fg.set_mode(FG.MODE_RADE)
        self.over()

    def test_emergency_stop_cuts_the_tail_and_the_flowgraph_stays_usable(self):
        self.over()
        self.fg.emergency_stop()
        self.assertFalse(self.fg.keyed)
        self.assertEqual(self.device.names()[-1], "force_safe_state")
        self.assertIn("post_unkey", self.device.names())
        self.over()

    def test_shutdown_while_keyed(self):
        self.over()
        self.fg.shutdown_safe()
        self.assertFalse(self.fg.keyed)
        self.assertIn("force_safe_state", self.device.names())


class FailingUnkeyTests(Base):
    """Whatever goes wrong while unkeying, the device is turned off."""

    def setUp(self):
        super().setUp()
        self.device = _Device(self.fg)
        self.fg.key_ptt()
        time.sleep(0.3)
        p = mock.patch.object(self.fg, "unkey_ptt", side_effect=RuntimeError("flowgraph says no"))
        p.start()
        self.addCleanup(p.stop)

    def check_off(self):
        self.assertFalse(self.fg.keyed)
        self.assertEqual(abs(self.fg.tx_gain.k()), 0.0)
        off = self.fg.device.primary_stage.off_value
        self.assertIn(("set_power", self.fg.device.primary_stage.name, off), self.device.calls)
        self.assertIn("post_unkey", self.device.names())
        self.assertIn("force_safe_state", self.device.names())

    def test_emergency_stop(self):
        self.fg.emergency_stop()
        self.check_off()

    def test_shutdown_safe(self):
        self.fg.shutdown_safe()
        self.check_off()

    def test_a_device_step_that_fails_does_not_stop_the_others(self):
        self.fg.device.set_power = mock.Mock(side_effect=OSError("gone"))
        self.fg.emergency_stop()
        self.assertFalse(self.fg.keyed)
        self.assertIn("post_unkey", self.device.names())
        self.assertIn("force_safe_state", self.device.names())


class GuiEstopTests(unittest.TestCase):
    def test_the_estop_button_uses_emergency_stop(self):
        from PyQt5 import QtWidgets
        from pluto_tx import gui
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        window = gui.MainWindow.__new__(gui.MainWindow)
        for name in ("_repeat_cancel", "_js8_cancel_sequence", "_reset_ptt_button_visual", "_set_indicator_idle", "_style_estop_button"):
            setattr(window, name, mock.Mock())
        window.tb, window.ptt_button, window.status_label = mock.Mock(), mock.Mock(), mock.Mock()
        window._on_estop_toggled(True)
        window.tb.emergency_stop.assert_called_once_with()
        self.assertFalse(window._armed)


if __name__ == "__main__":
    unittest.main()
