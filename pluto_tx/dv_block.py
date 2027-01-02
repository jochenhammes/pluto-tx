"""GNU Radio block for digital voice transmit (DMR, D-STAR): speech at 8 kHz in, baseband at 48 kHz out. The coding
is in the transmitter it is built around (dmr_codec.DmrTransmitter, dstar_codec.DstarTransmitter), which names its
period_in, period_out and lead_periods.

Like gr-m17's coder it is started and ended from outside, but it never stops producing: a period out for every period
in, silence while no call is running. At the start of a call it produces lead_periods of silence without taking input,
which stays in the buffers downstream as a reserve; after the call it takes as much input without producing.
"""
import numpy as np
from gnuradio import gr


class DvEncoder(gr.basic_block):
    def __init__(self, transmitter, name: str = "dv_encoder"):
        gr.basic_block.__init__(self, name=name, in_sig=[np.float32], out_sig=[np.complex64])
        self.transmitter = transmitter
        self._in, self._out = transmitter.period_in, transmitter.period_out
        self._silence = 0  # periods of the reserve still to produce
        self._reserve = 0  # periods produced ahead and not yet given back
        self.set_output_multiple(self._out)
        # room for the reserve: were it not there, the silence would only push the speech back
        self.set_min_output_buffer((transmitter.lead_periods + 3) * self._out)
        self.set_relative_rate(self._out // self._in, 1)

    def forecast(self, noutput_items, ninputs):
        return [noutput_items // self._out * self._in] * ninputs

    def general_work(self, input_items, output_items):
        speech, out = input_items[0], output_items[0]
        taken = made = 0
        while True:
            lead = self.transmitter.take_lead()
            if lead:
                self._silence = max(self._silence, lead - self._reserve)
            if self._silence:
                if made + self._out > len(out):
                    break
                out[made:made + self._out] = 0
                made += self._out
                self._silence -= 1
                self._reserve += 1
                continue
            if taken + self._in > len(speech):
                break
            if self._reserve and self.transmitter.done:
                taken += self._in  # give the reserve back, or the delay would grow call by call
                self._reserve -= 1
                continue
            if made + self._out > len(out):
                break
            out[made:made + self._out] = self.transmitter.period(speech[taken:taken + self._in])
            taken += self._in
            made += self._out
        self.consume_each(taken)
        return made
