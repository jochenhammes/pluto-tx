"""`pluto-cli tx wfm` -- wideband FM (mono or pilot-tone stereo), CLI only.

Its own small flowgraph instead of a mode of PlutoTxFlowgraph: that one runs its
audio at 48 kHz, too little for a stereo multiplex. It uses the same TxDevice
layer for power stages and going dark.

    L/R 48 kHz -> 192 kHz -> pre-emphasis -> clipper -> 15 kHz low-pass (twice, limiter between)
      -> MPX = 0.9 * ((L+R)/2 + (L-R)/2 * sin 38k) + 0.1 * sin 19k
      -> 2 or 2.304 MS/s -> FM (peak deviation 75 kHz) -> PTT gate -> device
"""
import argparse
import math
import os
import select
import sys
import threading
import time

import numpy as np
from gnuradio import analog, blocks, filter, gr
from gnuradio.filter import firdes

from pluto_tx import audio_devices
from pluto_tx import config as tx_config
from pluto_tx import devices as tx_devices
from pluto_tx import emphasis

from . import runtime

DEVICES = ("pluto", "hackrf")  # the others cannot carry a 200 kHz wide signal
AUDIO_RATE = 48_000
MPX_RATE = 192_000
# device sample rate: the HackRF takes whole MHz only, the Pluto needs at least 2.083 MS/s
QUAD_RATES = {"hackrf": 2_000_000, "pluto": 12 * MPX_RATE}
PLUTO_RF_BANDWIDTH_HZ = 400_000
AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ = 16_500, 3_000  # flat to 15 kHz, gone before the 19 kHz pilot
CLIP_LEVEL = 0.9
PILOT_LEVEL = 0.1
PILOT_HZ = 19_000
DEFAULT_DEVIATION_HZ = 75_000.0
DEVIATION_RANGE_HZ = (5_000.0, 100_000.0)
TX_AMPLITUDE = 0.8
STDIN_DRAIN_S = 0.5  # filter delays and the device's own queue
EXAMPLES = """examples:
  any audio file, decoded and resampled by ffmpeg, sent once:
    ffmpeg -v error -i take.mp3 -f s16le -ac 2 -ar 48000 - |
      pluto-cli tx wfm --device hackrf --freq 433000000 --power 10 --source stdin --yes
  a WAV file, looped until Ctrl-C (absolute path):
    pluto-cli tx wfm --device hackrf --freq 433000000 --source file --wav-file "$PWD/take.wav" --duration 0
  test tones:
    pluto-cli tx wfm --device hackrf --freq 433000000 --source tone --duration 5

More in pluto_cli/README.md (section "WFM"). The signal is about 260 kHz wide; no frequency check is made.
"""


STDIN_FRAME_BYTES = 4  # s16le, left + right


