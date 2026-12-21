"""`pluto-cli rx wfm` -- wideband FM broadcast receiver (mono or pilot-tone stereo), CLI only.

The counterpart of `pluto-cli tx wfm`. Its own small flowgraph instead of a mode of AdvancedRxFlowgraph: that one
demodulates at the audio rate of a voice channel, far too little for a stereo multiplex. It uses the same RxDevice
layer for the SDR source and its gain stages.

    SDR IQ -> channel low-pass + decimation -> 384 kS/s -> quadrature demod (75 kHz = 1.0)
      -> 192 kS/s multiplex (MPX)
      -> mono:   15 kHz low-pass, 48 kS/s
      -> stereo: 19 kHz pilot -> PLL -> 38 kHz carrier -> L-R (15 kHz low-pass, 48 kS/s), switched in by the pilot
      -> matrix (L = M + S, R = M - S) -> 50/75 us de-emphasis -> audio out

No RDS, no automatic noise-dependent blend: stereo is on when the pilot is there, off when it is not.
"""
import argparse
import math
import sys
import time
from fractions import Fraction

import numpy as np
from gnuradio import analog, blocks, filter, gr
from gnuradio.fft import window
from gnuradio.filter import firdes

from pluto_advanced_rx import config as rx_config
from pluto_advanced_rx import devices as rx_devices
from pluto_tx import audio_devices

from . import runtime

DEVICES = ("pluto", "hackrf", "rtlsdr")  # the others cannot carry a 200 kHz wide signal
DEFAULT_SAMPLE_RATES = {"pluto": 2_500_000, "hackrf": 2_000_000, "rtlsdr": 2_400_000}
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
EXAMPLES = """examples:
  FM broadcast, 100.0 MHz, to the default speakers (HackRF, 2 MS/s), 30 seconds:
    pluto-cli rx wfm --device hackrf --freq 100000000 --duration 30
  RTL-SDR, mono, 75 us de-emphasis (Americas), into a PipeWire loopback node:
    pluto-cli rx wfm --device rtlsdr --freq 99900000 --mono --deemphasis 75 --audio-out pluto-advanced-rx-output
  look at signal and pilot level once a second:
    pluto-cli rx wfm --device rtlsdr --freq 100000000 --status-interval 1 --json

More in pluto_cli/README.md (section "WFM"). The signal is about 260 kHz wide.
"""


def _hz(text):
    return float(text)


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


def _channel_width(text):
    value = float(text)
    lo, hi = CHANNEL_WIDTH_RANGE_HZ
    if not lo <= value <= hi:
        raise ValueError(text)
    return value


