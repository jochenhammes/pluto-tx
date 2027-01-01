"""PSK31 receive in software: the transmitter's own signal, weak and off frequency as it arrives over the air."""
import unittest

import numpy as np

from pluto_tx import psk31
from pluto_advanced_rx import flowgraph as rxf
from tests import fakes

RATE = 500_000
TONE = 2500.0
TEXT = "de N0CALL test 12345"


def received(level, offset_hz):
    """A USB transmission of TEXT as complex baseband at RATE, `level` high and `offset_hz` off."""
    states = psk31._differential_encode(psk31._text_to_bits(" " * 40 + TEXT + "  "))
    envelope = psk31._synthesize_bpsk(states, RATE, 0.0, 1.0)  # at 0 Hz: the signed envelope
    t = np.arange(len(envelope)) / RATE
    return (level * envelope * np.exp(2j * np.pi * (TONE + offset_hz) * t)).astype(np.complex64)


class ReceiveTests(unittest.TestCase):
    def decode(self, iq):
        fakes.make_fake_rx(iq, RATE)
        got = []
        rx = rxf.AdvancedRxFlowgraph(uri="x", frequency=433_450_000.0, sample_rate=RATE, device_type="fake",
                                     demod_mode=rxf.AdvancedRxFlowgraph.MODE_SSB, active_digimode="psk31",
                                     on_psk31_char=got.append, psk31_tone_hz=TONE)
        rx.start()
        rx.wait()  # the recording ends, and with it the flowgraph
        return "".join(got)

    def test_a_weak_signal_off_frequency_decodes(self):
        for level, offset in ((0.5, 0.0), (0.005, 150.0), (0.0003, -150.0)):
            with self.subTest(level=level, offset=offset):
                self.assertIn(TEXT, self.decode(received(level, offset)))
