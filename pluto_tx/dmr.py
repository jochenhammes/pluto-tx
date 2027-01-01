"""GNU Radio block for DMR transmit: speech at 8 kHz in, direct mode baseband at 48 kHz out (pluto_tx/dmr_codec.py).

Like gr-m17's coder it is started and ended from outside, but it never stops producing: 60 ms out for every 60 ms in,
silence while no call is running. At the start of a call it produces dmr_codec.LEAD_PERIODS of silence without taking
input, which stays in the buffers downstream as a reserve; after the call it takes as much input without producing.
"""
import numpy as np
from gnuradio import gr

from . import dmr_codec


class DmrEncoder(gr.basic_block):
    def __init__(self, **call):
        gr.basic_block.__init__(self, name="dmr_encoder", in_sig=[np.float32], out_sig=[np.complex64])
        self.transmitter = dmr_codec.DmrTransmitter(**call)
        self._silence = 0  # periods of the reserve still to produce
        self._reserve = 0  # periods produced ahead and not yet given back
        self.set_output_multiple(dmr_codec.PERIOD_OUT)
        # room for the reserve: were it not there, the silence would only push the speech back
        self.set_min_output_buffer((dmr_codec.LEAD_PERIODS + 3) * dmr_codec.PERIOD_OUT)
        self.set_relative_rate(dmr_codec.PERIOD_OUT // dmr_codec.PERIOD_IN, 1)

    def forecast(self, noutput_items, ninputs):
        return [noutput_items // dmr_codec.PERIOD_OUT * dmr_codec.PERIOD_IN] * ninputs

    def general_work(self, input_items, output_items):
        speech, out = input_items[0], output_items[0]
        taken = made = 0
        while True:
            lead = self.transmitter.take_lead()
            if lead:
                self._silence = max(self._silence, lead - self._reserve)
            if self._silence:
                if made + dmr_codec.PERIOD_OUT > len(out):
                    break
                out[made:made + dmr_codec.PERIOD_OUT] = 0
                made += dmr_codec.PERIOD_OUT
                self._silence -= 1
                self._reserve += 1
                continue
            if taken + dmr_codec.PERIOD_IN > len(speech):
                break
            if self._reserve and self.transmitter.done:
                taken += dmr_codec.PERIOD_IN  # give the reserve back, or the delay would grow call by call
                self._reserve -= 1
                continue
            if made + dmr_codec.PERIOD_OUT > len(out):
                break
            out[made:made + dmr_codec.PERIOD_OUT] = self.transmitter.period(speech[taken:taken + dmr_codec.PERIOD_IN])
            taken += dmr_codec.PERIOD_IN
            made += dmr_codec.PERIOD_OUT
        self.consume_each(taken)
        return made
