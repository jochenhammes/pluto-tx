"""GNU Radio block around a digital voice receiver (dv_rx.DvReceiver): complex64 I/Q with the channel at 0 Hz at
48 kS/s in, 48 kHz float audio out, one sample for one (silence between calls).
"""
import numpy as np
from gnuradio import gr

from . import dv_detect, dv_rx

_PIECE = 960        # 20 ms, the least the receiver is fed with
_RESET_KHZ = 5.0    # a retune by more than this drops the call in progress


class DvDecoder(gr.sync_block):
    """receiver: a dv_rx.DvReceiver. on_event(entry) is called for every log entry, on the GNU Radio thread.
    `status` is the latest state of the call (read_status()); safe to read from any thread."""

    def __init__(self, receiver: "dv_rx.DvReceiver", on_event=None, khz: float = 0.0, active: bool = True):
        gr.sync_block.__init__(self, name=f"{receiver.MODE}_decoder", in_sig=[np.complex64], out_sig=[np.float32])
        self.set_output_multiple(_PIECE)
        self.receiver = receiver
        self.on_event = on_event or (lambda event: None)
        self.status = []
        self._khz = self._reset_khz = khz
        self._active = active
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

    def work(self, input_items, output_items):
        in0, out0 = input_items[0], output_items[0]
        if not self._active:
            out0[:] = 0
            return len(out0)
        if self._reset_pending:
            self._reset_pending = False
            self.receiver.reset()
        self.receiver.feed(np.ascontiguousarray(in0[:len(out0)]), self._khz)
        self.receiver.read_audio(out0)
        self.status = self.receiver.read_status()
        for event in self.receiver.read_events():
            self.on_event(event)
        return len(out0)


class DvDetect(gr.sync_block):
    """Which digital voice mode is on the channel (dv_detect.Detector), from the same input as a DvDecoder.
    on_change(mode or None) is called on the GNU Radio thread; `mode` holds the latest."""

    def __init__(self, on_change, khz: float = 0.0, active: bool = True):
        gr.sync_block.__init__(self, name="dv_detect", in_sig=[np.complex64], out_sig=[])
        self.detector = dv_detect.Detector()
        self.on_change = on_change
        self.mode = None
        self._reset_khz = khz
        self._active = active
        self._reset_pending = False
        self._held = []
        self._count = 0

    def set_active(self, active: bool):
        if active and not self._active:
            self._reset_pending = True
        self._active = active
        if not active:
            self._report(None)

    def set_frequency_khz(self, khz: float):
        if abs(khz - self._reset_khz) > _RESET_KHZ:
            self._reset_khz = khz
            self._reset_pending = True

    def _report(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.on_change(mode)

    def work(self, input_items, output_items):
        in0 = input_items[0]
        if not self._active:
            return len(in0)
        if self._reset_pending:
            self._reset_pending = False
            self.detector.reset()
            self._held, self._count = [], 0
        self._held.append(np.array(in0))
        self._count += len(in0)
        if self._count >= _PIECE:
            self._report(self.detector.feed(np.concatenate(self._held)))
            self._held, self._count = [], 0
        return len(in0)
