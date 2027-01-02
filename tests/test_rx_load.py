"""What the receiver builds and runs only when it is needed: idle branches cost processor time on a real device."""
import time
import types
import unittest
from unittest import mock

import numpy as np
import pmt
from gnuradio import gr

from pluto_advanced_rx import flowgraph as rxf
from tests import fakes

RATE = 2_000_000
FG = rxf.AdvancedRxFlowgraph


class _Block(gr.basic_block):
    """Stands in for a decoder that is not installed here: takes its input and puts out nothing."""

    def __init__(self, in_type, out_type, port=None):
        gr.basic_block.__init__(self, name="stand_in", in_sig=[in_type], out_sig=[out_type])
        if port:
            self.message_port_register_out(pmt.intern(port))
        self.restarts = 0

    def general_work(self, input_items, output_items):
        self.consume_each(len(input_items[0]))
        return 0

    def restart(self):
        self.restarts += 1


def run_receiver(case, **kwargs):
    fakes.make_fake_rx(np.zeros(RATE, np.complex64), RATE)
    rx = FG(uri="x", frequency=438.5e6, sample_rate=RATE, device_type="fake", **kwargs)
    case.addCleanup(rx.wait)
    case.addCleanup(rx.stop)
    return rx


def wait_for(condition):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not condition():
        time.sleep(0.01)
    return condition()


class IdleBranchTests(unittest.TestCase):
    def test_file_broadcast_is_built_only_where_its_frames_are_taken(self):
        self.assertIsNone(run_receiver(self).filebroadcast_deframer)
        self.assertIsNotNone(run_receiver(self, on_filebroadcast_frame=lambda frame: None).filebroadcast_deframer)

    def test_rade_hears_nothing_outside_its_mode(self):
        with mock.patch.object(rxf, "RADE_AVAILABLE", True), \
                mock.patch.object(rxf, "RadeDecoder", lambda auto_tune: _Block(np.complex64, np.int16)):
            rx = run_receiver(self)
            fm_filter_output = rx.if_filter
            rx.start()
            self.assertTrue(wait_for(lambda: fm_filter_output.nitems_written(0) > 20_000))
            self.assertEqual(rx.rade_decoder.nitems_read(0), 0)
            rx.set_demod_mode(FG.MODE_RADE)
            self.assertEqual(rx.rade_decoder.restarts, 1)
            self.assertTrue(rx.mode_gates[FG.MODE_RADE].enabled())
            rx.set_demod_mode(FG.MODE_FM)
            self.assertFalse(rx.mode_gates[FG.MODE_RADE].enabled())

    def test_m17_hears_nothing_outside_its_mode(self):
        m17 = types.SimpleNamespace(m17_decoder=lambda *a: _Block(np.float32, np.uint8, "fields"),
                                    codec2_decoder=lambda: _Block(np.uint8, np.int16))
        with mock.patch.object(rxf, "M17_AVAILABLE", True), mock.patch.object(rxf, "_m17", m17):
            rx = run_receiver(self)
            rx.start()
            self.assertTrue(wait_for(lambda: rx.if_filter.nitems_written(0) > 20_000))
            self.assertEqual(rx.m17_decoder.nitems_read(0), 0)
            rx.set_demod_mode(FG.MODE_M17)
            self.assertTrue(rx.mode_gates[FG.MODE_M17].enabled())
