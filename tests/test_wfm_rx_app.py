"""WFM as a mode of AdvancedRxFlowgraph (pluto-advanced-rx and Web-TRX): the same decoder as `pluto-cli rx wfm`, fed by a
fake device with the output of `pluto-cli tx wfm`'s signal chain."""
import unittest
from unittest import mock

import numpy as np
from gnuradio import blocks, gr

from pluto_advanced_rx import config, wfm
from tests import fakes
from tests.test_wfm_rx import db, tone, transmit

RATE = 2_500_000


def as_received(iq, rate=RATE):
    """What a device tuned LO_OFFSET_HZ below the station delivers: the station sits that far above the middle."""
    n = np.arange(len(iq))
    return (iq * np.exp(2j * np.pi * wfm.LO_OFFSET_HZ * n / rate)).astype(np.complex64)


def build(iq, rate=RATE, frequency=90_300_000.0, **kwargs):
    """(flowgraph, left, right): the two audio channels tapped behind gain and mute, as the speakers get them."""
    from pluto_advanced_rx import flowgraph as rxf
    fakes.make_fake_rx(iq, rate)
    with mock.patch("pluto_advanced_rx.flowgraph.audio_devices.open_output_device", side_effect=lambda *a: blocks.null_sink(gr.sizeof_float)):
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=frequency, sample_rate=rate, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_WFM, **kwargs)
    left, right = blocks.vector_sink_f(), blocks.vector_sink_f()
    rx.connect(rx.rx_mute, left)
    rx.connect(rx.rx_mute_right, right)
    return rx, left, right


def play(rx, left, right, muted=False):
    rx.set_rx_muted(muted)
    rx.run()
    skip = int(0.3 * wfm.AUDIO_RATE)
    return np.array(left.data())[skip:], np.array(right.data())[skip:]


class WfmModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.iq = as_received(transmit(("tone", 1000.0, 400.0, 0.5), rate=RATE, preemphasis_us=0))

    def test_stereo_reaches_both_outputs(self):
        rx, l, r = build(self.iq, wfm_deemphasis_us=0)
        left, right = play(rx, l, r)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.5, delta=0.03)
        self.assertAlmostEqual(abs(tone(right, 400)), 0.5, delta=0.03)
        self.assertGreater(db(tone(left, 1000), tone(right, 1000)), 38)
        self.assertGreater(db(tone(right, 400), tone(left, 400)), 38)
        self.assertTrue(rx.wfm.pilot_present())

    def test_mono_switch_gives_the_sum(self):
        rx, l, r = build(self.iq, wfm_deemphasis_us=0, wfm_stereo=False)
        left, right = play(rx, l, r)
        np.testing.assert_allclose(left, right, atol=1e-5)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.25, delta=0.02)  # (L + R) / 2
        self.assertTrue(rx.wfm.pilot_present())  # the pilot is still watched

    def test_volume_and_mute_apply_to_both_channels(self):
        rx, l, r = build(self.iq, wfm_deemphasis_us=0, nf_gain=0.5)
        left, right = play(rx, l, r)
        self.assertAlmostEqual(abs(tone(left, 1000)), 0.25, delta=0.02)
        self.assertAlmostEqual(abs(tone(right, 400)), 0.25, delta=0.02)
        rx, l, r = build(self.iq)
        left, right = play(rx, l, r, muted=True)
        self.assertEqual(float(np.max(np.abs(left))), 0.0)
        self.assertEqual(float(np.max(np.abs(right))), 0.0)

    def test_the_device_is_tuned_below_the_station(self):
        rx, _, _ = build(self.iq)
        self.assertEqual(rx.nominal_freq_hz, 90_300_000.0)
        self.assertEqual(rx.device.frequency_hz, 90_300_000.0 - wfm.LO_OFFSET_HZ)
        self.assertEqual(rx.spectrum_center_hz(), 90_300_000.0 - wfm.LO_OFFSET_HZ)
        with mock.patch.object(rx.device, "set_frequency") as tune:
            rx.set_frequency(100_100_000.0)
            tune.assert_called_once_with(100_100_000.0 - wfm.LO_OFFSET_HZ)
            tune.reset_mock()
            rx.set_fine_offset(10_000.0)
            tune.assert_called_once_with(100_110_000.0 - wfm.LO_OFFSET_HZ)
        self.assertEqual(rx.nominal_freq_hz, 100_100_000.0)

    def test_other_modes_are_not_shifted(self):
        from pluto_advanced_rx import flowgraph as rxf
        fakes.make_fake_rx(self.iq, RATE)
        with mock.patch("pluto_advanced_rx.flowgraph.audio_devices.open_output_device", side_effect=lambda *a: blocks.null_sink(gr.sizeof_float)):
            rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=145_500_000.0, sample_rate=RATE, device_type="fake")
        self.assertEqual(rx.device.frequency_hz, 145_500_000.0)
        self.assertEqual(rx.spectrum_center_hz(), 145_500_000.0)
        self.assertIsNone(rx.wfm)
        self.assertIsNone(rx.rx_mute_right)

    def test_the_mode_is_fixed_at_construction(self):
        from pluto_advanced_rx import flowgraph as rxf
        rx, _, _ = build(self.iq)
        with self.assertRaises(ValueError):
            rx.set_demod_mode(rxf.AdvancedRxFlowgraph.MODE_FM)

    def test_too_low_a_sample_rate_is_refused(self):
        with self.assertRaises(ValueError):
            build(self.iq, rate=500_000)

    def test_minimum_rate_agrees_with_the_decoder(self):
        self.assertEqual(config.WFM_MIN_SAMPLE_RATE_HZ, wfm.MIN_SAMPLE_RATE_HZ)
        self.assertEqual(config.WFM_DEEMPHASIS_DEFAULT_US, 50)

    def test_deemphasis_can_change_while_running(self):
        rx, l, r = build(self.iq, wfm_deemphasis_us=0)
        rx.set_wfm_deemphasis(75)
        left, _ = play(rx, l, r)
        flat = abs(tone(left, 1000))
        rx2, l2, r2 = build(self.iq, wfm_deemphasis_us=75)
        left2, _ = play(rx2, l2, r2)
        self.assertAlmostEqual(flat, abs(tone(left2, 1000)), delta=0.005)


