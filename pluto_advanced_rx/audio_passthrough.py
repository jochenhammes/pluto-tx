"""Receive from a radio that demodulates itself (AIOC on a handheld): its audio is passed through unchanged.

Nothing of AdvancedRxFlowgraph applies -- no carrier, no channel filter, no waterfall -- so this is its own, small
flowgraph with the parts a listener needs: the audio (`nf_gain`, to be connected by the caller) and its level.
"""
import math

from gnuradio import analog, blocks, gr
from gnuradio import filter as gr_filter

LEVEL_PROBE_ALPHA = 1e-3  # ~20 ms at 48 kHz
HIGH_PASS_HZ = 60.0       # below any voice: takes out the DC level of the sound card's input


class AudioPassthroughFlowgraph(gr.top_block):
    audio_only = True  # what a caller asks before using any of the SDR flowgraph's controls

    def __init__(self, device):
        """`device`: an RxDevice whose build_source() delivers the audio as the real part (AudioDevice)."""
        gr.top_block.__init__(self, "audio_passthrough")
        self.device = device
        self.sample_rate = int(device.sample_rate_hz)
        source = self._source = device.build_source()
        # AudioDevice doubles the signal for the demodulators; passed through it stays as the radio delivers it.
        source.gain.set_k(1.0)
        self.to_real = blocks.complex_to_real(1)
        # An AIOC on a handheld with its squelch closed delivers a constant near minus full scale (measured on a UV-K5: -0.89).
        a = math.exp(-2.0 * math.pi * HIGH_PASS_HZ / self.sample_rate)
        self.high_pass = gr_filter.iir_filter_ffd([(1.0 + a) / 2.0, -(1.0 + a) / 2.0], [1.0, -a], False)
        self.nf_gain = blocks.multiply_const_ff(1.0)
        self.level_probe = analog.probe_avg_mag_sqrd_f(0.0, LEVEL_PROBE_ALPHA)
        self.connect(source, self.to_real, self.high_pass, self.nf_gain)
        self.connect(self.high_pass, self.level_probe)

    def shutdown(self):
        """Stop the flowgraph. Safe to call more than once."""
        try:
            self.stop()
            self.wait()
        except Exception as e:  # noqa: BLE001 -- e.g. the sound card was unplugged
            print(f"WARNING: flowgraph stop() failed: {e}")
        # A stopped ALSA source keeps the card open until the block is destroyed, and whoever still holds this object
        # (a polling loop, for a moment) would keep it from being opened again: let go of the block here.
        self.disconnect_all()
        self._source = None
