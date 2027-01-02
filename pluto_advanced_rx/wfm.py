"""Wideband FM broadcast decoder (mono or pilot-tone stereo) for any GNU Radio top block.

Shared by `pluto-cli rx wfm` (its own small flowgraph), pluto-advanced-rx and Web-TRX (a mode of AdvancedRxFlowgraph).
WfmDecoder.build(tb, source) connects the whole chain into `tb`:

    SDR IQ -> [mix back by lo_offset_hz] -> channel low-pass + decimation -> 384 kS/s -> quadrature demod (75 kHz = 1.0)
      -> 192 kS/s multiplex (MPX)
      -> mono:   15 kHz low-pass, 48 kS/s
      -> stereo: 19 kHz pilot -> PLL -> 38 kHz carrier -> L-R (15 kHz low-pass, 48 kS/s), switched in by the pilot
      -> matrix (L = M + S, R = M - S) -> 50/75 us de-emphasis -> DC blocker -> volume -> limiter

and leaves `left`/`right` (48 kS/s, +-1.0) for the caller to wire to its output. No RDS, no noise-dependent blend:
stereo is on when the pilot is there, off when it is not.
"""
import math
from fractions import Fraction

import numpy as np
from gnuradio import analog, blocks, filter, gr
from gnuradio.fft import window
from gnuradio.filter import firdes

MIN_SAMPLE_RATE_HZ = 960_000  # a stereo signal is about 260 kHz wide, plus the LO offset
DEMOD_RATE = 384_000    # the occupied bandwidth of a stereo signal is about +-130 kHz: more than a 192 kS/s IF can hold
MPX_RATE = 192_000
AUDIO_RATE = 48_000
DEVIATION_HZ = 75_000.0  # what 1.0 on the demodulator output stands for
MAX_IF_RATE = 768_000    # the first, cheap decimation stops before this
DEFAULT_CHANNEL_WIDTH_HZ = 240_000.0  # flat passband; a stereo signal's sidebands reach +-120 kHz and more
CHANNEL_WIDTH_RANGE_HZ = (100_000.0, 280_000.0)
CHANNEL_TRANSITION_HZ = 80_000.0     # a neighbour 200 kHz away is in the stop band
MPX_CUTOFF_HZ, MPX_TRANS_HZ = 62_000, 23_000   # keeps RDS (57 kHz) for a later decoder, folds nothing back at 192 kS/s
AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ = 16_500, 3_000  # the transmitter's own filter: flat to 15 kHz, gone before the pilot
PILOT_HZ = 19_000
PILOT_LOOP_BW = 0.001   # rad/sample at 192 kS/s
PILOT_AUDIO_FRACTION = 0.9  # a stereo signal gives 90 % of its deviation to the audio, 10 % to the pilot
# Stereo is on when the pilot stands out of the noise next to it and is not just noise itself: its power density against
# that of the empty band at 20.6..22 kHz (a noise-only multiplex gives about 0.8), plus a floor under its own level.
PILOT_BAND_HZ = (18_800, 19_200)
PILOT_TRANS_HZ = 1_500
NOISE_BAND_HZ = (20_600, 22_000)
NOISE_TRANS_HZ = 1_200
PILOT_RATIO_ON, PILOT_RATIO_OFF = 6.0, 3.0
PILOT_FLOOR_ON, PILOT_FLOOR_OFF = (0.02 * 0.5) ** 2, (0.013 * 0.5) ** 2  # one-sided analytic signal: half the amplitude
PILOT_POWER_ALPHA = 5e-4
STEREO_FADE_ALPHA = 5e-3  # per 48 kS/s sample: a few ms between mono and stereo
DC_HIGHPASS_HZ = 5.0     # a carrier that is not centred leaves a constant at the demodulator output
# Every SDR leaks its LO into the middle of the band, the HackRF without any correction (-34 dBFS, stronger than a broadcast
# station on an indoor antenna: the demodulator locks onto it and the station is gone). So the device is always tuned
# LO_OFFSET_HZ below the station and the signal is mixed back digitally, which puts the spike outside the channel filter.
# Removing it by averaging would remove a station's own unmodulated carrier, too.
LO_OFFSET_HZ = 250_000.0
SUBCARRIER_SIGN = -1.0   # sign of Im(ref^2) against the transmitter's sin(2 w t); fixed by the offline round-trip test
DEEMPHASIS_CHOICES_US = (0, 50, 75)


