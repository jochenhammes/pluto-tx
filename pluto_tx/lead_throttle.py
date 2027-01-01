"""LeadThrottle: like blocks.throttle, but it runs `lead_s` ahead of real time, so that this much is queued in
front of the device.

A plain throttle hands the device exactly what it is just about to send. A few ms of delay in this process and the
device runs dry -- on a HackRF that is a gap of one or more 65 ms transfers in the carrier. The count starts anew
with every start() of the flowgraph, i.e. also after lock()/unlock(), which rebuilds a HackRF's sink and empties its
queue."""
import time

import numpy as np
from gnuradio import gr


class LeadThrottle(gr.sync_block):
    def __init__(self, sample_rate, chunk, lead_s, dtype=np.float32):
        gr.sync_block.__init__(self, name="LeadThrottle", in_sig=[dtype], out_sig=[dtype])
        self._rate = float(sample_rate)
        self._chunk = int(chunk)  # at most this many per call, and in steady state exactly (see config.py)
        self._lead_s = float(lead_s)
        self._t0 = None
        self._count = 0

    def start(self):
        self._t0 = None
        return True

    def work(self, input_items, output_items):
        n = min(len(input_items[0]), len(output_items[0]), self._chunk)
        now = time.monotonic()
        if self._t0 is None:
            self._t0, self._count = now, 0
        early = (self._count + n) / self._rate - (now - self._t0) - self._lead_s
        if early > 0:
            time.sleep(early)
        output_items[0][:n] = input_items[0][:n]
        self._count += n
        return n
