"""Receive from a radio that demodulates itself (AIOC on a handheld): its audio is passed through unchanged.

Nothing of AdvancedRxFlowgraph applies -- no carrier, no channel filter, no waterfall -- so this is its own, small
flowgraph with the parts a listener needs: the audio (`nf_gain`, to be connected by the caller) and its level.
"""
from gnuradio import analog, blocks, gr

LEVEL_PROBE_ALPHA = 1e-3  # ~20 ms at 48 kHz


class AudioPassthroughFlowgraph(gr.top_block):
    audio_only = True  # what a caller asks before using any of the SDR flowgraph's controls

    def __init__(self, device):
        """`device`: an RxDevice whose build_source() delivers the audio as the real part (AudioDevice)."""
        gr.top_block.__init__(self, "audio_passthrough")
        self.device = device
        self.sample_rate = int(device.sample_rate_hz)
        source = device.build_source()
        # AudioDevice doubles the signal for the demodulators; passed through it stays as the radio delivers it.
        source.gain.set_k(1.0)
        self.to_real = blocks.complex_to_real(1)
        self.nf_gain = blocks.multiply_const_ff(1.0)
        self.level_probe = analog.probe_avg_mag_sqrd_f(0.0, LEVEL_PROBE_ALPHA)
        self.connect(source, self.to_real, self.nf_gain)
        self.connect(self.to_real, self.level_probe)

    def shutdown(self):
        """Stop the flowgraph. Safe to call more than once."""
        try:
            self.stop()
            self.wait()
        except Exception as e:  # noqa: BLE001 -- e.g. the sound card was unplugged
            print(f"WARNING: flowgraph stop() failed: {e}")
