"""`pluto-cli rx wfm` -- wideband FM broadcast receiver (mono or pilot-tone stereo).

The counterpart of `pluto-cli tx wfm`. Its own small flowgraph around pluto_advanced_rx.wfm.WfmDecoder (the same decoder
that is a mode of pluto-advanced-rx and Web-TRX): AdvancedRxFlowgraph demodulates at the audio rate of a voice channel, far
too little for a stereo multiplex, and carries far more than a command line receiver needs. It uses the same RxDevice
layer for the SDR source and its gain stages. See pluto_advanced_rx/wfm.py for the signal chain.
"""
import argparse
import sys
import time

from gnuradio import gr

from pluto_advanced_rx import config as rx_config
from pluto_advanced_rx import devices as rx_devices
from pluto_advanced_rx.wfm import (  # noqa: F401  (the constants stay reachable here)
    AUDIO_RATE, CHANNEL_WIDTH_RANGE_HZ, DEFAULT_CHANNEL_WIDTH_HZ, LO_OFFSET_HZ, MIN_SAMPLE_RATE_HZ, WfmDecoder, deemphasis_fir)
from pluto_tx import audio_devices

from . import runtime

DEVICES = ("pluto", "hackrf", "rtlsdr")  # the others cannot carry a 200 kHz wide signal
DEFAULT_SAMPLE_RATES = {"pluto": 2_500_000, "hackrf": 2_000_000, "rtlsdr": 2_400_000}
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


def _channel_width(text):
    value = float(text)
    lo, hi = CHANNEL_WIDTH_RANGE_HZ
    if not lo <= value <= hi:
        raise ValueError(text)
    return value


class WfmRxFlowgraph(gr.top_block):
    """`device` is an RxDevice whose source this builds, or `source` is a ready block of complex samples at
    `sample_rate` (tests). `sink` is a pair of blocks (left, right) that replaces the audio output (tests).
    `lo_offset_hz`: the source was tuned that far below the station (see wfm.LO_OFFSET_HZ)."""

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
        self.decoder = WfmDecoder(self.sample_rate, stereo=stereo, deemphasis_us=deemphasis_us, channel_width_hz=channel_width_hz,
                                  volume_db=volume_db, lo_offset_hz=lo_offset_hz)
        left, right = self.decoder.build(self, source)

        sink_blocks = sink if sink is not None else (audio_devices.open_output_device(AUDIO_RATE, audio_device),) * 2
        if sink is None:
            self.connect(left, (sink_blocks[0], 0))
            self.connect(right, (sink_blocks[0], 1))
        else:
            self.connect(left, sink_blocks[0])
            self.connect(right, sink_blocks[1])

    # --- readout (polled by the session loop)

    def stereo_active(self):
        """True while the pilot is there and the difference signal is switched in."""
        return self.decoder.pilot_present()

    def pilot_deviation_hz(self):
        """Peak deviation of the pilot, about 7.5 kHz on a broadcast signal; 0 without stereo decoding."""
        return self.decoder.pilot_deviation_hz()

    def channel_power_dbfs(self):
        """Power in the channel filter's output, relative to a full-scale complex signal."""
        return self.decoder.channel_power_dbfs()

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
    if rate < MIN_SAMPLE_RATE_HZ:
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