class PcmStdinSource(gr.sync_block):
    """Raw s16le stereo PCM from a file descriptor as two float streams. After the end of the input it keeps
    delivering silence and sets `ended`, so that what is still queued reaches the air before unkeying."""

    def __init__(self, fd, head=b""):
        gr.sync_block.__init__(self, "pcm_stdin", None, [np.float32, np.float32])
        self.fd = fd
        self._buffer = bytearray(head)
        self.ended = threading.Event()
        self.frames = 0  # audio frames delivered; final once `ended` is set
        self._eof = False

    def work(self, input_items, output_items):
        left, right = output_items
        wanted = len(left)
        if not self._eof and len(self._buffer) < STDIN_FRAME_BYTES:
            # the timeout keeps the flowgraph stoppable while the producer is silent
            if not select.select([self.fd], [], [], 0.1)[0]:
                return 0
            data = os.read(self.fd, wanted * STDIN_FRAME_BYTES)
            self._eof = not data
            self._buffer += data
        frames = min(wanted, len(self._buffer) // STDIN_FRAME_BYTES)
        if frames:
            pcm = np.frombuffer(bytes(self._buffer[:frames * STDIN_FRAME_BYTES]), "<i2") / 32768.0
            left[:frames] = pcm[0::2]
            right[:frames] = pcm[1::2]
            del self._buffer[:frames * STDIN_FRAME_BYTES]
            self.frames += frames
            return frames
        if not self._eof:
            return 0
        self.ended.set()
        left[:] = 0
        right[:] = 0
        return wanted


class WfmTxFlowgraph(gr.top_block):
    """source is ("tone", left_hz, right_hz, level), ("file", wav_path), ("device", alsa_name) or
    ("stdin", fd, bytes_already_read).
    A tone frequency of 0 is silence on that channel. `device` is a TxDevice, already prepared;
    `sink` replaces its sink block (tests)."""

    def __init__(self, source, stereo=True, preemphasis_us=50.0, deviation_hz=DEFAULT_DEVIATION_HZ,
                 audio_gain_db=0.0, device=None, sink=None, quad_rate=QUAD_RATES["pluto"]):
        super().__init__("WfmTxFlowgraph")
        self.device = device
        self.quad_rate = quad_rate
        self._keyed = False
        self._closed = False

        left, right = self._build_source(source)
        gain = 10 ** (audio_gain_db / 20)
        left = self._build_channel(left, gain, preemphasis_us)
        right = self._build_channel(right, gain, preemphasis_us)

        mid = blocks.add_ff()
        self.connect(left, (mid, 0))
        self.connect(right, (mid, 1))
        half_mid = blocks.multiply_const_ff(0.5)
        self.connect(mid, half_mid)
        mpx = blocks.add_ff()
        self.connect(half_mid, (mpx, 0))
        if stereo:
            side = blocks.sub_ff()
            self.connect(left, (side, 0))
            self.connect(right, (side, 1))
            half_side = blocks.multiply_const_ff(0.5)
            # one table of 192 samples = 19 whole pilot periods: pilot and subcarrier stay locked
            n = np.arange(MPX_RATE // 1000)
            phase = 2 * np.pi * PILOT_HZ * n / MPX_RATE
            subcarrier = blocks.vector_source_f(np.sin(2 * phase).tolist(), True)
            pilot = blocks.vector_source_f((PILOT_LEVEL / (1 - PILOT_LEVEL) * np.sin(phase)).tolist(), True)
            modulated = blocks.multiply_ff()
            self.connect(side, half_side, (modulated, 0))
            self.connect(subcarrier, (modulated, 1))
            self.connect(modulated, (mpx, 1))
            self.connect(pilot, (mpx, 2))
            mpx_gain = blocks.multiply_const_ff(1 - PILOT_LEVEL)
        else:
            mpx_gain = blocks.multiply_const_ff(1.0)
        self.mpx = mpx_gain
        self.connect(mpx, mpx_gain)

        g = math.gcd(quad_rate, MPX_RATE)
        up, down = quad_rate // g, MPX_RATE // g
        resampler = filter.rational_resampler_fff(
            interpolation=up, decimation=down,
            taps=firdes.low_pass(up, MPX_RATE * up, 80_000, 40_000),
        )
        modulator = analog.frequency_modulator_fc(2 * math.pi * deviation_hz / quad_rate)
        self.gate = blocks.multiply_const_cc(0.0)  # closed until key_ptt()
        self.connect(mpx_gain, resampler, modulator, self.gate)
        self._sink = sink if sink is not None else device.build_sink()
        self.connect(self.gate, self._sink)

    def _build_source(self, source):
        kind = source[0]
        if kind == "tone":
            _, left_hz, right_hz, level = source
            return tuple(
                analog.sig_source_f(AUDIO_RATE, analog.GR_SIN_WAVE, hz, level if hz else 0.0)
                for hz in (left_hz, right_hz)
            )
        if kind == "stdin":
            self.stdin = PcmStdinSource(source[1], source[2])
            return (self.stdin, 0), (self.stdin, 1)
        if kind == "device":
            src = audio_devices.open_input_device(AUDIO_RATE, source[1])
            return (src, 0), (src, 1)
        src = blocks.wavfile_source(source[1], True)
        channels, rate = src.channels(), int(src.sample_rate())
        outputs = [(src, 0), (src, 1 if channels > 1 else 0)]
        for ch in range(2, channels):  # only front left/right of a surround file are used
            self.connect((src, ch), blocks.null_sink(gr.sizeof_float))
        if rate != AUDIO_RATE:
            g = math.gcd(AUDIO_RATE, rate)
            for i, out in enumerate(outputs):
                resampler = filter.rational_resampler_fff(
                    interpolation=AUDIO_RATE // g, decimation=rate // g, taps=[], fractional_bw=0.4)
                self.connect(out, resampler)
                outputs[i] = resampler
        return tuple(outputs)

    def _build_channel(self, source, gain, preemphasis_us):
        up = MPX_RATE // AUDIO_RATE
        interpolator = filter.rational_resampler_fff(
            interpolation=up, decimation=1,
            taps=firdes.low_pass(up, MPX_RATE, AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ),
        )
        chain = [source, blocks.multiply_const_ff(gain), interpolator]
        if preemphasis_us:
            taps = emphasis.preemphasis_taps(MPX_RATE, preemphasis_us * 1e-6, 80_000)
            chain.append(filter.iir_filter_ffd(*taps, False))
        taps = firdes.low_pass(1.0, MPX_RATE, AUDIO_CUTOFF_HZ, AUDIO_TRANS_HZ)
        # clipped peaks overshoot in the low-pass by up to 25 %; a second, barely touched stage catches that
        lowpass = filter.fir_filter_fff(1, taps)
        chain += [analog.rail_ff(-CLIP_LEVEL, CLIP_LEVEL), filter.fir_filter_fff(1, taps),
                  analog.rail_ff(-1.0, 1.0), lowpass]
        self.connect(*chain)
        return lowpass

    def stdin_on_its_way(self):
        """True once the end of the stdin audio has passed the PTT gate. The buffers ahead of the gate hold well
        over a second, so the end of the input says little about what has been sent."""
        return self.stdin.ended.is_set() and self.gate.nitems_read(0) >= self.stdin.frames * self.quad_rate // AUDIO_RATE

    def key_ptt(self, power):
        stage = self.device.primary_stage
        self.device.pre_key()
        self._keyed = True
        self.gate.set_k(TX_AMPLITUDE + 0j)
        self.device.set_power(stage.name, power)

    def unkey_ptt(self):
        stage = self.device.primary_stage
        self.gate.set_k(0.0 + 0j)
        self.device.set_power(stage.name, stage.off_value)
        self.device.post_unkey()
        self._keyed = False

    def shutdown_safe(self):
        """Unkey, stop and go dark. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        try:
            if self._keyed:
                self.unkey_ptt()
            self.stop()
            self.wait()
        finally:
            self.device.force_safe_state()
            self.device.close()


def _deviation(text):
    value = float(text)
    lo, hi = DEVIATION_RANGE_HZ
    if not lo <= value <= hi:
        raise ValueError(text)
    return value


def add_subparser(subparsers):
    p = subparsers.add_parser(
        "wfm", epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter, help="Wideband FM, mono or stereo (19 kHz pilot); pluto or hackrf",
        description="Wideband FM transmitter with a stereo multiplex (19 kHz pilot, 38 kHz difference signal), "
                    "15 kHz audio. The signal is about 260 kHz wide: on amateur bands, 70 cm and above only, "
                    "within your licence's bandwidth limit, and no broadcasting of music.",
    )
    p.add_argument("--device", choices=DEVICES, default="pluto", help="TX hardware (default: pluto)")
    p.add_argument("--uri", default=None, help="libiio URI (pluto) or serial (hackrf)")
    p.add_argument("--freq", type=float, required=True, help="Carrier frequency in Hz (no default on purpose)")
    p.add_argument("--freq-correction-ppm", type=float, default=0.0, metavar="PPM",
                   help="Oscillator error of the device; positive = it transmits too high")
    p.add_argument("--power-ceiling", type=float, default=None,
                   help="Upper limit for --power in dB (default: the device's safe default)")
    p.add_argument("--power", type=float, default=None,
                   help="TX power: pluto = attenuation (negative dB), hackrf = IF gain 0..47 dB; the 14 dB "
                        "HackRF amplifier stays off (default: the ceiling)")
    p.add_argument("--source", choices=("device", "file", "stdin", "tone"), default="device",
                   help="Audio from a capture device, a WAV file (looped), raw PCM on stdin (16 bit "
                        "little-endian, 48 kHz, stereo; needs --yes) or test tones (default: device)")
    p.add_argument("--audio-device", default="",
                   help="Capture device for --source device, e.g. 'monitor:...' (empty = system default)")
    p.add_argument("--wav-file", default=None, help="WAV file for --source file (mono or stereo)")
    p.add_argument("--tone-left", type=float, default=1000.0, metavar="HZ", help="Left test tone, 0 = silent (default: 1000)")
    p.add_argument("--tone-right", type=float, default=400.0, metavar="HZ", help="Right test tone, 0 = silent (default: 400)")
    p.add_argument("--tone-level", type=float, default=0.5, help="Test tone amplitude 0..1 (default: 0.5)")
    p.add_argument("--audio-gain", type=float, default=0.0, metavar="DB",
                   help="Gain ahead of pre-emphasis and clipper (default: 0)")
    p.add_argument("--mono", action="store_true", help="Send (L+R)/2 without pilot")
    p.add_argument("--preemphasis", type=int, choices=(0, 50, 75), default=50, metavar="US",
                   help="Pre-emphasis time constant in us: 50 (Europe, default), 75 (Americas) or 0")
    p.add_argument("--deviation-hz", type=_deviation, default=DEFAULT_DEVIATION_HZ,
                   help=f"Peak deviation (default {DEFAULT_DEVIATION_HZ:.0f}, "
                        f"{DEVIATION_RANGE_HZ[0]:.0f}..{DEVIATION_RANGE_HZ[1]:.0f})")
    p.add_argument("--duration", type=float, default=None,
                   help="Seconds to stay keyed; 0 = no limit (default: 3; with --source stdin: until the input ends)")
    p.add_argument("--yes", action="store_true", help='Skip the "Type YES to key up" confirmation prompt')
    p.add_argument("--json", action="store_true", help="Emit one JSON object per line instead of plain text")
    p.set_defaults(func=run_wfm)


def run_wfm(args):
    emitter = runtime.Emitter(args.json)
    stereo = not args.mono
    duration = args.duration
    if duration is None:
        duration = 0 if args.source == "stdin" else 3.0
    if args.source == "stdin":
        if not args.yes:
            emitter.error("--source stdin needs --yes (stdin carries the audio, not the confirmation)")
            return 1
        if sys.stdin.isatty():
            emitter.error("--source stdin: pipe raw PCM into the command, see --help")
            return 1
    if args.source == "file":
        if not args.wav_file or not os.path.isfile(args.wav_file):
            emitter.error("--source file needs --wav-file with an existing WAV file (use an absolute path: "
                          "the pluto-cli launcher changes the working directory)")
            return 1
        source = ("file", args.wav_file)
    elif args.source == "tone":
        source = ("tone", args.tone_left, args.tone_right, args.tone_level)
    else:
        source = ("device", args.audio_device)

    device_cls = tx_devices.DEVICE_REGISTRY[args.device]
    lo, hi = device_cls.frequency_range_hz
    if not lo <= args.freq <= hi:
        emitter.error(f"the {device_cls.display_name} tunes {lo / 1e6:g}..{hi / 1e6:g} MHz")
        return 1
    connection = runtime.resolve_connection(device_cls, args.uri)
    runtime.probe_or_exit(device_cls, connection, emitter)

    if args.source == "stdin":
        # wait for the first audio before touching the transmitter: a decoder may take a while to start
        fd = sys.stdin.fileno()
        first = os.read(fd, 65536)
        if not first:
            emitter.error("no audio on stdin")
            return 1
        source = ("stdin", fd, first)

    def build():
        device = tx_devices.build_device(
            args.device, connection=connection, frequency_hz=args.freq, sample_rate_hz=QUAD_RATES[args.device],
            bandwidth_hz=PLUTO_RF_BANDWIDTH_HZ if args.device == "pluto" else None)
        device.set_frequency_correction_ppm(args.freq_correction_ppm)
        device.prepare_for_start()
        try:
            return WfmTxFlowgraph(source, stereo, args.preemphasis, args.deviation_hz, args.audio_gain,
                                  device=device, quad_rate=QUAD_RATES[args.device])
        except BaseException:
            device.force_safe_state()
            raise

    tb = runtime.build_or_exit(build, device_cls, connection, emitter)
    runtime.install_safety_handlers(tb, emitter)
    try:
        stage = tb.device.primary_stage
        ceiling = device_cls.default_power_ceiling if args.power_ceiling is None else args.power_ceiling
        power = ceiling if args.power is None else args.power
        power = max(stage.min_value, min(stage.max_value, ceiling, power))
        emitter.emit("wfm_config", device=args.device, freq_hz=args.freq, stereo=stereo,
                     deviation_hz=args.deviation_hz, preemphasis_us=args.preemphasis, power_db=power)
        runtime.confirm_or_exit(args.yes, emitter)
        tb.start()
        tb.key_ptt(power)
        emitter.emit("keyed", mode="wfm")
        # some of the queued samples are dropped at the end (HackRF), so stay keyed that much longer
        if args.source == "stdin":
            stop_at = time.monotonic() + duration if duration else None
            while not tb.stdin_on_its_way() and (stop_at is None or time.monotonic() < stop_at):
                time.sleep(0.05)
            time.sleep(STDIN_DRAIN_S + tb.device.tx_end_loss_s)
        elif duration > 0:
            time.sleep(duration + tb.device.tx_end_loss_s)
        else:
            while True:
                time.sleep(1.0)
        tb.unkey_ptt()
        emitter.emit("unkeyed", mode="wfm")
    finally:
        tb.shutdown_safe()
        emitter.emit("shutdown")
    return 0