def deemphasis_fir(fs, tau_s, ntaps=129):
    """Linear-phase FIR with the analog first-order de-emphasis curve, 0 dB at 1 kHz. The bilinear IIR of emphasis.py
    is 1.3 dB off at 10 kHz at 48 kS/s: close enough for a voice channel, not for 15 kHz of music."""
    n = 4096
    f = np.fft.rfftfreq(n, 1 / fs)
    h = np.fft.irfft(1 / np.sqrt(1 + (2 * np.pi * f * tau_s) ** 2), n)  # zero phase: centred on index 0
    half = ntaps // 2
    taps = np.concatenate([h[-half:], h[:half + 1]]) * np.hamming(ntaps)
    gain = abs(np.sum(taps * np.exp(-2j * np.pi * 1000.0 / fs * np.arange(ntaps))))
    return (taps / gain).tolist()


def _deemphasis_taps(us):
    """No de-emphasis is a single tap, so that the filter block can stay in the graph and be retaped while it runs."""
    return deemphasis_fir(AUDIO_RATE, us * 1e-6) if us else [1.0]


class WfmDecoder:
    """Builds the chain above into a top block. `sample_rate`: of the complex source. `lo_offset_hz`: the source was tuned that
    far below the station (see LO_OFFSET_HZ). `stereo=False` leaves the whole pilot/difference-signal part out.

    After build(): `left`, `right` (output blocks, 48 kS/s), `channel` (complex, 384 kS/s, the channel filter's output --
    for a squelch or level meter). Runtime: set_deemphasis(), set_stereo_enabled(), set_volume_db() and the read-outs."""

    def __init__(self, sample_rate, stereo=True, deemphasis_us=50.0, channel_width_hz=DEFAULT_CHANNEL_WIDTH_HZ, volume_db=0.0,
                 lo_offset_hz=0.0):
        self.sample_rate = int(sample_rate)
        self.stereo = stereo
        self.deemphasis_us = deemphasis_us
        self.channel_width_hz = channel_width_hz
        self.volume_db = volume_db
        self.lo_offset_hz = lo_offset_hz
        self.left = self.right = self.channel = None
        self._deemph_filters = []
        self._volume_blocks = []
        self._side_switch = None
        self.pilot_power_probe = blocks.probe_signal_f()
        self.pilot_gate_probe = blocks.probe_signal_f()
        self.if_probe = blocks.probe_signal_f()

    def set_lo_offset(self, offset_hz):
        """Moves the mixer of a chain built with an LO offset."""
        self.lo_offset_hz = offset_hz
        self.oscillator.set_frequency(-offset_hz)

    def build(self, tb, source):
        # --- IF: channel filter with a cheap integer decimation, then the exact rational step to 384 kS/s
        decimation = max(1, self.sample_rate // MAX_IF_RATE)
        taps = firdes.low_pass(1.0, self.sample_rate, self.channel_width_hz / 2 + CHANNEL_TRANSITION_HZ / 2, CHANNEL_TRANSITION_HZ,
                               window.WIN_HAMMING)
        channel = filter.fir_filter_ccf(decimation, taps)
        if self.lo_offset_hz:
            mixer = blocks.multiply_cc()
            oscillator = self.oscillator = analog.sig_source_c(
                self.sample_rate, analog.GR_COS_WAVE, -self.lo_offset_hz, 1.0)
            tb.connect(source, (mixer, 0))
            tb.connect(oscillator, (mixer, 1))
            tb.connect(mixer, channel)
        else:
            tb.connect(source, channel)
        ratio = Fraction(DEMOD_RATE * decimation, self.sample_rate)
        last = channel
        if ratio != 1:
            resampler = filter.rational_resampler_ccf(
                interpolation=ratio.numerator, decimation=ratio.denominator, taps=[], fractional_bw=0.4)
            tb.connect(last, resampler)
            last = resampler
        self.channel = last

        # --- level of the channel, for the status line
        if_power = blocks.complex_to_mag_squared()
        if_smooth = filter.single_pole_iir_filter_ff(5e-5)
        tb.connect(last, if_power, if_smooth, self.if_probe)

        # --- demodulate; 1.0 = full deviation
        demod = analog.quadrature_demod_cf(DEMOD_RATE / (2 * math.pi * DEVIATION_HZ))
        mpx_taps = firdes.low_pass(1.0, DEMOD_RATE, MPX_CUTOFF_HZ, MPX_TRANS_HZ, window.WIN_HAMMING)
        mpx = filter.fir_filter_fff(DEMOD_RATE // MPX_RATE, mpx_taps)
        tb.connect(last, demod, mpx)

        # --- 15 kHz audio, decimated to 48 kS/s; the same filter for the sum and the (mixed down) difference signal
        audio_taps = firdes.low_pass(1.0, MPX_RATE, AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ, window.WIN_BLACKMAN)
        mid = filter.fir_filter_fff(MPX_RATE // AUDIO_RATE, audio_taps)
        if self.stereo:
            left, right = self._build_stereo(tb, mpx, mid, audio_taps)
        else:
            tb.connect(mpx, mid)
            left = right = mid

        # --- de-emphasis, DC, volume, protection against overload
        volume = 10 ** (self.volume_db / 20)
        outputs = []
        for channel_out in (left, right) if left is not right else (left,):
            deemph = filter.fir_filter_fff(1, _deemphasis_taps(self.deemphasis_us))
            self._deemph_filters.append(deemph)
            p = math.exp(-2 * math.pi * DC_HIGHPASS_HZ / AUDIO_RATE)
            dc = filter.iir_filter_ffd([(1 + p) / 2, -(1 + p) / 2], [1.0, -p], False)
            gain = blocks.multiply_const_ff(volume)
            self._volume_blocks.append(gain)
            out = analog.rail_ff(-1.0, 1.0)
            tb.connect(channel_out, deemph, dc, gain, out)
            outputs.append(out)
        if len(outputs) == 1:
            outputs = outputs * 2
        self.left, self.right = outputs
        return self.left, self.right

    def _build_stereo(self, tb, mpx, mid, audio_taps):
        """Pilot -> PLL -> 38 kHz carrier -> difference signal; returns the (left, right) output blocks."""
        pilot_taps = firdes.complex_band_pass(1.0, MPX_RATE, PILOT_BAND_HZ[0], PILOT_BAND_HZ[1], PILOT_TRANS_HZ, window.WIN_HAMMING)
        pilot = filter.fir_filter_fcc(1, pilot_taps)
        pll = analog.pll_refout_cc(PILOT_LOOP_BW, 2 * math.pi * (PILOT_HZ + 200) / MPX_RATE, 2 * math.pi * (PILOT_HZ - 200) / MPX_RATE)
        squared = blocks.multiply_cc()
        # 2 * sin(2 w t): the transmitter's subcarrier amplitude is the difference signal itself, the mixer halves it
        carrier = blocks.complex_to_imag()
        carrier_gain = blocks.multiply_const_ff(2 * SUBCARRIER_SIGN)
        tb.connect(mpx, pilot, pll)
        tb.connect(pll, (squared, 0))
        tb.connect(pll, (squared, 1))
        tb.connect(squared, carrier, carrier_gain)

        # the pilot filter delays the carrier; the multiplex it is mixed with must wait as long, or the phase is off
        delay = blocks.delay(gr.sizeof_float, (len(pilot_taps) - 1) // 2)
        mixer = blocks.multiply_ff()
        side = filter.fir_filter_fff(MPX_RATE // AUDIO_RATE, audio_taps)
        tb.connect(mpx, delay)
        tb.connect(delay, mid)
        tb.connect(delay, (mixer, 0))
        tb.connect(carrier_gain, (mixer, 1))
        tb.connect(mixer, side)

        # pilot present? -> 0/1 with hysteresis -> a short fade, at the audio rate
        power = blocks.complex_to_mag_squared()
        smooth = filter.single_pole_iir_filter_ff(PILOT_POWER_ALPHA)
        tb.connect(pilot, power, smooth)
        noise_taps = firdes.band_pass(1.0, MPX_RATE, NOISE_BAND_HZ[0], NOISE_BAND_HZ[1], NOISE_TRANS_HZ, window.WIN_HAMMING)
        noise_filter = filter.fir_filter_fff(1, noise_taps)
        noise_square = blocks.multiply_ff()
        noise_smooth = filter.single_pole_iir_filter_ff(PILOT_POWER_ALPHA)
        tb.connect(mpx, noise_filter)
        tb.connect(noise_filter, (noise_square, 0))
        tb.connect(noise_filter, (noise_square, 1))
        tb.connect(noise_square, noise_smooth)
        # per Hz of bandwidth, and with a floor so that silence is 1, not 0/0
        pilot_density = blocks.multiply_const_ff(1.0 / (PILOT_BAND_HZ[1] - PILOT_BAND_HZ[0]))
        noise_density = blocks.multiply_const_ff(1.0 / (NOISE_BAND_HZ[1] - NOISE_BAND_HZ[0]))
        pilot_floor = blocks.add_const_ff(1e-12)
        noise_floor = blocks.add_const_ff(1e-12)
        ratio = blocks.divide_ff()
        tb.connect(smooth, pilot_density, pilot_floor, (ratio, 0))
        tb.connect(noise_smooth, noise_density, noise_floor, (ratio, 1))
        ratio_threshold = blocks.threshold_ff(PILOT_RATIO_OFF, PILOT_RATIO_ON, 0.0)
        floor_threshold = blocks.threshold_ff(PILOT_FLOOR_OFF, PILOT_FLOOR_ON, 0.0)
        both = blocks.multiply_ff()
        down = blocks.keep_one_in_n(gr.sizeof_float, MPX_RATE // AUDIO_RATE)
        fade = filter.single_pole_iir_filter_ff(STEREO_FADE_ALPHA)
        tb.connect(ratio, ratio_threshold, (both, 0))
        tb.connect(smooth, floor_threshold, (both, 1))
        tb.connect(both, down, fade)
        tb.connect(smooth, self.pilot_power_probe)
        tb.connect(both, self.pilot_gate_probe)

        # a transmitter without a pilot gives the whole deviation to the audio: keep its level, too
        level = blocks.add_const_ff(1.0)
        level_gain = blocks.multiply_const_ff(1.0 / PILOT_AUDIO_FRACTION - 1.0)
        fade_copy = blocks.multiply_const_ff(1.0)
        # the operator's mono switch: only the difference signal goes, the level compensation stays with the pilot
        self._side_switch = blocks.multiply_const_ff(1.0)
        side_gain = blocks.multiply_const_ff(1.0 / PILOT_AUDIO_FRACTION)
        mid_level = blocks.multiply_ff()
        side_level = blocks.multiply_ff()
        tb.connect(fade, fade_copy)
        tb.connect(fade_copy, level_gain, level)
        tb.connect(fade_copy, self._side_switch)
        tb.connect(mid, (mid_level, 0))
        tb.connect(level, (mid_level, 1))
        tb.connect(side, side_gain, (side_level, 0))
        tb.connect(self._side_switch, (side_level, 1))
        left = blocks.add_ff()
        right = blocks.sub_ff()
        tb.connect(mid_level, (left, 0))
        tb.connect(side_level, (left, 1))
        tb.connect(mid_level, (right, 0))
        tb.connect(side_level, (right, 1))
        return left, right

    # --- runtime settings (safe while the flowgraph runs: only taps and constants change)

    def set_deemphasis(self, us):
        self.deemphasis_us = us
        for f in self._deemph_filters:
            f.set_taps(_deemphasis_taps(us))

    def set_stereo_enabled(self, enabled):
        """False decodes the sum signal only, though the pilot is still watched. No-op for a decoder built with stereo=False."""
        if self._side_switch is not None:
            self._side_switch.set_k(1.0 if enabled else 0.0)

    def set_volume_db(self, volume_db):
        self.volume_db = volume_db
        for b in self._volume_blocks:
            b.set_k(10 ** (volume_db / 20))

    # --- readout (polled by the caller)

    def pilot_present(self):
        """True while the pilot is there and the difference signal is switched in (whatever the operator's mono switch says)."""
        return bool(self.stereo and self.pilot_gate_probe.level() > 0.5)

    def pilot_deviation_hz(self):
        """Peak deviation of the pilot, about 7.5 kHz on a broadcast signal; 0 without stereo decoding."""
        if not self.stereo:
            return 0.0
        return 2 * math.sqrt(max(self.pilot_power_probe.level(), 0.0)) * DEVIATION_HZ

    def channel_power_dbfs(self):
        """Power in the channel filter's output, relative to a full-scale complex signal."""
        return 10 * math.log10(max(self.if_probe.level(), 1e-12))