class WfmRxFlowgraph(gr.top_block):
    """`device` is an RxDevice whose source this builds, or `source` is a ready block of complex samples at
    `sample_rate` (tests). `sink` is a pair of blocks (left, right) that replaces the audio output (tests).
    `lo_offset_hz`: the source was tuned that far below the station (see LO_OFFSET_HZ)."""

    def __init__(self, device=None, source=None, sample_rate=None, stereo=True, deemphasis_us=50.0,
                 channel_width_hz=DEFAULT_CHANNEL_WIDTH_HZ, volume_db=0.0, sink=None, audio_device="", lo_offset_hz=0.0,
                 gain_mode=None, manual_gain_db=None, gain_values=None, frequency_correction_ppm=0.0):
        super().__init__("WfmRxFlowgraph")
        self.device = device
        self._closed = False
        self.stereo_requested = stereo
        if source is None:
            device.set_frequency_correction_ppm(frequency_correction_ppm)
            source = device.build_source()
            device.set_gain_mode(gain_mode or rx_config.DEFAULT_GAIN_MODE)  # no-op unless device.supports_agc_mode
            if device.supports_agc_mode:
                agc_stage = next(s for s in device.gain_stages if s.controls_agc)
                device.set_gain(agc_stage.name, rx_config.DEFAULT_MANUAL_GAIN_DB if manual_gain_db is None else manual_gain_db)
            for stage_name, value in (gain_values or {}).items():
                device.set_gain(stage_name, value)
            sample_rate = device.sample_rate_hz
        self.sample_rate = int(sample_rate)

        # --- IF: channel filter with a cheap integer decimation, then the exact rational step to 384 kS/s
        decimation = max(1, self.sample_rate // MAX_IF_RATE)
        taps = firdes.low_pass(1.0, self.sample_rate, channel_width_hz / 2 + CHANNEL_TRANSITION_HZ / 2, CHANNEL_TRANSITION_HZ,
                               window.WIN_HAMMING)
        channel = filter.fir_filter_ccf(decimation, taps)
        if lo_offset_hz:
            mixer = blocks.multiply_cc()
            oscillator = analog.sig_source_c(self.sample_rate, analog.GR_COS_WAVE, -lo_offset_hz, 1.0)
            self.connect(source, (mixer, 0))
            self.connect(oscillator, (mixer, 1))
            self.connect(mixer, channel)
        else:
            self.connect(source, channel)
        ratio = Fraction(DEMOD_RATE * decimation, self.sample_rate)
        last = channel
        if ratio != 1:
            resampler = filter.rational_resampler_ccf(
                interpolation=ratio.numerator, decimation=ratio.denominator, taps=[], fractional_bw=0.4)
            self.connect(last, resampler)
            last = resampler

        # --- level of the channel, for the status line
        if_power = blocks.complex_to_mag_squared()
        if_smooth = filter.single_pole_iir_filter_ff(5e-5)
        self.if_probe = blocks.probe_signal_f()
        self.connect(last, if_power, if_smooth, self.if_probe)

        # --- demodulate; 1.0 = full deviation
        demod = analog.quadrature_demod_cf(DEMOD_RATE / (2 * math.pi * DEVIATION_HZ))
        mpx_taps = firdes.low_pass(1.0, DEMOD_RATE, MPX_CUTOFF_HZ, MPX_TRANS_HZ, window.WIN_HAMMING)
        mpx = filter.fir_filter_fff(DEMOD_RATE // MPX_RATE, mpx_taps)
        self.connect(last, demod, mpx)

        # --- 15 kHz audio, decimated to 48 kS/s; the same filter for the sum and the (mixed down) difference signal
        audio_taps = firdes.low_pass(1.0, MPX_RATE, AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ, window.WIN_BLACKMAN)
        mid = filter.fir_filter_fff(MPX_RATE // AUDIO_RATE, audio_taps)

        self.pilot_power_probe = blocks.probe_signal_f()
        self.pilot_gate_probe = blocks.probe_signal_f()
        if stereo:
            left, right = self._build_stereo(mpx, mid, audio_taps)
        else:
            self.connect(mpx, mid)
            left = right = mid

        # --- de-emphasis, DC, volume, protection against overload
        volume = 10 ** (volume_db / 20)
        outputs = []
        for channel_out in (left, right) if left is not right else (left,):
            chain = [channel_out]
            if deemphasis_us:
                chain.append(filter.fir_filter_fff(1, deemphasis_fir(AUDIO_RATE, deemphasis_us * 1e-6)))
            p = math.exp(-2 * math.pi * DC_HIGHPASS_HZ / AUDIO_RATE)
            chain.append(filter.iir_filter_ffd([(1 + p) / 2, -(1 + p) / 2], [1.0, -p], False))
            chain += [blocks.multiply_const_ff(volume), analog.rail_ff(-1.0, 1.0)]
            self.connect(*chain)
            outputs.append(chain[-1])
        if len(outputs) == 1:
            outputs = outputs * 2

        sink_blocks = sink if sink is not None else (audio_devices.open_output_device(AUDIO_RATE, audio_device),) * 2
        if sink is None:
            self.connect(outputs[0], (sink_blocks[0], 0))
            self.connect(outputs[1], (sink_blocks[0], 1))
        else:
            self.connect(outputs[0], sink_blocks[0])
            self.connect(outputs[1], sink_blocks[1])

    def _build_stereo(self, mpx, mid, audio_taps):
        """Pilot -> PLL -> 38 kHz carrier -> difference signal; returns the (left, right) output blocks."""
        pilot_taps = firdes.complex_band_pass(1.0, MPX_RATE, PILOT_BAND_HZ[0], PILOT_BAND_HZ[1], PILOT_TRANS_HZ, window.WIN_HAMMING)
        pilot = filter.fir_filter_fcc(1, pilot_taps)
        pll = analog.pll_refout_cc(PILOT_LOOP_BW, 2 * math.pi * (PILOT_HZ + 200) / MPX_RATE, 2 * math.pi * (PILOT_HZ - 200) / MPX_RATE)
        squared = blocks.multiply_cc()
        # 2 * sin(2 w t): the transmitter's subcarrier amplitude is the difference signal itself, the mixer halves it
        carrier = blocks.complex_to_imag()
        carrier_gain = blocks.multiply_const_ff(2 * SUBCARRIER_SIGN)
        self.connect(mpx, pilot, pll)
        self.connect(pll, (squared, 0))
        self.connect(pll, (squared, 1))
        self.connect(squared, carrier, carrier_gain)

        # the pilot filter delays the carrier; the multiplex it is mixed with must wait as long, or the phase is off
        delay = blocks.delay(gr.sizeof_float, (len(pilot_taps) - 1) // 2)
        mixer = blocks.multiply_ff()
        side = filter.fir_filter_fff(MPX_RATE // AUDIO_RATE, audio_taps)
        self.connect(mpx, delay)
        self.connect(delay, mid)
        self.connect(delay, (mixer, 0))
        self.connect(carrier_gain, (mixer, 1))
        self.connect(mixer, side)

        # pilot present? -> 0/1 with hysteresis -> a short fade, at the audio rate
        power = blocks.complex_to_mag_squared()
        smooth = filter.single_pole_iir_filter_ff(PILOT_POWER_ALPHA)
        self.connect(pilot, power, smooth)
        noise_taps = firdes.band_pass(1.0, MPX_RATE, NOISE_BAND_HZ[0], NOISE_BAND_HZ[1], NOISE_TRANS_HZ, window.WIN_HAMMING)
        noise_filter = filter.fir_filter_fff(1, noise_taps)
        noise_square = blocks.multiply_ff()
        noise_smooth = filter.single_pole_iir_filter_ff(PILOT_POWER_ALPHA)
        self.connect(mpx, noise_filter)
        self.connect(noise_filter, (noise_square, 0))
        self.connect(noise_filter, (noise_square, 1))
        self.connect(noise_square, noise_smooth)
        # per Hz of bandwidth, and with a floor so that silence is 1, not 0/0
        pilot_density = blocks.multiply_const_ff(1.0 / (PILOT_BAND_HZ[1] - PILOT_BAND_HZ[0]))
        noise_density = blocks.multiply_const_ff(1.0 / (NOISE_BAND_HZ[1] - NOISE_BAND_HZ[0]))
        pilot_floor = blocks.add_const_ff(1e-12)
        noise_floor = blocks.add_const_ff(1e-12)
        ratio = blocks.divide_ff()
        self.connect(smooth, pilot_density, pilot_floor, (ratio, 0))
        self.connect(noise_smooth, noise_density, noise_floor, (ratio, 1))
        ratio_threshold = blocks.threshold_ff(PILOT_RATIO_OFF, PILOT_RATIO_ON, 0.0)
        floor_threshold = blocks.threshold_ff(PILOT_FLOOR_OFF, PILOT_FLOOR_ON, 0.0)
        both = blocks.multiply_ff()
        down = blocks.keep_one_in_n(gr.sizeof_float, MPX_RATE // AUDIO_RATE)
        fade = filter.single_pole_iir_filter_ff(STEREO_FADE_ALPHA)
        self.connect(ratio, ratio_threshold, (both, 0))
        self.connect(smooth, floor_threshold, (both, 1))
        self.connect(both, down, fade)
        self.connect(smooth, self.pilot_power_probe)
        self.connect(both, self.pilot_gate_probe)

        # a transmitter without a pilot gives the whole deviation to the audio: keep its level, too
        level = blocks.add_const_ff(1.0)
        level_gain = blocks.multiply_const_ff(1.0 / PILOT_AUDIO_FRACTION - 1.0)
        fade_copy = blocks.multiply_const_ff(1.0)
        side_gain = blocks.multiply_const_ff(1.0 / PILOT_AUDIO_FRACTION)
        mid_level = blocks.multiply_ff()
        side_level = blocks.multiply_ff()
        self.connect(fade, fade_copy)
        self.connect(fade_copy, level_gain, level)
        self.connect(mid, (mid_level, 0))
        self.connect(level, (mid_level, 1))
        self.connect(side, side_gain, (side_level, 0))
        self.connect(fade_copy, (side_level, 1))
        left = blocks.add_ff()
        right = blocks.sub_ff()
        self.connect(mid_level, (left, 0))
        self.connect(side_level, (left, 1))
        self.connect(mid_level, (right, 0))
        self.connect(side_level, (right, 1))
        return left, right

    # --- readout (polled by the session loop)

    def stereo_active(self):
        """True while the pilot is there and the difference signal is switched in."""
        return bool(self.stereo_requested and self.pilot_gate_probe.level() > 0.5)

    def pilot_deviation_hz(self):
        """Peak deviation of the pilot, about 7.5 kHz on a broadcast signal; 0 without stereo decoding."""
        if not self.stereo_requested:
            return 0.0
        return 2 * math.sqrt(max(self.pilot_power_probe.level(), 0.0)) * DEVIATION_HZ

    def channel_power_dbfs(self):
        """Power in the channel filter's output, relative to a full-scale complex signal."""
        return 10 * math.log10(max(self.if_probe.level(), 1e-12))

    def shutdown(self):
        """Stop and release the device. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        try:
            self.stop()
            self.wait()
        except Exception as e:
            print(f"WARNING: flowgraph stop() failed: {e}", file=sys.stderr)
        if self.device is not None:
            self.device.close()


def add_subparser(subparsers):
    p = subparsers.add_parser(
        "wfm", epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter,
        help="Wideband FM broadcast, mono or stereo (19 kHz pilot); pluto, hackrf or rtlsdr",
        description="Wideband FM receiver with a stereo decoder (19 kHz pilot, 38 kHz difference signal), 15 kHz "
                    "audio, 50 or 75 us de-emphasis. The signal is about 260 kHz wide. "
                    "No RDS.",
    )
    p.add_argument("--device", choices=DEVICES, default="pluto", help="RX hardware (default: pluto)")
    p.add_argument("--uri", default=None,
                   help="Device connection string (libiio URI for pluto, serial for hackrf/rtlsdr, host[:port] of an rtl_tcp server)")
    p.add_argument("--freq", type=float, required=True, help="Receive frequency in Hz (no default on purpose)")
    p.add_argument("--bandwidth", type=int, default=None,
                   help="Device sample rate in Hz, one the --device offers, at least 960000 "
                        f"(default: {', '.join(f'{d} {r}' for d, r in DEFAULT_SAMPLE_RATES.items())})")
    p.add_argument("--buffer-size", type=int, choices=rx_config.PLUTO_RX_BUFFER_SIZE_PRESETS, default=None,
                   help="Pluto only: libiio buffer size in samples")
    p.add_argument("--gain-mode", choices=rx_config.GAIN_MODES, default=None,
                   help=f"AGC mode for AGC-capable devices (default: {rx_config.DEFAULT_GAIN_MODE}); refused on the HackRF")
    p.add_argument("--gain", type=float, default=None,
                   help=f"Manual gain in dB with --gain-mode manual (default: {rx_config.DEFAULT_MANUAL_GAIN_DB:.0f}); "
                        "refused on the HackRF, which has --lna-gain, --vga-gain and --rf-amp")
    p.add_argument("--lna-gain", type=float, default=None, metavar="DB", help="HackRF: LNA gain, 0-40 dB in steps of 8")
    p.add_argument("--vga-gain", type=float, default=None, metavar="DB", help="HackRF: VGA gain, 0-62 dB in steps of 2")
    p.add_argument("--rf-amp", action="store_true",
                   help="HackRF: switch on the +14 dB amplifier (a strong signal nearby can damage it)")
    p.add_argument("--freq-correction-ppm", type=float, default=0.0, metavar="PPM",
                   help="Oscillator error of the device; positive = it runs too high")
    p.add_argument("--audio-out", default="",
                   help="Output device string, from 'pluto-cli devices list-audio-outputs' (empty = system default)")
    p.add_argument("--mono", action="store_true", help="Decode the sum signal only, without the pilot and the stereo decoder")
    p.add_argument("--deemphasis", type=int, choices=(0, 50, 75), default=50, metavar="US",
                   help="De-emphasis time constant in us: 50 (Europe, default), 75 (Americas) or 0")
    p.add_argument("--volume", type=_hz, default=0.0, metavar="DB", help="Gain on the audio output (default: 0)")
    p.add_argument("--channel-width-hz", type=_channel_width, default=DEFAULT_CHANNEL_WIDTH_HZ,
                   help=f"Flat width of the channel filter (default {DEFAULT_CHANNEL_WIDTH_HZ:.0f}, "
                        f"{CHANNEL_WIDTH_RANGE_HZ[0]:.0f}..{CHANNEL_WIDTH_RANGE_HZ[1]:.0f}); narrower rejects a neighbour "
                        "better but cuts the stereo signal's edges (the difference signal first)")
    p.add_argument("--lo-offset-hz", type=float, default=LO_OFFSET_HZ, metavar="HZ",
                   help=f"Tune the device this far below the station and mix back digitally, to keep the device's LO leakage out "
                        f"of the channel (default {LO_OFFSET_HZ:.0f}; 0 = tune to the station)")
    p.add_argument("--status-interval", type=float, default=0.0, metavar="SECONDS",
                   help="Emit a wfm_level event (channel level, pilot) this often; 0 = never (default)")
    p.add_argument("--duration", type=float, default=None, help="Seconds to run; omit to run until Ctrl-C")
    p.add_argument("--json", action="store_true", help="Emit one JSON object per line instead of plain text")
    p.set_defaults(func=run_wfm_rx)


def run_wfm_rx(args):
    from . import rx
    emitter = runtime.Emitter(args.json)
    device_cls = rx_devices.DEVICE_REGISTRY[args.device]
    lo, hi = device_cls.frequency_range_hz
    if not lo + args.lo_offset_hz <= args.freq <= hi:
        emitter.error(f"the {device_cls.display_name} receives {(lo + args.lo_offset_hz) / 1e6:g}..{hi / 1e6:g} MHz here (it is tuned "
                      f"{args.lo_offset_hz / 1e3:g} kHz below the station)")
        return 1
    rate = args.bandwidth if args.bandwidth is not None else DEFAULT_SAMPLE_RATES[args.device]
    if rate not in device_cls.sample_rate_hz_choices:
        offered = ", ".join(str(r) for r in device_cls.sample_rate_hz_choices)
        emitter.error(f"--bandwidth {rate} is not available on --device {args.device} (offered: {offered})")
        return 1
    if rate < 960_000:
        emitter.error(f"--bandwidth {rate} is too little for a 200 kHz wide stereo signal (at least 960000)")
        return 1
    if args.status_interval < 0 or args.duration is not None and args.duration < 0:
        emitter.error("--status-interval and --duration cannot be negative")
        return 1
    try:
        gain_values = rx._stage_gains(args, device_cls)
    except ValueError as e:
        emitter.error(str(e))
        return 1
    connection = runtime.resolve_connection(device_cls, args.uri)
    runtime.probe_or_exit(device_cls, connection, emitter)
    lo_offset = args.lo_offset_hz

    def build():
        device = rx_devices.build_device(
            args.device, connection=connection, frequency_hz=args.freq - lo_offset, sample_rate_hz=rate,
            bandwidth_hz=None, buffer_size=args.buffer_size)
        return WfmRxFlowgraph(
            device=device, stereo=not args.mono, deemphasis_us=args.deemphasis,
            channel_width_hz=args.channel_width_hz, volume_db=args.volume, audio_device=args.audio_out, lo_offset_hz=lo_offset,
            gain_mode=args.gain_mode, manual_gain_db=args.gain, gain_values=gain_values,
            frequency_correction_ppm=args.freq_correction_ppm)

    tb = runtime.build_or_exit(build, device_cls, connection, emitter)
    runtime.install_safety_handlers(tb, emitter)
    emitter.emit("wfm_listen", device=args.device, freq_hz=args.freq, sample_rate_hz=rate, stereo=not args.mono,
                 deemphasis_us=args.deemphasis, channel_width_hz=args.channel_width_hz, lo_offset_hz=lo_offset)
    return run_session(tb, args, emitter)


def run_session(tb, args, emitter):
    """tb.start() -> a plain tick loop reporting stereo on/off and, if asked, the levels -> tb.shutdown(), always."""
    tb.start()
    emitter.emit("started")
    start = time.monotonic()
    next_status = start + args.status_interval if args.status_interval else None
    stereo = None
    try:
        while True:
            now = time.monotonic()
            if args.duration is not None and now - start >= args.duration:
                break
            time.sleep(0.1)
            if tb.stereo_requested and now - start >= 0.5:  # the probes need a moment to say anything
                active = tb.stereo_active()
                if active != stereo:
                    stereo = active
                    emitter.emit("wfm_stereo", stereo=active, pilot_khz=round(tb.pilot_deviation_hz() / 1000, 2))
            if next_status is not None and now >= next_status:
                next_status = now + args.status_interval
                emitter.emit("wfm_level", channel_dbfs=round(tb.channel_power_dbfs(), 1),
                             pilot_khz=round(tb.pilot_deviation_hz() / 1000, 2), stereo=bool(stereo))
    except KeyboardInterrupt:
        pass
    finally:
        tb.shutdown()
        emitter.emit("shutdown")
    return 0