if __name__ == "__main__":
    unittest.main()


class WfmGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5 import QtWidgets
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def window(self, rate=RATE):
        from pluto_advanced_rx import flowgraph as rxf, gui
        fakes.make_fake_rx(np.zeros(4096, np.complex64), rate)
        w = gui.MainWindow("x")
        w.device_type_combo.blockSignals(True)
        w.device_type_combo.addItem("fake", "fake")
        w.device_type_combo.setCurrentIndex(w.device_type_combo.findData("fake"))
        w.device_type_combo.blockSignals(False)
        w.tb = rxf.AdvancedRxFlowgraph(uri="x", frequency=90.3e6, sample_rate=rate, device_type="fake")
        w.freq_spin.setValue(90.3)
        w._silent = mock.patch("pluto_advanced_rx.flowgraph.audio_devices.open_output_device",
                               side_effect=lambda *a: blocks.null_sink(gr.sizeof_float))
        w._silent.start()
        self.addCleanup(w._silent.stop)
        return w

    def test_selecting_wfm_rebuilds_with_the_shifted_tuning_and_back(self):
        from pluto_advanced_rx.flowgraph import AdvancedRxFlowgraph as Rx
        w = self.window()
        w.demod_combo.setCurrentIndex(w.demod_combo.findData(Rx.MODE_WFM))
        self.assertEqual(w.tb.demod_mode, Rx.MODE_WFM)
        self.assertIsNotNone(w.tb.wfm)
        self.assertFalse(w.wfm_stereo_check.isHidden())
        self.assertTrue(w.width_slider.isHidden())
        self.assertAlmostEqual(w.waterfall._center_hz if hasattr(w.waterfall, "_center_hz") else w.tb.spectrum_center_hz(),
                               90.3e6 - wfm.LO_OFFSET_HZ, delta=1)
        w.wfm_stereo_check.setChecked(False)
        w.wfm_deemph_combo.setCurrentIndex(w.wfm_deemph_combo.findData(75))
        w.demod_combo.setCurrentIndex(w.demod_combo.findData(Rx.MODE_FM))
        self.assertEqual(w.tb.demod_mode, Rx.MODE_FM)
        self.assertIsNone(w.tb.wfm)
        self.assertEqual(w.tb.device.frequency_hz, 90.3e6)
        self.assertTrue(w.wfm_stereo_check.isHidden())
        w.tb.shutdown()

    def test_low_sample_rates_are_refused_in_wfm(self):
        from pluto_advanced_rx.flowgraph import AdvancedRxFlowgraph as Rx
        w = self.window(rate=1_000_000)
        w.demod_combo.setCurrentIndex(w.demod_combo.findData(Rx.MODE_WFM))
        self.assertEqual(w.tb.demod_mode, Rx.MODE_WFM)  # 1 MS/s is enough
        w.tb.shutdown()
        w = self.window(rate=500_000)
        w.tb.set_demod_mode = mock.Mock()  # an unstarted flowgraph has no selector inputs yet
        w.demod_combo.setCurrentIndex(w.demod_combo.findData(Rx.MODE_WFM))
        self.assertEqual(w.tb.demod_mode, Rx.MODE_FM)
        self.assertEqual(w.demod_combo.currentData(), Rx.MODE_FM)
        self.assertIn("at least", w.status_label.text())
        w.tb.shutdown()

    def test_wfm_with_a_digimode_shows_fm_next_to_it(self):
        from pluto_advanced_rx.flowgraph import AdvancedRxFlowgraph as Rx
        w = self.window()
        w.demod_combo.setCurrentIndex(w.demod_combo.findData(Rx.MODE_WFM))
        w._rebuild_for_digimode("pocsag")
        self.assertEqual(w.tb.demod_mode, Rx.MODE_FM)
        self.assertEqual(w.tb.active_digimode, "pocsag")
        w._rebuild_for_digimode(None)
        self.assertEqual(w.tb.demod_mode, Rx.MODE_WFM)
        w.tb.shutdown()
