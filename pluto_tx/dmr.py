"""GNU Radio block for DMR transmit: speech at 8 kHz in, direct mode baseband at 48 kHz out (pluto_tx/dmr_codec.py).

Like gr-m17's coder it is started and ended from outside, but it never stops producing: 60 ms out for every 60 ms in,
silence while no call is running.
"""
import numpy as np
from gnuradio import gr

from . import dmr_codec


class DmrEncoder(gr.basic_block):
    def __init__(self, **call):
        gr.basic_block.__init__(self, name="dmr_encoder", in_sig=[np.float32], out_sig=[np.complex64])
        self.transmitter = dmr_codec.DmrTransmitter(**call)
        self.set_output_multiple(dmr_codec.PERIOD_OUT)
        self.set_relative_rate(dmr_codec.PERIOD_OUT // dmr_codec.PERIOD_IN, 1)

    def forecast(self, noutput_items, ninputs):
        return [noutput_items // dmr_codec.PERIOD_OUT * dmr_codec.PERIOD_IN] * ninputs

    def general_work(self, input_items, output_items):
        speech, out = input_items[0], output_items[0]
        periods = min(len(out) // dmr_codec.PERIOD_OUT, len(speech) // dmr_codec.PERIOD_IN)
        for i in range(periods):
            out[i * dmr_codec.PERIOD_OUT:(i + 1) * dmr_codec.PERIOD_OUT] = self.transmitter.period(
                speech[i * dmr_codec.PERIOD_IN:(i + 1) * dmr_codec.PERIOD_IN])
        self.consume_each(periods * dmr_codec.PERIOD_IN)
        return periods * dmr_codec.PERIOD_OUT
