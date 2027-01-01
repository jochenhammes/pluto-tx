"""DmrDecoder: complex64 IQ at 100 kS/s in, 48 kHz float audio out, around dmr_ctypes. The audio stream is
continuous (silence between calls), 12 samples out per 25 in.
"""
import numpy as np
from gnuradio import gr

from . import dmr_ctypes as dmr

_IN_STEP, _OUT_STEP = 25, 12  # SAMPLE_RATE : AUDIO_RATE
_MAX_STEPS = 200              # 50 ms per call of general_work()
_RESET_KHZ = 5.0              # a retune by more than this drops the calls in progress


class DmrDecoder(gr.basic_block):
    """on_event(entry) is called for every log entry (see dmr_ctypes.read_events()), on the GNU Radio thread.
    `status` is the latest state of the timeslots (dmr_ctypes.read_status()); safe to read from any thread."""

    def __init__(self, on_event=None, khz: float = 0.0, active: bool = True):
        gr.basic_block.__init__(self, name="dmr_decoder", in_sig=[np.complex64], out_sig=[np.float32])
        self.set_output_multiple(_OUT_STEP)
        self.on_event = on_event or (lambda event: None)
        self.status = []
        self._khz = self._reset_khz = khz
        self._active = active
        dmr.reset()
        self._reset_pending = False

    def set_active(self, active: bool):
        """Only an active decoder looks at its input; an inactive one outputs silence at no cost."""
        if active and not self._active:
            self._reset_pending = True
        self._active = active
        if not active:
            self.status = []

    def set_frequency_khz(self, khz: float):
        if abs(khz - self._reset_khz) > _RESET_KHZ:
            self._reset_khz = khz
            self._reset_pending = True
        self._khz = khz

    def forecast(self, noutput_items, ninputs):
        return [max(1, noutput_items // _OUT_STEP) * _IN_STEP] * ninputs

    def general_work(self, input_items, output_items):
        in0, out0 = input_items[0], output_items[0]
        steps = min(len(in0) // _IN_STEP, len(out0) // _OUT_STEP, _MAX_STEPS)
        if steps == 0:
            return 0
        n_in, n_out = steps * _IN_STEP, steps * _OUT_STEP
        if not self._active:
            out0[:n_out] = 0
        else:
            if self._reset_pending:
                self._reset_pending = False
                dmr.reset()
            dmr.feed(np.ascontiguousarray(in0[:n_in]), self._khz)
            dmr.read_audio(out0[:n_out])
            self.status = dmr.read_status()
            for event in dmr.read_events():
                self.on_event(event)
        self.consume_each(n_in)
        return n_out
