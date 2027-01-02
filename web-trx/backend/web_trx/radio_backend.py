"""GnuRadioBackend -- the real SessionBackend, wiring pluto-tx's
PlutoTxFlowgraph/AdvancedRxFlowgraph/FftProbe into the WebSocket session.

Deliberately thin, following pluto_cli (pluto_cli/runtime.py, rx.py, tx.py):
probe the connection with a bounded timeout, build the flowgraph, start it,
and translate the flowgraph's callbacks into session events. Everything
that blocks (probing, flowgraph construction, start/stop, key/unkey) runs
via asyncio.to_thread; callbacks from GNU Radio's scheduler threads are
handed back to the event loop with run_coroutine_threadsafe.

Scope of this first cut (see docs/PROJECT_PLAN.md section 9):
- RX: FM/SSB/LSB/M17/RADE demodulation, POCSAG and RTTY decoding (parallel
  digimode branch), waterfall rows from the flowgraph's own FftProbe,
  demodulated audio tapped off the flowgraph into the browser.
- TX: FM/SSB/LSB/M17/RADE from the browser microphone (the flowgraph's local
  mic source is swapped for a jitter-buffered WebSocket source, see
  tx_audio.py); POCSAG, RTTY and Waterfall Writer as one-shot text modes. A watchdog unkeys voice modes when the browser
  stops sending audio or the time-out timer expires. FT8: PTT arms a series of
  slot-timed transmissions (ft8_series.py).
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import clock, ft8_series, js8_series, pluto_path, station
from .session import AudioFrame, SessionBackend, SessionError, SpectrumFrame
from .tx_audio import JitterBuffer

pluto_path.ensure_importable()

from gnuradio import analog, blocks, gr
from gnuradio import filter as gr_filter
from pluto_advanced_rx import config as rx_config
from pluto_advanced_rx import devices as rx_devices
from pluto_advanced_rx.adsb_state import AdsbState
from pluto_advanced_rx.adsl_state import AdslState
from pluto_advanced_rx.aprs_state import AprsState
from pluto_advanced_rx.flowgraph import C4FM_AVAILABLE as RX_C4FM_AVAILABLE
from pluto_advanced_rx.flowgraph import DMR_AVAILABLE as RX_DMR_AVAILABLE
from pluto_advanced_rx.flowgraph import DSTAR_AVAILABLE as RX_DSTAR_AVAILABLE
from pluto_advanced_rx.flowgraph import M17_AVAILABLE as RX_M17_AVAILABLE
from pluto_advanced_rx.flowgraph import MESHCORE_AVAILABLE as RX_MESHCORE_AVAILABLE
from pluto_advanced_rx.flowgraph import RADE_AVAILABLE as RX_RADE_AVAILABLE
from pluto_advanced_rx.flowgraph import AdvancedRxFlowgraph
from pluto_advanced_rx.ft8_decoder import available_backends as ft8_rx_backends
from pluto_advanced_rx.ft8_decoder import sender_call as ft8_sender_call
from pluto_advanced_rx.js8_assembly import Js8Assembler
from pluto_advanced_rx.js8_decoder import available_backends as js8_rx_backends
from pluto_advanced_rx.jtty_state import JttyState
from pluto_advanced_rx.meshcore_state import MeshcoreState
from pluto_advanced_rx.pocsag_state import PocsagState
from pluto_tx import adsl_codec, aprs_codec, dmr_codec, jtty_codec
from pluto_tx import config as tx_config
from pluto_tx import dcs as tx_dcs
from pluto_tx import devices as tx_devices
from pluto_tx import ft8 as tx_ft8
from pluto_tx import js8 as tx_js8
from pluto_tx import js8_message as tx_js8_message
from pluto_tx.config import normalize_uri
from pluto_tx.flowgraph import C4FM_AVAILABLE as TX_C4FM_AVAILABLE
from pluto_tx.flowgraph import DMR_AVAILABLE as TX_DMR_AVAILABLE
from pluto_tx.flowgraph import DSTAR_AVAILABLE as TX_DSTAR_AVAILABLE
from pluto_tx.flowgraph import FT8_AVAILABLE as TX_FT8_AVAILABLE
from pluto_tx.flowgraph import M17_AVAILABLE as TX_M17_AVAILABLE
from pluto_tx.flowgraph import MESHCORE_AVAILABLE as TX_MESHCORE_AVAILABLE
from pluto_tx.flowgraph import RADE_AVAILABLE as TX_RADE_AVAILABLE
from pluto_tx.flowgraph import PlutoTxFlowgraph

# The JS8 codec is pure Python in pluto_tx; it counts as available when it still reproduces JS8Call's tones
# for a reference frame (a broken js8_tables.py must not send frames nobody can decode).
JS8_AVAILABLE = tx_js8.codec_self_test()

try:  # needs the `cryptography` package; MeshCore is simply not offered without it
    from pluto_tx import meshcore_codec, meshcore_identity
except ImportError:
    meshcore_codec = meshcore_identity = None

from . import esp32, half_duplex  # need pluto_tx on the path, see above

logger = logging.getLogger("web_trx.radio_backend")

SPECTRUM_POLL_HZ = 15.0
# The probe starts its next row with the first block after its period, so it makes fewer than asked for; the server
# thins to what each browser's data level wants (25 rows/s in "full").
SPECTRUM_COMPUTE_HZ = 40.0
DMR_HALF_HZ = rx_config.DMR_CHANNEL_HZ / 2
DMR_LOG_LEN = 200           # received calls, names, texts and positions kept for browsers joining later
DMR_STATUS_S = 1.0
DMR_SILENCE_HANG_S = 0.5    # the audio stops this long after the last voice call ended
DV_MODES = ("dstar", "c4fm")  # digital voice with one call on the channel; DMR with its two slots has its own events
DV_HALF_HZ = 6250.0
RIG_FOLLOW_PERIOD_S = 0.5
PROBE_TIMEOUT_S = 5.0
SCAN_TIMEOUT_S = 5.0

# Browser audio: the flowgraph's 48 kHz demod output, decimated by 3.
AUDIO_DECIMATION = 3
AUDIO_RATE_HZ = rx_config.AUDIO_RATE // AUDIO_DECIMATION
AUDIO_CHUNK_SAMPLES = AUDIO_RATE_HZ // 50  # 20 ms: one Opus packet of the browser connection, little delay
WFM_AUDIO_RATE_HZ = rx_config.AUDIO_RATE  # music: the flowgraph's own 48 kS/s, left and right, no decimation
WFM_AUDIO_CHUNK_SAMPLES = WFM_AUDIO_RATE_HZ // 50
WFM_STATUS_S = 1.0

RX_DEMOD_MODES = {
    "fm": AdvancedRxFlowgraph.MODE_FM,
    "ssb": AdvancedRxFlowgraph.MODE_SSB,
    "lsb": AdvancedRxFlowgraph.MODE_LSB,
    "m17": AdvancedRxFlowgraph.MODE_M17,
    "dmr": AdvancedRxFlowgraph.MODE_DMR,
    "dstar": AdvancedRxFlowgraph.MODE_DSTAR,
    "c4fm": AdvancedRxFlowgraph.MODE_C4FM,
    "rade": AdvancedRxFlowgraph.MODE_RADE,
    "wfm": AdvancedRxFlowgraph.MODE_WFM,  # broadcast FM: stereo, 48 kS/s to the browser, its own tuning (flowgraph.lo_offset_hz)
    # Digimodes run as a parallel branch next to a demodulator (one at a
    # time, fixed at construction -- pluto_cli/rx.py): POCSAG next to FM,
    # RTTY next to USB so the tones are audible too.
    "pocsag": AdvancedRxFlowgraph.MODE_FM,
    "rtty": AdvancedRxFlowgraph.MODE_SSB,
    "psk31": AdvancedRxFlowgraph.MODE_SSB,
    "ft8": AdvancedRxFlowgraph.MODE_SSB,
    "js8": AdvancedRxFlowgraph.MODE_SSB,
    "jtty": AdvancedRxFlowgraph.MODE_SSB,
    "adsl": AdvancedRxFlowgraph.MODE_FM,  # data only: its audio is never sent anywhere
    "adsb": AdvancedRxFlowgraph.MODE_FM,  # likewise
    "aprs": AdvancedRxFlowgraph.MODE_FM,  # unlike those two audible, like plain FM
    "meshcore": AdvancedRxFlowgraph.MODE_FM,  # data only; LoRa chirps are nothing to listen to
}
RX_DIGIMODES = {"pocsag": "pocsag", "rtty": "rtty", "psk31": "psk31", "ft8": "ft8", "js8": "js8", "jtty": "jtty", "adsl": "adsl", "adsb": "adsb", "aprs": "aprs", "meshcore": "meshcore"}
# Where Web-TRX starts a receiver below the device's own default, until the operator picks a rate. A HackRF at its
# 4 MS/s took 5-8 % of the samples from a Pluto receiver running next to it (second receiver, 8 cores); at 2 MS/s
# under 1 %.
WEB_DEFAULT_RX_RATE_HZ = {"hackrf": 2_000_000}
ADSL_STATUS_S = 1.0
JTTY_UPDATE_S = 0.5  # a frame takes 1.9 s; the text should show soon after it arrived
MESHCORE_UPDATE_S = 1.0
MESHCORE_RTL_GAIN_DB = 40.0  # the RTL-SDR's 20 dB default is too low for this, as for ADS-L and ADS-B
MESHCORE_CHANNELS_FILE = "meshcore_channels.json"  # next to the settings, 0600: holds channel keys
MESHCORE_CHANNEL_NAME_MAX = 32
APRS_UPDATE_S = 1.0
APRS_ACK_REPEAT_S = 30.0  # digipeated copies of one message arrive within seconds; a later retry deserves a new ack
ADSB_UPDATE_S = 1.0  # hundreds of messages a second reach the state; the browser gets one update per second
ADSB_HALF_BAND_HZ = 1_000_000.0
ADSL_CHANNEL_HALF_HZ = 100_000.0


def rx_bands() -> dict[str, list[float]]:
    """Receive band per RX mode as [low, high] offsets (Hz) from the tuned frequency, for the
    waterfall marker -- computed like pluto-advanced-rx's own demod-band shading
    (pluto_advanced_rx/gui.py _sync_waterfall()). Web-TRX never changes the filter widths, so
    the configured defaults are the real widths. FT8 has its own marker (the audio band)."""
    fm_half = rx_config.FM_DEMOD_WIDTH_DEFAULT_HZ / 2
    ssb_lo = rx_config.SSB_AUDIO_BAND_HZ[0]
    ssb_hi = ssb_lo + rx_config.SSB_DEMOD_WIDTH_DEFAULT_HZ
    m17_half = rx_config.M17_DEVIATION_HZ + rx_config.M17_SYMBOL_RATE
    return {
        "fm": [-fm_half, fm_half], "pocsag": [-fm_half, fm_half], "aprs": [-fm_half, fm_half],
        "ssb": [ssb_lo, ssb_hi], "rtty": [ssb_lo, ssb_hi], "psk31": [ssb_lo, ssb_hi], "jtty": [ssb_lo, ssb_hi],
        "lsb": [-ssb_hi, -ssb_lo],
        "rade": [rx_config.RADE_OFDM_LOW_HZ, rx_config.RADE_OFDM_HIGH_HZ],
        "m17": [-m17_half, m17_half],
        "dmr": [-DMR_HALF_HZ, DMR_HALF_HZ],
        "dstar": [-DV_HALF_HZ, DV_HALF_HZ], "c4fm": [-DV_HALF_HZ, DV_HALF_HZ],
        "wfm": [-rx_config.WFM_BAND_HALF_WIDTH_HZ, rx_config.WFM_BAND_HALF_WIDTH_HZ],
        "adsl": [min(rx_config.ADSL_CHANNELS_HZ) - rx_config.ADSL_LO_HZ - ADSL_CHANNEL_HALF_HZ,
                 max(rx_config.ADSL_CHANNELS_HZ) - rx_config.ADSL_LO_HZ + ADSL_CHANNEL_HALF_HZ],
        "adsb": [-ADSB_HALF_BAND_HZ, ADSB_HALF_BAND_HZ],
        # The narrowest preset: rx_bands() knows modes, not their parameters.
        "meshcore": [-rx_config.MESHCORE_PRESETS[0].bandwidth_hz / 2, rx_config.MESHCORE_PRESETS[0].bandwidth_hz / 2],
    }
SIDEBAND_RX_MODES = ("ssb", "lsb", "rtty", "psk31", "ft8", "js8", "jtty")  # squelch probe after the SSB filter
FT8_STATUS_S = 15.0  # ft8_status at least once per slot, and on every change
JS8_STATUS_S = 15.0
RTTY_FLUSH_S = 0.2
# Squelch (pluto-tx's RX flowgraph has none): average power of the
# channel-filtered IF signal, gates the audio sent to the browser.
# Decoders (POCSAG/RTTY/M17/RADE) tap earlier and are never gated.
SQUELCH_OFF_DB = -120.0  # at or below: squelch off (the slider's left end)
SQUELCH_HYSTERESIS_DB = 3.0
SQUELCH_HANG_S = 0.4
SQUELCH_POLL_S = 0.05
LEVEL_REPORT_S = 0.2
LEVEL_PROBE_ALPHA = 1e-3  # ~20 ms averaging at the 50 kHz IF rate  # received RTTY characters are sent in batches, not one WS message each
RADE_STATUS_S = 2.0
TX_MODES = {
    "fm": PlutoTxFlowgraph.MODE_FM,
    "ssb": PlutoTxFlowgraph.MODE_SSB,
    "lsb": PlutoTxFlowgraph.MODE_LSB,
    "m17": PlutoTxFlowgraph.MODE_M17,
    "dmr": PlutoTxFlowgraph.MODE_DMR,
    "dstar": PlutoTxFlowgraph.MODE_DSTAR,
    "c4fm": PlutoTxFlowgraph.MODE_C4FM,
    "rade": PlutoTxFlowgraph.MODE_RADE,
    "pocsag": PlutoTxFlowgraph.MODE_POCSAG,
    "rtty": PlutoTxFlowgraph.MODE_RTTY,
    "psk31": PlutoTxFlowgraph.MODE_PSK31,
    "digitext": PlutoTxFlowgraph.MODE_DIGITEXT,
    "ft8": PlutoTxFlowgraph.MODE_FT8,
    "js8": PlutoTxFlowgraph.MODE_JS8,
    "jtty": PlutoTxFlowgraph.MODE_JTTY,
    "aprs": PlutoTxFlowgraph.MODE_APRS,
    "meshcore": PlutoTxFlowgraph.MODE_MESHCORE,
}
# One-shot modes render their whole transmission at key time and unkey on
# their own (pluto_cli.runtime.run_tx_session); all others take the
# browser microphone while PTT is held. FT8 is one too, keyed by its series.
ONE_SHOT_TX_MODES = ("pocsag", "rtty", "psk31", "digitext", "ft8", "js8", "jtty", "aprs", "meshcore")
ONE_SHOT_TAIL_S = 0.3

# TX audio processing (FM/SSB/LSB; M17 bypasses this chain in pluto-tx).
# FM deviation/pre-emphasis/CTCSS are FM *mode* parameters instead
# (web_trx/modes.py), so they show up in the TX log with each over.
# name -> (default, PlutoTxFlowgraph setter, min, max). Defaults and ranges
# mirror pluto-tx's own GUI (pluto_tx/gui.py) and config.py.
TX_SETTINGS = {
    "nf_gain": (tx_config.DEFAULT_NF_GAIN, "set_nf_gain", 0.0, 3.0),
    "gate_enabled": (True, "set_gate_enabled", None, None),
    "gate_threshold_db": (tx_config.GATE_THRESHOLD_DB, "set_gate_threshold", -80.0, -20.0),
    "compressor_enabled": (True, "set_compressor_enabled", None, None),
    "compressor_threshold_db": (tx_config.COMPRESSOR_THRESHOLD_DB, "set_compressor_threshold", -40.0, 0.0),
    "compressor_ratio": (tx_config.COMPRESSOR_RATIO, "set_compressor_ratio", 1.0, 10.0),
    "limiter_enabled": (True, "set_limiter_enabled", None, None),
    "subtone_level_pct": (float(tx_config.SUBTONE_LEVEL_DEFAULT_PCT), "set_subtone_level",
                          *map(float, tx_config.SUBTONE_LEVEL_RANGE_PCT)),
}
# RX gain: "gain_mode" (one of the device's agc_modes) and one "stage:<NAME>"
# per gain stage the device declares (Pluto "gain", RTL-SDR "TUNER", HackRF
# "LNA"/"VGA"/"AMP") -- see pluto_advanced_rx/devices/base.py GainStage.
RX_GAIN_NAMES = ("gain_mode", "fft_zoom", "fft_avg", "fft_size", "sample_rate", "freq_correction_ppm",
                 "squelch_db", "direct_sampling")
# RTL-SDR direct sampling: the ADC samples the antenna input without the
# tuner -> HF up to 28.8 MHz (aliased above 14.4 MHz). "q" is the input the
# RTL-SDR Blog V3's HF port is wired to. pluto-tx: 0 off, 1 I, 2 Q.
DIRECT_SAMPLING_MODES = {"off": 0, "i": 1, "q": 2}
TX_GAIN_NAMES = ("power", "freq_correction_ppm")  # "power" is stored per device, see _Direction.power_by_device
# Oscillator error correction (pluto-tx: positive = the device runs too high).
# Two different devices easily differ by ~0.5 ppm (~70 Hz at 145 MHz) --
# enough to break RTTY (170 Hz shift) where its AFC does not get to correct
# it (it needs a strong signal).
PPM_RANGE = (-200.0, 200.0)
# Waterfall: FftProbe's zoom-FFT (FFT of fft_size*zoom samples, centre bins
# kept) stays sharp where cropping rows in the browser got pixelated. The
# zoom cap keeps the largest FFT at 2048*128 = 262144 points (the probe
# then computes fewer rows per second, not more CPU per row).
FFT_ZOOM_MAX = 128
FFT_AVG_MAX = 50
DEFAULT_FFT_SIZE = 2048

# Voice TX safety: unkey when the browser's microphone stream stops, and a
# time-out timer like a repeater's (WEB_TRX_TX_TIMEOUT_S overrides it).
MIC_SILENCE_UNKEY_S = 1.5
DEFAULT_TX_TIMEOUT_S = 180.0
MIC_BLOCK_S = 0.01  # granularity of the paced mic source
# Towards a sound card (X6200, AIOC): every block costs each Python block behind it a turn on the GIL, and at 10 ms a waiting
# transmitter ran 2500 of them a second, which made a HackRF receiver in this process overflow 15 times a second and cost RADE
# its sync (measured). The lead keeps the card from running dry on the larger blocks: a source paced by the wall clock has no
# margin of its own, and without it the card ran dry 12 times in 30 s.
MIC_SOUND_CARD_BLOCK_S = 0.04
MIC_SOUND_CARD_LEAD_S = 0.2

# AIOC: a handheld radio on a USB adapter. It is tuned on the radio itself and demodulates itself, so its receive side is
# the radio's audio passed through (pluto_advanced_rx/audio_passthrough.py) and not one of the SDR flowgraphs. Like
# tx_devices, it only exists with pyserial installed.
if "aioc" in tx_devices.DEVICE_REGISTRY:
    from pluto_advanced_rx.audio_passthrough import AudioPassthroughFlowgraph
    from pluto_advanced_rx.devices.aioc import AiocRxDevice
    from pluto_tx.devices import aioc as aioc_device

    rx_devices.DEVICE_REGISTRY.setdefault("aioc", AiocRxDevice)

# What Web-TRX offers on a device, where that is less than the device class can do. The AIOC's data modes stay with the
# Qt apps and the CLI; through a handheld's microphone input only FM voice is offered here.
WEB_DEVICE_MODES = {"aioc": ("fm",)}
AIOC_RX_HANG_S = 0.3  # the receiver stays muted this long after PTT, while the radio switches back
AIOC_KEY_LIMIT_MARGIN_S = 5.0  # the adapter's own PTT time limit comes this long after the time-out timer
RADIO_DEFAULT_FREQ_HZ = 145_500_000.0  # the frequency noted for a radio before the operator enters one

DEVICE_LABELS = {"pluto": "PlutoSDR", "hackrf": "HackRF One", "rtlsdr": "RTL-SDR", "x6200": "Xiegu X6200",
                 "aioc": "AIOC (Funkgerät)", "espdr": "ESP32-S3 (13 cm)"}
RX_DEVICE_TYPES = tuple(t for t in ("pluto", "hackrf", "rtlsdr", "x6200", "aioc", "espdr") if t in rx_devices.DEVICE_REGISTRY)
TX_DEVICE_TYPES = tuple(t for t in ("pluto", "hackrf", "x6200", "aioc", "espdr") if t in tx_devices.DEVICE_REGISTRY)


class _AudioTap(gr.sync_block):
    """Collects float audio from the flowgraph and hands 16-bit PCM chunks to
    `deliver` (called on GNU Radio's scheduler thread). A sink, so it never
    backpressures the demodulator."""

    def __init__(self, deliver):
        gr.sync_block.__init__(self, name="web_trx_audio_tap", in_sig=[np.float32], out_sig=None)
        self._deliver = deliver
        self._pending: list[np.ndarray] = []
        self._pending_len = 0

    def work(self, input_items, output_items):
        samples = input_items[0]
        self._pending.append(samples.copy())
        self._pending_len += len(samples)
        if self._pending_len >= AUDIO_CHUNK_SAMPLES:
            chunk = np.concatenate(self._pending)
            self._pending.clear()
            self._pending_len = 0
            pcm16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype("<i2")
            self._deliver(pcm16.tobytes())
        return len(samples)


class _StereoAudioTap(gr.sync_block):
    """WFM: left and right float audio -> interleaved 16-bit PCM chunks for `deliver(pcm16_bytes, channels)`. A sink, like
    _AudioTap."""

    def __init__(self, deliver):
        gr.sync_block.__init__(self, name="web_trx_stereo_audio_tap", in_sig=[np.float32, np.float32], out_sig=None)
        self._deliver = deliver
        self._pending: list[np.ndarray] = []
        self._pending_len = 0

    def work(self, input_items, output_items):
        n = len(input_items[0])
        self._pending.append(np.stack((input_items[0], input_items[1]), axis=1))
        self._pending_len += n
        if self._pending_len >= WFM_AUDIO_CHUNK_SAMPLES:
            chunk = np.concatenate(self._pending)
            self._pending.clear()
            self._pending_len = 0
            pcm16 = (np.clip(chunk, -1.0, 1.0) * 32767).astype("<i2")
            self._deliver(pcm16.tobytes(), 2)
        return n


class _BrowserMicSource(gr.sync_block):
    """Stands in for pluto-tx's ALSA mic source: emits the jitter buffer's
    audio at AUDIO_RATE, paced by the wall clock like a real sound card.
    Without pacing, the source would run ahead filling every downstream
    buffer with silence, and live audio would then queue behind it
    (seconds of latency). Silence whenever no browser audio is due."""

    def __init__(self, buffer: JitterBuffer, block_s: float = MIC_BLOCK_S, lead_s: float = 0.0):
        gr.sync_block.__init__(self, name="web_trx_browser_mic", in_sig=None, out_sig=[np.float32])
        self._buffer = buffer
        self._rate = buffer.rate_hz
        self._t0: float | None = None
        self._produced = -int(lead_s * buffer.rate_hz)
        self._block = int(block_s * buffer.rate_hz)

    def work(self, input_items, output_items):
        out = output_items[0]
        now = time.monotonic()
        if self._t0 is None:
            self._t0 = now
        due = int((now - self._t0) * self._rate) - self._produced
        if due > self._rate // 4:
            # Stalled (downstream backpressure, scheduler hiccup) -- don't
            # burst to catch up, restart the clock instead.
            self._t0, self._produced, due = now, 0, 0
        if due < self._block:
            time.sleep((self._block - due) / self._rate)
            due = self._block
        n = min(len(out), due)
        out[:n] = self._buffer.pull(n)
        self._produced += n
        return n


@dataclass
class _Direction:
    device_type: str | None = None
    connection: str | None = None
    mode: str | None = None
    mode_params: dict = field(default_factory=dict)
    freq_hz: float = 432_500_000.0
    gains: dict = field(default_factory=dict)
    tb: object | None = None  # AdvancedRxFlowgraph | PlutoTxFlowgraph
    power_by_device: dict = field(default_factory=dict)  # TX only: device_type -> last power
    # Which kind of frequency freq_hz is: "sdr", "13cm" (the ESP32-S3) or "radio" (tuned by hand, AIOC: only the
    # operator's note of it, for the log and the band plan). The frequencies of the other kinds wait in stash.
    family: str = "sdr"
    stash: dict = field(default_factory=dict)

    @property
    def radio_freq(self) -> bool:
        return self.family == "radio"


class GnuRadioBackend(esp32.Esp32Mixin, SessionBackend):
    def __init__(self):
        self.tx = _Direction(freq_hz=float(tx_config.DEFAULT_FREQUENCY))
        self.rx = _Direction(freq_hz=float(rx_config.DEFAULT_FREQUENCY))
        self.keyed = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._spectrum_task: asyncio.Task | None = None
        self._unkey_task: asyncio.Task | None = None
        self._watchdog_task: asyncio.Task | None = None
        self._ft8_series: ft8_series.Ft8Series | None = None
        self._js8_series: js8_series.Js8Series | None = None
        self._js8_lock = threading.Lock()
        self._js8_assembler = Js8Assembler()
        self._js8_auto = None  # web_trx/js8_automation.py, created with the event loop
        self._mic_buffer = JitterBuffer(tx_config.AUDIO_RATE)
        self._keying = False
        self._over_stats = _new_over_stats()
        self._keyed_at = 0.0
        self._last_mic_at = 0.0
        self._tx_timeout_s = float(os.environ.get("WEB_TRX_TX_TIMEOUT_S", DEFAULT_TX_TIMEOUT_S))
        self._rx_lock = asyncio.Lock()
        self._tx_lock = asyncio.Lock()
        # One HackRF for both directions (half_duplex.py): True while the transmitter has it and the receiver is off.
        self._hd_on_air = False
        self._espdr_init()  # one ESP32-S3 for both directions, switched by the operator (esp32.py)
        self._ptt_releases = 0  # a release while the HackRF changes hands must not be followed by keying
        self._pocsag_rx_state = PocsagState()
        self._adsl_state = AdslState()  # in memory only; a browser joining later gets it with 'hello'
        self._adsb_state = AdsbState()  # likewise
        self._aprs_state = AprsState()  # likewise
        self._jtty_state = JttyState()  # likewise
        self._meshcore_state = MeshcoreState()  # likewise
        self._dmr_log: collections.deque = collections.deque(maxlen=DMR_LOG_LEN)  # likewise
        self._dmr_status_sent: tuple | None = None
        self._dmr_status_at = self._dmr_voice_at = 0.0
        self._dv_log: collections.deque = collections.deque(maxlen=DMR_LOG_LEN)  # D-STAR and C4FM
        self._dv_status_sent: tuple | None = None
        self._dv_status_at = self._dv_voice_at = 0.0
        self._dv_detected: str | None = None  # the mode dv_detect sees on the receive channel
        self._meshcore_state.set_hide_unverified(True)
        self._meshcore_channels: dict[str, str] = {}  # name -> key (hex); stays on this side, see meshcore_snapshot()
        self._meshcore_decrypt_dm = False
        self._tx_freq_before_meshcore: float | None = None  # its preset sets the frequency; leaving brings this back
        self._aprs_lock = threading.Lock()
        self._aprs_pending: list[dict] = []  # new packets, from the GNU Radio thread to _rx_aux_loop
        self._aprs_auto_ack = False  # deliberately not saved: a restart never sends by itself
        self._aprs_acked: dict[tuple[str, str], float] = {}
        self._aprs_ack: tuple[str, str] | None = None  # what the next _key() answers, instead of the operator's settings
        self._aprs_message_number = 0
        self._freq_before_fixed: float | None = None  # the operator's frequency while ADS-L/ADS-B hold the tuner
        self._fixed_gain_key: str | None = None  # a gain only such a mode set (not the operator): not saved, undone on leaving
        self._fixed_gain_default: float = 0.0
        self._squelch_open = True
        self._rtty_lock = threading.Lock()
        self._rtty_pending: list[str] = []
        self._psk31_pending: list[str] = []
        self._ft8_last_slot = 0.0
        # Server-side speaker output of the RX demodulator stays muted unless
        # asked for -- the operator listens in the browser.
        self._rx_local_audio = os.environ.get("WEB_TRX_RX_LOCAL_AUDIO", "false").lower() == "true"
        # Operator settings (frequencies, modes, mode parameters, power, TX
        # audio processing) survive a server restart when this is set --
        # scripts/start.sh points it at run/settings.json.
        self._settings_path = os.environ.get("WEB_TRX_SETTINGS_PATH")
        self._restore: dict[str, str] = {}  # direction -> connection to re-open at start ("" = auto)
        self._restoring: set[str] = set()     # directions _restore_connections() is still working on
        self.station = station.from_environment()  # start value; a saved one wins (_load_settings)
        self._load_settings()
        if meshcore_codec is not None:
            self._load_meshcore_channels()

    # -- SessionBackend --

    def features(self) -> dict:
        return {"fft_zoom_max": FFT_ZOOM_MAX, "fft_avg_max": FFT_AVG_MAX,
                "fft_sizes": rx_config.FFT_SIZE_PRESETS,
                "rx_modes": [m for m in RX_DEMOD_MODES if _rx_mode_available(m)],
                "rx_bands": rx_bands(),
                "meshcore": {"presets": [{"name": p.name, "frequency_hz": p.frequency_hz, "phy_verified": p.phy_verified}
                                         for p in rx_config.MESHCORE_PRESETS]},
                "map_tile_url": os.environ.get("WEB_TRX_MAP_TILE_URL", ""),
                "rx_sample_rates": {t: list(rx_devices.DEVICE_REGISTRY[t].sample_rate_hz_choices) if t != "aioc" else []
                                    for t in RX_DEVICE_TYPES},
                "rx_gain": {t: _rx_gain_info(rx_devices.DEVICE_REGISTRY[t]) for t in RX_DEVICE_TYPES},
                "rx_direct_sampling": [t for t in RX_DEVICE_TYPES if _supports_direct_sampling(t)],
                # What a device can do at all; the browser shows the controls accordingly.
                "rx_device_caps": {t: {"frequency_range_hz": _frequency_range(rx_devices.DEVICE_REGISTRY[t])}
                                   for t in RX_DEVICE_TYPES},
                "tx_device_caps": {t: {"frequency_range_hz": _frequency_range(tx_devices.DEVICE_REGISTRY[t]),
                                       "power": _has_power(tx_devices.DEVICE_REGISTRY[t]),
                                       "prepare": t == "espdr"} for t in TX_DEVICE_TYPES},
                "ft8": {"tx": _tx_mode_available("ft8"), "rx_backends": ft8_rx_backends(),
                        "clock_synced": clock.ntp_synchronized()},
                "js8": {"tx": _tx_mode_available("js8"), "rx_backends": js8_rx_backends() if JS8_AVAILABLE else [],
                        "submodes": list(tx_js8.SPEEDS), "jsc": tx_js8_message.jsc_available(),
                        "clock_synced": clock.ntp_synchronized()},
                "jtty": {"available": jtty_codec.available()},
                "tx_modes": [m for m in TX_MODES if _tx_mode_available(m)],
                "tx_timeout_s": self._tx_timeout_s,
                "rx_device_modes": {t: [m for m in RX_DEMOD_MODES if _rx_mode_available(m) and _device_receives(t, m)] for t in RX_DEVICE_TYPES},
                "tx_device_modes": {t: [m for m in TX_MODES if _tx_mode_available(m) and _device_sends(t, m)] for t in TX_DEVICE_TYPES}}

    def device_types(self) -> dict[str, list[list[str]]]:
        return {
            "rx": [[t, DEVICE_LABELS[t]] for t in RX_DEVICE_TYPES],
            "tx": [[t, DEVICE_LABELS[t]] for t in TX_DEVICE_TYPES],
        }

    async def scan(self, direction: str, device_type: str) -> dict[str, str]:
        device_cls = self._device_cls(direction, device_type)
        found, error = await asyncio.to_thread(device_cls.scan_devices_with_timeout, SCAN_TIMEOUT_S)
        if error is not None:
            raise SessionError(f"scan failed: {error}", code="scan_failed")
        return found

    async def connect(self, direction: str, device_type: str, connection: str) -> None:
        device_cls = self._device_cls(direction, device_type)
        if device_type == "aioc" and not (connection or "").strip():
            # No fallback to a default port: /dev/ttyACM0 may just as well be something else.
            connection = await asyncio.to_thread(aioc_device.find_single, direction == "tx")
            if connection is None:
                detail = "no single AIOC found -- search for devices and choose one"
                raise SessionError(f"could not connect to {device_cls.display_name}: {detail}",
                                   code="connect_failed", device=device_cls.display_name, detail=detail)
        connection = _resolve_connection(device_cls, connection)
        mine = self._state(direction)
        if device_type == "aioc" == mine.device_type and mine.connection == connection:
            await self.disconnect(direction)  # the probe below could not open the sound card this direction still holds
        other = self.rx if direction == "tx" else self.tx
        # Probing opens the HackRF, which would stop the other side's stream. It is there: it is in use.
        held = half_duplex.same_hackrf(device_type, connection, other.device_type, other.connection)
        error = None if held else await asyncio.to_thread(device_cls.probe_with_timeout, connection, PROBE_TIMEOUT_S)
        if error is not None:
            raise SessionError(f"could not connect to {device_cls.display_name} ({connection or 'auto'}): {error}",
                               code="connect_failed", device=device_cls.display_name, detail=str(error))
        await self.disconnect(direction)
        st = self._state(direction)
        retuned = self._swap_frequency(direction, _frequency_family(device_type, device_cls), device_cls)
        st.device_type = device_type
        st.connection = connection
        self._save_settings()
        if retuned:
            await self._emit_event("tuned", {"direction": direction, "freq_hz": st.freq_hz})
        await self._sync_pluto_rate()
        await self._sync_shared_hackrf()
        if device_type == "espdr":
            if direction == "rx":
                if self._espdr_rx_paused():
                    await self._emit_event("rx_paused", {"paused": True})
                else:
                    self._espdr_spawn(self._espdr_start_rx())  # loading takes seconds: not in this request
            else:
                await self._espdr_emit()

    def _swap_frequency(self, direction: str, family: str, device_cls) -> bool:
        """An SDR's tuning, a frequency on 13 cm and what is on a radio's dial are different things: each keeps its own value."""
        st = self._state(direction)
        if family == st.family:
            return False
        if direction == "rx" and self._freq_before_fixed is not None:
            st.freq_hz, self._freq_before_fixed = self._freq_before_fixed, None
        st.stash[st.family] = st.freq_hz
        default = {"radio": RADIO_DEFAULT_FREQ_HZ, "13cm": esp32.DEFAULT_FREQ_HZ}.get(
            family, float((tx_config if direction == "tx" else rx_config).DEFAULT_FREQUENCY))
        st.freq_hz = st.stash.get(family) or default
        if family == "13cm":
            low, high = device_cls.frequency_range_hz
            if not low <= st.freq_hz <= high:
                st.freq_hz = esp32.DEFAULT_FREQ_HZ
        st.family = family
        return True

    def _pluto_rate_locked(self) -> int | None:
        """The rate the receiver has to run at, if RX and TX are both a Pluto. The AD9364 has one sample clock and the TX
        side only knows one rate, so a different RX choice would be overwritten while the receiver goes on believing it.
        Two separate Plutos would be locked as well: harmless, and the URIs don't tell whether they are the same one."""
        if self.rx.device_type == "pluto" == self.tx.device_type and self.rx.connection is not None and self.tx.connection is not None:
            return int(tx_devices.DEVICE_REGISTRY["pluto"].default_sample_rate_hz)
        return None

    async def _sync_pluto_rate(self) -> None:
        """After a connection changed: tell the browser, and bring a running receiver to the rate it should now have.
        The operator's own choice stays saved and comes back when only one direction uses the Pluto."""
        locked = self._pluto_rate_locked()
        await self._emit_event("rx_rate_locked", {"value": locked, "saved": self.rx.gains.get("sample_rate")})
        st = self.rx
        if st.tb is None or not st.mode:
            return
        cls = rx_devices.DEVICE_REGISTRY[st.device_type]
        wanted = self._rx_sample_rate(st.mode) or cls.default_sample_rate_hz
        if int(st.tb.sample_rate) != int(wanted):
            await self._select_rx_mode(st.mode, st.mode_params)

    async def disconnect(self, direction: str) -> None:
        st = self._state(direction)
        if direction == "tx":
            # Outside the TX lock: a series unkeys under that lock.
            await self._cancel_ft8("disconnect")
            await self._cancel_js8("disconnect")
            async with self._tx_lock:
                await self._teardown_tx()
            if self._hd_on_air:
                await self._receive_again()
        else:
            async with self._rx_lock:
                await self._teardown_rx()
        # device_type/mode stay as the operator's preferred choice for the
        # next connect (and in the saved settings); `connection` is what
        # says whether the direction is connected.
        was_espdr = st.connection is not None and st.device_type == "espdr"
        st.connection = None
        self._save_settings()
        if was_espdr:
            await self._espdr_disconnected(direction)
        await self._sync_pluto_rate()
        await self._sync_shared_hackrf()

    async def select_mode(self, direction: str, mode: str, params: dict) -> None:
        st = self._state(direction)
        if st.connection is None:
            raise SessionError(f"{direction}: not connected", code="not_connected", direction=direction)
        if direction == "rx":
            tb = st.tb
            if mode == "wfm" and st.mode == "wfm" and tb is not None and tb.wfm is not None:
                # Stereo and de-emphasis only change constants and taps: no rebuild, no gap in the audio.
                await asyncio.to_thread(tb.set_wfm_stereo, bool(params.get("stereo", True)))
                await asyncio.to_thread(tb.set_wfm_deemphasis, int(params.get("deemphasis_us", rx_config.WFM_DEEMPHASIS_DEFAULT_US)))
                st.mode_params = dict(params)
            elif mode == "psk31" and st.mode == "psk31" and tb is not None:
                # Retune the tone filter in place: no gap, and the AFC starts over from the new tone.
                await asyncio.to_thread(tb.set_psk31_tone_hz, params["tone_hz"])
                st.mode_params = dict(params)
            else:
                await self._select_rx_mode(mode, params)
        else:
            await self._select_tx_mode(mode, params)
        self._save_settings()

    async def tune(self, direction: str, freq_hz: float) -> None:
        st = self._state(direction)
        if direction == "tx" and st.tb is not None and st.mode == "meshcore":
            raise SessionError("tx: MeshCore's frequency comes from its preset")
        if direction == "tx" and self.keyed:
            raise SessionError("tx: cannot retune while keyed", code="keyed")
        if direction == "rx" and st.connection is not None and _fixed_tune_hz(st.mode, st.mode_params) is not None:
            raise SessionError(f"rx: {st.mode.upper()} tunes itself, the frequency can't be changed in this mode")
        if direction == "rx" and st.connection is None and self._freq_before_fixed is not None:
            self._freq_before_fixed = freq_hz  # disconnected: for the next non-ADS-L mode
            self._save_settings()
            return
        if st.device_type == "espdr" and st.connection is not None:
            cls = (rx_devices if direction == "rx" else tx_devices).DEVICE_REGISTRY["espdr"]
            low, high = cls.frequency_range_hz
            if not low <= freq_hz <= high:
                raise SessionError(f"{direction}: the ESP32-S3 covers {low / 1e6:g} .. {high / 1e6:g} MHz here",
                                   code="freq_out_of_range", low=low / 1e6, high=high / 1e6)
        # Allowed while disconnected: kept and used by the next flowgraph build.
        st.freq_hz = freq_hz
        if st.tb is not None and not st.radio_freq:
            await asyncio.to_thread(st.tb.set_frequency, freq_hz)
        self._save_settings()

    async def set_view_center(self, center_hz: float | None) -> tuple[float | None, float]:
        tb = self.rx.tb
        if tb is None or _is_audio_only(tb):
            return None, 0.0
        center = await asyncio.to_thread(tb.set_view_center, center_hz)
        if center is None or center_hz is None:
            return None, 0.0
        return center, tb.view_reach_hz()

    async def set_gain(self, direction: str, name: str, value: float) -> None:
        st = self._state(direction)
        if direction == "tx" and name.startswith("stage:"):
            await self._set_tx_secondary_stage(name[6:], value)
            return
        if direction == "rx" and name == "fft_zoom" and rx_config.fixed_tune_frequency(st.mode) is not None:
            if st.tb is not None:  # only for now: the zoom saved for the other modes stays as it is
                await asyncio.to_thread(_apply_rx_gain, st.tb, name, value)
            return
        if direction == "rx" and name == self._fixed_gain_key:
            self._fixed_gain_key = None  # the operator's own choice from here on
        if name == "freq_correction_ppm":
            value = float(value)
            if not PPM_RANGE[0] <= value <= PPM_RANGE[1]:
                raise SessionError(f"freq_correction_ppm must be within {PPM_RANGE[0]:g}..{PPM_RANGE[1]:g}")
        elif direction == "rx" and (name == "gain_mode" or name.startswith("stage:")):
            value = _check_rx_gain(st.device_type, name, value)
        elif direction == "tx" and name not in TX_GAIN_NAMES:
            value = _check_tx_setting(name, value)
        elif name not in (RX_GAIN_NAMES if direction == "rx" else TX_GAIN_NAMES):
            raise SessionError(f"unknown {direction} gain '{name}'")
        elif name == "sample_rate":
            if (self._ft8_armed() or self._js8_armed()) and self.tx.device_type == "pluto":
                # pluto-tx: changing the RX bandwidth mid-transmission shifts the
                # Pluto's TX timing (docs/FT8_PLAN.md section 7).
                raise SessionError("rx: bandwidth can't change while an FT8 series is armed")
            value = int(value)
            locked = self._pluto_rate_locked()
            if locked is not None and value != locked:
                raise SessionError(f"rx: RX and TX share the Pluto's clock, the rate stays at {locked / 1e6:g} MS/s while both are connected")
            if value < rx_config.fixed_tune_min_rate(st.mode):
                raise SessionError(f"{st.mode.upper()} needs at least {rx_config.fixed_tune_min_rate(st.mode) / 1e6:g} MS/s")
            choices = rx_devices.DEVICE_REGISTRY[st.device_type].sample_rate_hz_choices if st.device_type else ()
            if value not in choices:
                raise SessionError(f"sample_rate must be one of {list(choices)} for {st.device_type}")
        elif name == "fft_size" and int(value) not in rx_config.FFT_SIZE_PRESETS:
            raise SessionError(f"fft_size must be one of {rx_config.FFT_SIZE_PRESETS}")
        elif name == "direct_sampling":
            if value not in DIRECT_SAMPLING_MODES:
                raise SessionError(f"direct_sampling must be one of {list(DIRECT_SAMPLING_MODES)}")
            if value != "off" and not _supports_direct_sampling(st.device_type):
                raise SessionError(f"{st.device_type} has no direct sampling (RTL-SDR only)")
        if direction == "tx" and name == "power":
            if st.device_type is None:
                raise SessionError("tx: select a device first")
            if not _has_power(tx_devices.DEVICE_REGISTRY[st.device_type]):
                raise SessionError(f"tx: {st.device_type} has no power control, it is set on the radio")
            st.power_by_device[st.device_type] = float(value)
        else:
            st.gains[name] = value
        self._save_settings()
        tb = st.tb
        if name in ("sample_rate", "direct_sampling"):
            # Both are fixed per flowgraph: rebuild in the current mode.
            if tb is not None and st.mode:
                await self._select_rx_mode(st.mode, st.mode_params)
            return
        if direction == "tx" and name not in TX_GAIN_NAMES:
            if tb is not None:
                await asyncio.to_thread(_apply_tx_setting, tb, name, value)
            await self._emit_event("tx_settings", {"settings": self._tx_settings()})
            return
        if direction == "rx":
            # Wait for a rebuild in progress (mode change, connect) to finish: it may already have
            # read the settings, so "applied when the flowgraph is built" would lose this change.
            async with self._rx_lock:
                tb = st.tb
                if tb is not None:
                    await asyncio.to_thread(_apply_rx_gain, tb, name, value)
            return
        if tb is None:
            return  # applied when the flowgraph is built
        else:
            await asyncio.to_thread(_apply_tx_gain, tb, name, value)
            await self._emit_event("tx_power", _power_info(tb) or {"available": False})

    def _load_settings(self) -> None:
        if not self._settings_path or not os.path.exists(self._settings_path):
            return
        try:
            with open(self._settings_path) as f:
                saved = json.load(f)
            if isinstance(saved.get("station"), dict):
                try:
                    self.station = station.normalize(saved["station"].get("call", ""),
                                                     saved["station"].get("locator", ""))
                except ValueError:
                    logger.warning("ignoring invalid saved station data %r", saved["station"])
            for direction in ("rx", "tx"):
                st, d = self._state(direction), saved.get(direction, {})
                st.freq_hz = float(d.get("freq_hz", st.freq_hz))
                st.mode = d.get("mode")
                if d.get("family") in ("sdr", "13cm", "radio"):
                    st.family = d["family"]
                if isinstance(d.get("stash"), dict):
                    st.stash = {str(k): float(v) for k, v in d["stash"].items()}
                st.mode_params = dict(d.get("mode_params") or {})
                st.device_type = d.get("device_type")
                if d.get("connected") and st.device_type and st.mode:
                    self._restore[direction] = d["connection"]
                gains = dict(d.get("gains") or {})
                gains.pop("power_unlocked", None)  # an older setting, no longer used
                if direction == "tx":
                    if isinstance(d.get("power_by_device"), dict):
                        gains["power_by_device"] = d["power_by_device"]
                    self.tx.power_by_device = _load_tx_powers(gains, st.device_type)
                for name, value in gains.items():
                    try:
                        if direction == "tx" and name not in TX_GAIN_NAMES:
                            value = _check_tx_setting(name, value)
                        st.gains[name] = value
                    except SessionError:
                        logger.warning("ignoring saved %s setting %s=%r", direction, name, value)
        except (OSError, ValueError, TypeError):
            logger.exception("could not load %s, starting with defaults", self._settings_path)

    def _save_settings(self) -> None:
        if not self._settings_path:
            return
        data = {
            direction: {
                # While such a mode holds the tuner, the operator's frequency is the one to keep.
                "freq_hz": self._freq_before_fixed if st is self.rx and self._freq_before_fixed is not None else st.freq_hz,
                "family": st.family, "stash": st.stash,
                "mode": st.mode, "mode_params": st.mode_params,
                "device_type": st.device_type,
                "gains": {k: v for k, v in st.gains.items() if not (st is self.rx and k == self._fixed_gain_key)},
                # restored on the next server start; "" is a valid connection
                # (auto-detect, e.g. RTL-SDR/HackRF), hence the explicit flag
                "connected": st.connection is not None, "connection": st.connection,
            }
            for direction, st in (("rx", self.rx), ("tx", self.tx))
        }
        data["tx"]["power_by_device"] = self.tx.power_by_device
        data["station"] = self.station
        tmp = self._settings_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self._settings_path)
        except OSError:
            logger.exception("could not save %s", self._settings_path)

    async def _set_tx_secondary_stage(self, stage_name: str, value) -> None:
        """A non-primary TX power stage (HackRF: "AMP", the +14 dB RF amp).
        Deliberately not saved: every new TX flowgraph (connect, restart)
        starts with it off, the device's own safe build state."""
        tb = self.tx.tb
        if tb is None:
            raise SessionError("tx: not connected")
        stage = next((p for p in tb.device.power_stages if p.name == stage_name and not p.is_primary), None)
        if stage is None:
            raise SessionError(f"{self.tx.device_type} has no switchable power stage '{stage_name}'")
        if stage.kind == "bool":
            value = bool(value)
        else:
            value = float(value)
            if not stage.min_value <= value <= stage.max_value:
                raise SessionError(f"{stage.label} must be within {stage.min_value:g}..{stage.max_value:g}")
        await asyncio.to_thread(tb.set_secondary_power, stage.name, value)
        tb.web_trx_secondary_power[stage.name] = value
        await self._emit_event("tx_power", _power_info(tb))

    def set_station(self, value: dict) -> None:
        self.station = dict(value)
        self._save_settings()
        if self.rx.mode == "ft8" and self.rx.tb is not None and self._loop is not None:
            # jt9 gets the station data at construction only.
            self._loop.create_task(self._select_rx_mode("ft8", self.rx.mode_params))

    def _tx_settings(self) -> dict:
        """Effective TX audio-processing settings: pluto-tx defaults,
        overridden by whatever the operator changed."""
        return {name: self.tx.gains.get(name, spec[0]) for name, spec in TX_SETTINGS.items()}

    async def ptt(self, on: bool, reason: str = "ptt_off") -> None:
        if on:
            if self.tx.mode == "ft8":
                await self._arm_ft8()
            elif self.tx.mode == "js8":
                await self._arm_js8()
            else:
                await self._key()
        else:
            self._ptt_releases += 1
            await self._cancel_ft8(reason)
            await self._cancel_js8(reason)
            self._cancel_tx_tasks()
            await self._unkey()

    async def estop(self) -> None:
        """Never raises, never waits for the TX lock (a key/unkey in progress
        must not delay it). shutdown_safe() unkeys, stops the flowgraph and
        forces the device's safe state (Pluto: max attenuation, TX LO off)."""
        self._aprs_auto_ack = False  # first: nothing may answer anymore while the rest of this runs
        if self.tx.device_type == "aioc" and self.tx.tb is not None:
            try:
                self.tx.tb.device.force_safe_state()  # PTT is a serial line: released at once, before anything is waited for
            except Exception:  # E-STOP must not raise
                logger.exception("releasing PTT failed during E-STOP")
        try:
            await self._cancel_ft8("estop", device_safe=True)
        except Exception:  # E-STOP must not raise
            logger.exception("cancelling the FT8 series failed during E-STOP")
        try:
            await self._cancel_js8("estop", device_safe=True)
        except Exception:  # E-STOP must not raise
            logger.exception("cancelling the JS8 message failed during E-STOP")
        self._cancel_tx_tasks()
        was_keyed = self.keyed
        mode = self.tx.mode
        self.keyed = False
        tb, self.tx.tb = self.tx.tb, None
        self.tx.mode = None
        self._mic_buffer.clear()
        if tb is not None:
            try:
                await asyncio.to_thread(tb.shutdown_safe)
            except Exception:  # E-STOP must not raise
                logger.exception("shutdown_safe() failed during E-STOP")
        if self._hd_on_air:
            self._from_gr_thread(self._receive_again())  # not awaited: E-STOP never waits
        if self.tx.device_type == "espdr":
            self._espdr_estop()  # likewise
        await self._emit_event("estop", {})
        if was_keyed:
            await self._emit_event("unkeyed", {"mode": mode})

    async def make_safe(self, device_type: str, connection: str) -> None:
        """After the process that held the transmitter ended while keyed: force its safe state. The Pluto directly
        over libiio; other devices by opening and safely closing them."""
        def safe() -> None:
            if device_type == "pluto":
                from pluto_tx.safety import PlutoSafety

                PlutoSafety(connection or tx_config.DEFAULT_URI).force_safe_state()
                return
            if device_type == "aioc":
                tx_devices.DEVICE_REGISTRY[device_type].release(connection)  # no sound card needed for that
                return
            if device_type == "espdr":
                return  # the chip ends a session by itself when no data arrives for half a second
            tb = PlutoTxFlowgraph(device_type=device_type, connection=connection, frequency=self.tx.freq_hz,
                                  mode=PlutoTxFlowgraph.MODE_FM, source=PlutoTxFlowgraph.SRC_MIC)
            tb.shutdown_safe()

        await asyncio.to_thread(safe)
        logger.warning("%s (%s) put into its safe state", device_type, connection or "auto")

    async def submit_tx_audio(self, frame: AudioFrame) -> None:
        if not (self.keyed or self._keying) or self.tx.mode in (None, *ONE_SHOT_TX_MODES):
            return
        now = time.monotonic()
        self._mic_buffer.push_pcm16(frame.pcm16, frame.sample_rate_hz)
        st = self._over_stats
        if st["frames"]:
            st["max_gap_s"] = max(st["max_gap_s"], now - self._last_mic_at)
        else:
            st["first_at"] = now
        st["frames"] += 1
        st["seconds"] += len(frame.pcm16) / 2 / frame.sample_rate_hz
        st["rate_hz"] = frame.sample_rate_hz
        self._last_mic_at = now

    def _view_center_hz(self) -> float | None:
        """The middle of the waterfall if it has been dragged aside, else None."""
        tb = self.rx.tb
        if getattr(tb, "view_shift_hz", None) is None:
            return None
        return tb.spectrum_center_hz() + tb.fft_probe.view_offset_hz

    def snapshot(self) -> dict:
        tx = _snapshot_direction(self.tx, self.keyed)
        tx["ft8_armed"] = self._ft8_armed()
        tx["js8_armed"] = self._js8_armed()
        tx["power"] = _power_info(self.tx.tb) if self.tx.tb is not None else None
        tx["settings"] = self._tx_settings()
        tx["prepare"] = self._espdr_snapshot()
        if self._espdr_tx_selected():
            tx["range_hz"] = _frequency_range(tx_devices.DEVICE_REGISTRY["espdr"])
        return {
            "tx": tx,
            "rx": {**_snapshot_direction(self.rx, False), "rate_locked": self._pluto_rate_locked(),
                   "paused": self._hd_on_air or self._espdr_rx_paused(), "view_center_hz": self._view_center_hz(),
                   "loading": self._espdr_rx_selected() and self._espdr_rx is None and self._espdr_switching == "rx"},
        }

    async def shutdown(self) -> None:
        if self._spectrum_task is not None:
            self._spectrum_task.cancel()
            self._aux_task.cancel()
            self._squelch_task.cancel()
            self._rig_follow_task.cancel()
            self._spectrum_task = None
        if self._js8_auto is not None:
            auto, self._js8_auto = self._js8_auto, None
            await auto.stop()
        await self._cancel_ft8("shutdown", device_safe=True)  # the flowgraph stops safely just below
        self._espdr_tx_epoch += 1
        await self._cancel_js8("shutdown", device_safe=True)
        self._cancel_tx_tasks()
        self.keyed = False
        for tb in (self.tx.tb, self.rx.tb):
            if tb is None:
                continue
            try:
                await asyncio.to_thread(_stop_flowgraph, tb)
            except Exception:
                logger.exception("flowgraph teardown failed during shutdown")
        self.tx.tb = self.rx.tb = None
        await self._espdr_shutdown()  # after its receiver flowgraph

    def start_background_tasks(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._js8_auto is None and JS8_AVAILABLE:
            from .js8_automation import Js8Automation

            self._js8_auto = Js8Automation(emit=self._emit_event, send=self._js8_auto_send,
                                           tx_state=self._js8_tx_state, station=lambda: self.station)
            self._js8_auto.start()
        if self._spectrum_task is None:
            self._spectrum_task = asyncio.create_task(self._spectrum_loop())
            self._aux_task = asyncio.create_task(self._rx_aux_loop())
            self._squelch_task = asyncio.create_task(self._squelch_loop())
            self._rig_follow_task = asyncio.create_task(self._rig_follow_loop())
        if self._restore:
            self._restore_task = asyncio.create_task(self._restore_connections())

    async def _restore_connections(self) -> None:
        """After a server restart: re-open the RX/TX connections that were
        open before, in their saved mode, so a reconnecting browser finds
        everything as it was. Builds flowgraphs only -- never keys."""
        restore, self._restore = self._restore, {}
        self._restoring = set(restore)
        for direction in ("rx", "tx"):
            connection = restore.get(direction)
            if connection is None:
                continue
            st = self._state(direction)
            mode, params = st.mode, dict(st.mode_params)
            try:
                await self.connect(direction, st.device_type, connection)
                await self._emit_event("connected", {"direction": direction})
                await self.select_mode(direction, mode, params)
                await self._emit_event("mode", {"direction": direction, "mode": mode, "params": params})
                logger.warning("restored %s connection %s (%s)", direction, connection, mode)
            except SessionError as e:
                logger.warning("could not restore %s connection %s: %s", direction, connection, e)
                await self._emit_event("error", {"message": f"{direction}: Wiederverbinden fehlgeschlagen: {e}",
                                                 "direction": direction})
            finally:
                self._restoring.discard(direction)

    def restoring(self) -> set[str]:
        """Directions whose saved connection is about to be re-opened (server
        start) -- reported by /health so the local Qt apps treat that device as
        taken already, not only once the restore has finished."""
        return set(self._restore) | self._restoring

    # -- RX --

    async def _select_rx_mode(self, mode: str, params: dict) -> None:
        if self.rx.device_type and not _device_receives(self.rx.device_type, mode):
            raise SessionError(f"{rx_devices.DEVICE_REGISTRY[self.rx.device_type].display_name} cannot receive {mode.upper()}")
        if mode not in RX_DEMOD_MODES:
            raise SessionError(f"unsupported rx mode '{mode}'")
        if not _rx_mode_available(mode):
            script = "lora" if mode == "meshcore" else mode
            raise SessionError(f"{mode.upper()} is not available on this server (see pluto-tx install-{script}.sh)",
                               code="not_available", mode=mode)
        st = self.rx
        # applied when the receiver gets the HackRF back, or when the ESP32-S3's receiver firmware is loaded
        if self._hd_on_air or (st.device_type == "espdr" and self._espdr_rx_address() is None):
            st.mode, st.mode_params = mode, dict(params)
            return
        async with self._rx_lock:
            # active_digimode is fixed at construction (pluto_cli/rx.py), so a
            # mode change is a rebuild, exactly like the CLI's one-flowgraph-
            # per-invocation model.
            await self._teardown_rx()
            await self._fixed_tune_rx_gain(mode)
            self._adsb_state.set_reference(station.locator_center(self.station.get("locator", "")))
            tuning_before = st.freq_hz, self._freq_before_fixed
            fixed_hz = _fixed_tune_hz(mode, params) or rx_config.mode_default_frequency(mode)
            if fixed_hz is not None:
                if self._freq_before_fixed is None:
                    self._freq_before_fixed = st.freq_hz
                # APRS only starts there: selecting it again must not undo the operator's own frequency.
                if _fixed_tune_hz(mode, params) is not None or st.mode != mode:
                    st.freq_hz = fixed_hz
            elif self._freq_before_fixed is not None:
                st.freq_hz, self._freq_before_fixed = self._freq_before_fixed, None
            try:
                st.tb = await asyncio.to_thread(self._build_rx, mode, params)
            except Exception as e:
                st.freq_hz, self._freq_before_fixed = tuning_before
                raise SessionError(f"rx: could not start {st.device_type} ({st.connection}): {e}") from e
            st.mode = mode
            st.mode_params = dict(params)
            if st.freq_hz != tuning_before[0]:
                await self._emit_event("tuned", {"direction": "rx", "freq_hz": st.freq_hz})
            if not _is_audio_only(st.tb):
                await self._emit_event("rx_fft_zoom", {"value": st.tb.fft_probe.zoom})

    async def _fixed_tune_rx_gain(self, mode: str) -> None:
        """ADS-L/ADS-B on an RTL-SDR whose operator never chose a gain: a usable value instead of the 20 dB default,
        shown in the browser like any other setting and undone when leaving the mode."""
        st = self.rx
        cls = rx_devices.DEVICE_REGISTRY[st.device_type]
        stage = next((g for g in cls.gain_stages if g.controls_agc), None)
        fixed_gain = MESHCORE_RTL_GAIN_DB if mode == "meshcore" else rx_config.fixed_tune_rtl_gain(mode)
        if fixed_gain is not None and st.device_type == "rtlsdr" and stage is not None and self._fixed_gain_key is None:
            key = f"stage:{stage.name}"
            if key not in st.gains and st.gains.get("gain_mode") != "agc":
                st.gains[key] = fixed_gain
                self._fixed_gain_key, self._fixed_gain_default = key, stage.default_value
                await self._emit_event("rx_gain", {"name": stage.name, "value": st.gains[key]})
        elif fixed_gain is None and self._fixed_gain_key is not None:
            key, self._fixed_gain_key = self._fixed_gain_key, None
            st.gains.pop(key, None)
            await self._emit_event("rx_gain", {"name": key.removeprefix("stage:"), "value": self._fixed_gain_default})

    def _build_rx_audio(self):
        """The radio's audio as it comes: no channel, no waterfall. The level is that of the audio."""
        st = self.rx
        cls = rx_devices.DEVICE_REGISTRY[st.device_type]
        tb = AudioPassthroughFlowgraph(cls(st.connection, st.freq_hz, cls.default_sample_rate_hz, None))
        try:
            decim = gr_filter.rational_resampler_fff(1, AUDIO_DECIMATION)
            tap = _AudioTap(self._deliver_audio)
            tb.connect(tb.nf_gain, decim, tap)
            tb.web_trx_audio_tap = (decim, tap)  # see _build_rx
            tb.web_trx_level_probe = tb.level_probe
            tb.start()
        except Exception:
            tb.shutdown()
            raise
        return tb

    def _build_rx(self, mode: str, params: dict):
        st = self.rx
        if st.device_type == "aioc":
            return self._build_rx_audio()
        gain_mode, manual_gain_db, gain_values = _rx_gain_build_args(
            rx_devices.DEVICE_REGISTRY[st.device_type], st.gains)
        if mode == "jtty":
            self._jtty_state.new_generation()  # the new codec process counts its message ids from 1 again
        tb = AdvancedRxFlowgraph(
            device_type=st.device_type, uri=self._espdr_rx_address() if st.device_type == "espdr" else st.connection,
            frequency=st.freq_hz,
            gain_mode=gain_mode, manual_gain_db=manual_gain_db, gain_values=gain_values,
            demod_mode=RX_DEMOD_MODES[mode],
            sample_rate=self._rx_sample_rate(mode),
            direct_sampling=(DIRECT_SAMPLING_MODES.get(st.gains.get("direct_sampling", "off"), 0)
                             if _supports_direct_sampling(st.device_type) else 0),
            frequency_correction_ppm=float(st.gains.get("freq_correction_ppm", 0.0)),
            fm_deemphasis=bool(params.get("deemphasis", rx_config.FM_DEEMPH_DEFAULT)),
            wfm_stereo=bool(params.get("stereo", True)),
            wfm_deemphasis_us=int(params.get("deemphasis_us", rx_config.WFM_DEEMPHASIS_DEFAULT_US)),
            active_digimode=RX_DIGIMODES.get(mode),
            on_pocsag_message=self._on_pocsag_message,
            on_adsl_packet=self._on_adsl_packet,
            on_adsb_message=self._adsb_state.on_message,
            on_aprs_frame=self._on_aprs_frame,
            on_jtty_update=self._jtty_state.on_update,
            jtty_rxfreq_hz=params.get("freq_hz", rx_config.JTTY_RX_FREQ_HZ),
            jtty_tolerance_hz=params.get("tolerance_hz", rx_config.JTTY_RX_TOLERANCE_HZ),
            on_meshcore_packet=self._meshcore_state.on_frame,
            meshcore_preset_index=params.get("preset", 0),
            on_m17_fields=self._on_m17_fields,
            on_dmr_event=self._on_dmr_event,
            on_dstar_event=lambda entry: self._on_dv_event("dstar", entry),
            on_c4fm_event=lambda entry: self._on_dv_event("c4fm", entry),
            on_dv_detected=self._on_dv_detected,
            on_psk31_char=self._on_psk31_char,
            psk31_tone_hz=params.get("tone_hz", rx_config.PSK31_DEFAULT_TONE_HZ),
            on_rtty_char=self._on_rtty_char,
            rtty_mark_hz=params.get("mark_hz", rx_config.RTTY_MARK_HZ_DEFAULT),
            rtty_shift_hz=params.get("shift_hz", rx_config.RTTY_SHIFT_HZ_DEFAULT),
            rtty_baud_rate=params.get("baud", rx_config.RTTY_BAUD_RATE_DEFAULT),
            rtty_reverse=bool(params.get("reverse", False)),
            # FT8: decoded once per 15 s slot in pluto-tx' own worker thread;
            # the station data lets jt9 decode replies to us a priori.
            on_ft8_decodes=self._on_ft8_decodes,
            ft8_backend=params.get("decoder", "auto"),
            ft8_my_call=self.station.get("call", ""), ft8_my_grid=self.station.get("locator", ""),
            # JS8: every period of each selected speed, decoded in pluto-tx' own worker thread.
            on_js8_decodes=self._on_js8_decodes,
            js8_submodes=_js8_rx_submodes(params.get("submode", "normal")),
            js8_backend=params.get("decoder", "auto"),
        )
        try:
            if tb.wfm is not None:
                tap = _StereoAudioTap(self._deliver_audio)
                tb.connect(tb.nf_gain, (tap, 0))
                tb.connect(tb.nf_gain_right, (tap, 1))
                tb.web_trx_audio_tap = (tap,)
            else:
                decim = gr_filter.rational_resampler_fff(1, AUDIO_DECIMATION)
                tap = _AudioTap(self._deliver_audio)
                tb.connect(tb.nf_gain, decim, tap)
                # connect() holds no Python reference -- without this, the
                # gateway block gets garbage-collected under the running
                # scheduler (seen as a C++ terminate on real hardware).
                tb.web_trx_audio_tap = (decim, tap)
            # Channel power for squelch and level meter: after the FM
            # channel filter, or the SSB filter for sideband modes; WFM has its own 240 kHz channel.
            probe = analog.probe_avg_mag_sqrd_c(0.0, LEVEL_PROBE_ALPHA)
            tb.connect(tb.wfm.channel if tb.wfm is not None else tb.ssb_filter if mode in SIDEBAND_RX_MODES else tb.fm_channel_filter, probe)
            tb.web_trx_level_probe = probe
            tb.set_fft_size(int(st.gains.get("fft_size", DEFAULT_FFT_SIZE)))
            tb.fft_probe.set_compute_rate(SPECTRUM_COMPUTE_HZ)
            # The probe makes at most one row per call. A HackRF's blocks of 131072 samples would be only 15 rows/s at
            # 2 MS/s, so it gets them in pieces of one row's length.
            tb.fft_probe.set_max_noutput_items(int(tb.sample_rate / SPECTRUM_COMPUTE_HZ))
            for name in ("fft_zoom", "fft_avg"):
                if name in st.gains and not (name == "fft_zoom" and rx_config.fixed_tune_frequency(mode) is not None):  # its own view
                    _apply_rx_gain(tb, name, st.gains[name])
            tb.start()
            tb.set_rx_muted(_rx_silent(mode) or not self._rx_local_audio)
        except Exception:
            tb.shutdown()
            raise
        return tb

    def _rx_sample_rate(self, mode: str | None = None) -> int | None:
        """Saved choice if the current device supports it, else the device default. ADS-L and ADS-B also fall back to
        the default (always fast enough) from a too low saved choice, which stays saved for the other modes."""
        locked = self._pluto_rate_locked()
        if locked is not None:
            return locked
        rate = self.rx.gains.get("sample_rate")
        choices = rx_devices.DEVICE_REGISTRY[self.rx.device_type].sample_rate_hz_choices
        if rate is None or int(rate) not in choices:
            rate = WEB_DEFAULT_RX_RATE_HZ.get(self.rx.device_type)
            if rate is None:
                return None
        return None if int(rate) < rx_config.fixed_tune_min_rate(mode) else int(rate)

    async def _teardown_rx(self) -> None:
        self._dv_status_sent = None
        if self._dv_detected is not None:
            self._dv_detected = None
            await self._emit_event("dv_detected", {"mode": None})
        tb, self.rx.tb = self.rx.tb, None
        if tb is not None:
            await asyncio.to_thread(tb.shutdown)

    async def _check_adapters(self) -> None:
        """An AIOC that was unplugged: release PTT (the adapter may only have lost its sound card) and let go of it."""
        for direction, st in (("tx", self.tx), ("rx", self.rx)):
            tb = st.tb
            if tb is None or st.device_type != "aioc":
                continue
            reason = tb.device.lost()
            if reason is None or st.tb is not tb:
                continue
            logger.error("%s: AIOC lost: %s", direction, reason)
            if direction == "tx":
                was_keyed, mode = self.keyed, self.tx.mode
                tb.device.force_safe_state()  # before anything that may block on a device that is gone
                self._ptt_releases += 1
                self._cancel_tx_tasks()
            await self._emit_event("error", {"message": f"{direction}: AIOC disconnected ({reason})",
                                             "code": "adapter_lost", "direction": direction})
            await self.disconnect(direction)
            if direction == "tx" and was_keyed:
                await self._emit_event("unkeyed", {"mode": mode})
            await self._emit_event("disconnected", {"direction": direction, "reason": "device_lost"})

    async def _rig_follow_loop(self) -> None:
        """A transceiver can be retuned on its front panel: the frequency shown here follows, in both directions, as it is one radio."""
        while True:
            await asyncio.sleep(RIG_FOLLOW_PERIOD_S)
            await self._follow_rig_frequency()
            await self._check_rig_ptt()
            try:
                await self._check_adapters()
                await self._check_espdr()
            except Exception:  # the next round tries again
                logger.exception("checking the adapters failed")

    async def _check_rig_ptt(self) -> None:
        tb = self.tx.tb
        if self.keyed and tb is not None and self.tx.device_type == "x6200" and await asyncio.to_thread(tb.device.released_ptt):
            await self._emit_event("error", {"message": "tx: das Funkgerät hat die Sendung selbst abgebrochen (SWR-Schutz?)"})
            await self._unkey()

    async def _follow_rig_frequency(self) -> None:
        for direction, st in (("tx", self.tx), ("rx", self.rx)):
            tb = st.tb
            if tb is None or st.device_type != "x6200":
                continue
            followed = await asyncio.to_thread(tb.follow_device_frequency)
            if followed is not None and st.tb is tb:
                st.freq_hz = followed
                self._save_settings()
                await self._emit_event("tuned", {"direction": direction, "freq_hz": followed})

    async def _spectrum_loop(self) -> None:
        period_s = 1.0 / SPECTRUM_POLL_HZ
        generation = -1
        while True:
            await asyncio.sleep(period_s)
            tb = self.rx.tb
            if tb is None or _is_audio_only(tb):
                continue
            try:
                # Every row made since the last poll, not only the newest: the probe makes ~30 rows/s,
                # a 25 Hz poll that keeps only the latest dropped every few and made the waterfall
                # advance in uneven steps. The browser paces the drawing itself.
                probe = tb.fft_probe
                rows, latest = probe.get_rows_since(generation)
                if latest < generation:  # a rebuilt flowgraph starts counting again
                    rows, latest = probe.get_rows_since(-1)
                generation = latest
                span_hz = tb.sample_rate / probe.zoom
                usable_hz = getattr(tb.device, "usable_bandwidth_hz", None)
                for row in rows:
                    offset_hz, shown_hz = probe.view_offset_hz, span_hz
                    if usable_hz is not None:
                        row, offset_hz, shown_hz = _crop_to_usable(row, offset_hz, span_hz, usable_hz)
                    await self._on_spectrum(SpectrumFrame(
                        row=row, center_hz=tb.spectrum_center_hz() + offset_hz, span_hz=shown_hz, generation=generation,
                    ))
            except Exception:  # keep the loop alive across rebuilds
                logger.exception("spectrum poll failed")

    async def _squelch_loop(self) -> None:
        """Opens at the threshold, closes SQUELCH_HYSTERESIS_DB below it
        after SQUELCH_HANG_S (no chopping on fades/syllable gaps). Reports
        the level for the frontend's meter."""
        last_report = closed_since = last_wfm = 0.0
        last_pilot = None
        while True:
            await asyncio.sleep(SQUELCH_POLL_S)
            tb = self.rx.tb
            probe = getattr(tb, "web_trx_level_probe", None)
            if probe is None:
                self._squelch_open = True
                continue
            level_db = 10.0 * np.log10(max(probe.level(), 1e-20))
            threshold = float(self.rx.gains.get("squelch_db", SQUELCH_OFF_DB))
            now = time.monotonic()
            if self.rx.mode == "dmr" and tb.dmr_decoder is not None:
                await self._poll_dmr(tb, now)
                closed_since = 0.0
            elif self.rx.mode in DV_MODES and getattr(tb, f"{self.rx.mode}_decoder") is not None:
                await self._poll_dv(getattr(tb, f"{self.rx.mode}_decoder"), self.rx.mode, now)
                closed_since = 0.0
            elif threshold <= SQUELCH_OFF_DB or level_db >= threshold:
                self._squelch_open, closed_since = True, 0.0
            elif level_db < threshold - SQUELCH_HYSTERESIS_DB:
                closed_since = closed_since or now
                if now - closed_since >= SQUELCH_HANG_S:
                    self._squelch_open = False
            if now - last_report >= LEVEL_REPORT_S:
                last_report = now
                await self._emit_event("rx_level", {"level_db": round(level_db, 1), "squelch_open": self._squelch_open})
            wfm = getattr(tb, "wfm", None)
            if wfm is not None:
                pilot = wfm.pilot_present()
                if pilot != last_pilot or now - last_wfm >= WFM_STATUS_S:
                    last_pilot, last_wfm = pilot, now
                    await self._emit_event("wfm_status", {"pilot": pilot, "pilot_khz": round(wfm.pilot_deviation_hz() / 1000, 2)})
            else:
                last_pilot = None

    def _deliver_audio(self, pcm16: bytes, channels: int = 1) -> None:
        if not self._squelch_open or _rx_silent(self.rx.mode) or self._muted_by_own_transmission():
            return  # the browser's player just runs dry (silence), no bandwidth used
        rate = WFM_AUDIO_RATE_HZ if channels == 2 else AUDIO_RATE_HZ
        self._from_gr_thread(self._on_audio(AudioFrame(pcm16=pcm16, sample_rate_hz=rate, channels=channels)))

    def _muted_by_own_transmission(self) -> bool:
        """The AIOC's receive audio while its PTT is down: the radio is not receiving, whatever the sound card says."""
        if not _is_audio_only(self.rx.tb) or self.tx.device_type != "aioc":
            return False
        if self.keyed or self._keying:
            return True
        device = getattr(self.tx.tb, "device", None)
        return device is not None and device.ptt_busy(AIOC_RX_HANG_S)

    def _on_pocsag_message(self, msg: dict) -> None:
        if msg.get("uncorrectable"):
            return  # usually junk from a weak signal, pluto-cli hides these by default too
        self._pocsag_rx_state.on_message(msg)
        row = self._pocsag_rx_state.get_snapshot()[1][-1]
        self._from_gr_thread(self._emit_event("pocsag_message", {
            "direction": "rx", "baud": row["baud"], "ric": row["ric"], "function": row["function"],
            "text": row["text"], "corrected": row["corrected"],
        }))

    def _on_adsl_packet(self, info: dict) -> None:
        row = self._adsl_state.on_packet(info)
        self._from_gr_thread(self._emit_event("adsl_packet", {**adsl_codec.event_fields(info), "time": row["time"]}))

    async def adsl_clear(self) -> None:
        self._adsl_state.clear()

    def adsl_snapshot(self) -> dict:
        return {"aircraft": self._adsl_state.get_aircraft_json()}

    # -- MeshCore --

    def _meshcore_row(self, row: dict) -> dict:
        return {k: v for k, v in row.items() if k != "hex"}

    def _meshcore_channel_info(self) -> list[dict]:
        return [{"name": name, "hash": meshcore_codec.channel_hash(bytes.fromhex(secret))}
                for name, secret in sorted(self._meshcore_channels.items())]

    def meshcore_snapshot(self) -> dict:
        _version, rows = self._meshcore_state.get_snapshot()
        return {"nodes": [self._meshcore_row(n) for n in self._meshcore_state.get_nodes()],
                "packets": [self._meshcore_row(r) for r in rows],
                "channels": self._meshcore_channel_info(),
                "options": {"decrypt_dm": self._meshcore_decrypt_dm, "show_unverified": not self._meshcore_state.hide_unverified},
                "public_key": self._meshcore_public_key()}

    def _meshcore_public_key(self) -> str:
        """Ours, if the node has an identity already: looking must not create one."""
        identity = meshcore_identity.load_existing()
        return identity.public_key.hex() if identity is not None else ""

    async def meshcore_clear(self) -> None:
        self._meshcore_state.clear()

    async def _emit_meshcore_channels(self) -> None:
        await self._emit_event("meshcore_channels", {"channels": self._meshcore_channel_info()})

    def _apply_meshcore_channels(self) -> None:
        self._meshcore_state.set_channels([
            meshcore_codec.GroupChannel(name, bytes.fromhex(secret)) for name, secret in sorted(self._meshcore_channels.items())])

    async def meshcore_channel_set(self, name: str, secret: str) -> None:
        name = name.strip()
        if not name or len(name) > MESHCORE_CHANNEL_NAME_MAX or not name.isprintable():
            raise SessionError(f"meshcore: channel name must be 1..{MESHCORE_CHANNEL_NAME_MAX} printable characters")
        if name.lower() == meshcore_codec.PUBLIC_CHANNEL.name.lower():
            raise SessionError("meshcore: the Public channel needs no key")
        try:
            raw = meshcore_codec.parse_channel_secret(secret)
        except ValueError:
            raise SessionError("meshcore: channel key must be 32 hex digits") from None
        self._meshcore_channels[name] = raw.hex()
        self._save_meshcore_channels()
        self._apply_meshcore_channels()
        await self._emit_meshcore_channels()

    async def meshcore_channel_delete(self, name: str) -> None:
        if self._meshcore_channels.pop(name.strip(), None) is None:
            raise SessionError("meshcore: no such channel")
        self._save_meshcore_channels()
        self._apply_meshcore_channels()
        await self._emit_meshcore_channels()

    def _meshcore_channels_path(self) -> str | None:
        if not self._settings_path:
            return None  # no place for settings at all: the keys last as long as the process
        return os.path.join(os.path.dirname(os.path.abspath(self._settings_path)), MESHCORE_CHANNELS_FILE)

    def _save_meshcore_channels(self) -> None:
        path = self._meshcore_channels_path()
        if path is None:
            return
        tmp = path + ".tmp"
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never readable by others, not even briefly
        with os.fdopen(fd, "w") as f:
            json.dump(self._meshcore_channels, f)
        os.replace(tmp, path)

    def _load_meshcore_channels(self) -> None:
        path = self._meshcore_channels_path()
        if path is None or not os.path.exists(path):
            return
        try:
            with contextlib.suppress(OSError):
                os.chmod(path, 0o600)
            with open(path) as f:
                saved = json.load(f)
            self._meshcore_channels = {
                str(name): meshcore_codec.parse_channel_secret(str(secret)).hex() for name, secret in saved.items()}
        except (OSError, ValueError, AttributeError):
            logger.warning("ignoring unreadable %s", MESHCORE_CHANNELS_FILE)  # no content: it holds keys
            self._meshcore_channels = {}
        self._apply_meshcore_channels()

    async def meshcore_options(self, params: dict) -> None:
        if "show_unverified" in params:
            self._meshcore_state.set_hide_unverified(params["show_unverified"] is not True)
        if "decrypt_dm" in params:
            self._meshcore_decrypt_dm = params["decrypt_dm"] is True
            identity = meshcore_identity.load_or_create() if self._meshcore_decrypt_dm else None  # only now: it writes a file
            self._meshcore_state.set_identity(identity)
        await self._emit_event("meshcore_options", {"decrypt_dm": self._meshcore_decrypt_dm,
                                                    "show_unverified": not self._meshcore_state.hide_unverified,
                                                    "public_key": self._meshcore_public_key()})

    def _meshcore_settings(self) -> dict:
        params = self.tx.mode_params
        channel = params["channel"]
        secret = ""  # the Public channel
        if params["kind"] == "group" and channel.lower() != meshcore_codec.PUBLIC_CHANNEL.name.lower():
            if channel not in self._meshcore_channels:
                raise SessionError(f"meshcore: no key saved for channel '{channel}'")
            secret = self._meshcore_channels[channel]
        center = station.locator_center(self.station.get("locator", "")) if params["with_position"] else None
        return {"kind": params["kind"], "name": params["name"].strip() or self.station.get("call", ""), "text": params["text"],
                "route": params["route"], "role": params["role"], "location": center, "channel_name": channel,
                "channel_secret_hex": secret, "recipient_hex": params["recipient"]}

    async def _emit_meshcore_update(self, tb) -> None:
        rows, nodes = self._meshcore_state.take_changed()
        frames, invalid, hidden = self._meshcore_state.counts()
        await self._emit_event("meshcore_update", {
            "packets": [self._meshcore_row(r) for r in rows], "nodes": [self._meshcore_row(n) for n in nodes],
            "frames": frames, "invalid": invalid, "hidden": hidden, "decoded": tb.meshcore_deframer.frames_decoded,
        })

    def jtty_snapshot(self) -> dict:
        return {"messages": self._jtty_state.get_rows()}

    async def jtty_clear(self) -> None:
        self._jtty_state.clear()

    async def jtty_preview(self, text: str, tone_hz: float) -> dict:
        """What a press would send, or why not, before it is pressed."""
        try:
            r = await asyncio.to_thread(jtty_codec.render, text, tone_hz)
        except ValueError as e:
            return {"text": text, "problem": str(e)}
        return {"text": text, "canonical": r.text, "frames": len(r.frames), "duration_s": round(r.duration_s, 2), "substituted": r.substituted}

    async def _emit_jtty_update(self, tb) -> None:
        recv = tb.jtty_receiver
        await self._emit_event("jtty_update", {"messages": self._jtty_state.take_changed(), "dropped_s": round(recv.dropped_samples / jtty_codec.SAMPLE_RATE, 1), "error": recv.last_error})

    def _on_aprs_frame(self, frame: dict) -> None:
        row = self._aprs_state.on_frame(frame)  # GNU Radio thread
        with self._aprs_lock:
            self._aprs_pending.append(row)

    async def aprs_clear(self) -> None:
        self._aprs_state.clear()
        with self._aprs_lock:
            self._aprs_pending = []

    def aprs_snapshot(self) -> dict:
        return {"stations": self._aprs_state.get_stations(), "packets": self._aprs_state.get_rows(),
                "auto_ack": self._aprs_auto_ack}

    async def _emit_aprs_update(self, tb) -> None:
        with self._aprs_lock:
            packets, self._aprs_pending = self._aprs_pending, []
        detector = tb.aprs_deframer.detector
        _rows, count = self._aprs_state.counts()
        await self._emit_event("aprs_update", {
            "stations": self._aprs_state.take_changed(), "packets": packets, "count": count,
            "frames_ok": detector.frames_ok,
        })
        for row in packets:
            await self._aprs_maybe_ack(row)

    async def aprs_auto_ack(self, enabled: bool) -> None:
        await self._set_aprs_auto_ack(enabled, "operator")

    async def _set_aprs_auto_ack(self, enabled: bool, reason: str) -> None:
        changed = self._aprs_auto_ack != enabled
        self._aprs_auto_ack = enabled
        if changed or reason == "operator":
            await self._emit_event("aprs_auto_ack", {"enabled": enabled, "reason": reason})

    async def _aprs_maybe_ack(self, row: dict) -> None:
        """Answer a message addressed to this station with its ack: only with the switch on, only on the frequency
        it was heard on, within the same rate limit as a click. What did not go out is reported, never queued."""
        if not self._aprs_auto_ack or row["kind"] != "message" or not row.get("message_id"):
            return
        if row.get("addressee") != self.station.get("call"):
            return
        key = row["source"], row["message_id"]
        now = time.monotonic()
        self._aprs_acked = {k: t for k, t in self._aprs_acked.items() if now - t < APRS_ACK_REPEAT_S}
        if key in self._aprs_acked:
            return
        self._aprs_acked[key] = now
        reason = None
        if self.tx.tb is None or self.tx.mode != "aprs":
            reason = "Sender nicht auf APRS"
        elif self.tx.freq_hz != self.rx.freq_hz:
            reason = "Sender steht nicht auf der Empfangsfrequenz"
        elif self.keyed:
            reason = "Sender ist belegt"
        elif self.tx.tb.aprs_wait_s() > 0:  # a person may send early, an answer anyone can trigger from outside may not
            reason = f"letzte Sendung liegt keine {tx_config.APRS_MIN_INTERVAL_S:.0f} s zurück"
        if reason is None:
            self._aprs_ack = key
            try:
                await self._key()
            except SessionError as e:
                reason = str(e)
            finally:
                self._aprs_ack = None
        await self._emit_event("aprs_ack_result", {"to": row["source"], "message_id": row["message_id"],
                                                   "sent": reason is None, "reason": reason or ""})

    async def adsb_clear(self) -> None:
        self._adsb_state.clear()

    def adsb_snapshot(self) -> dict:
        return {"aircraft": self._adsb_state.get_aircraft()}

    async def _emit_adsb_update(self, tb) -> None:
        detector = tb.adsb_deframer.detector
        aircraft, rejected = self._adsb_state.counts()
        await self._emit_event("adsb_update", {
            # Trails stay here: the browser extends its own from position_time, or gets them all with 'hello'.
            "aircraft": [{k: v for k, v in a.items() if k != "trail"} for a in self._adsb_state.take_changed()],
            "count": aircraft, "messages": detector.messages_ok, "corrected": detector.corrected,
            "crc_failures": detector.crc_failures, "positions_rejected": rejected,
        })

    def _on_psk31_char(self, char: str) -> None:
        with self._rtty_lock:
            self._psk31_pending.append(char)

    def _on_rtty_char(self, char: str) -> None:
        with self._rtty_lock:  # GNU Radio thread; flushed by _rx_aux_loop
            self._rtty_pending.append(char)

    async def _rx_aux_loop(self) -> None:
        """Periodic RX housekeeping pluto-tx's GUI does from a Qt timer
        (pluto_cli.runtime.run_rx_session does it in a sleep loop): RTTY
        and PSK31 AFC steps (nothing inside the flowgraph calls them),
        batched RTTY and PSK31 text, RADE sync/SNR status."""
        last_psk31_afc = 0.0
        last_psk31_tone = None
        last_afc = last_rade = last_ft8 = last_js8 = last_adsl = last_adsb = last_aprs = last_meshcore = last_jtty = 0.0
        last_rade_state = last_ft8_state = last_js8_state = None
        while True:
            await asyncio.sleep(RTTY_FLUSH_S)
            tb, mode = self.rx.tb, self.rx.mode
            with self._rtty_lock:
                text, self._rtty_pending = "".join(self._rtty_pending), []
                psk31_text, self._psk31_pending = "".join(self._psk31_pending), []
            if tb is None:
                continue
            now = time.monotonic()
            try:
                if text:
                    await self._emit_event("rtty_text", {"text": text})
                if mode == "rtty" and now - last_afc >= rx_config.RTTY_AFC_POLL_INTERVAL_S:
                    last_afc = now
                    await asyncio.to_thread(tb.rtty_afc_step)
                if mode == "psk31":
                    if psk31_text:
                        await self._emit_event("psk31_text", {"text": psk31_text})
                    if now - last_psk31_afc >= rx_config.PSK31_AFC_POLL_INTERVAL_S:
                        last_psk31_afc = now
                        await asyncio.to_thread(tb.psk31_afc_step)
                    tone = round(tb.psk31_tone_center_hz)  # where the AFC has followed the signal to
                    if tone != last_psk31_tone:
                        last_psk31_tone = tone
                        await self._emit_event("psk31_status", {"tone_hz": tone})
                else:
                    last_psk31_tone = None
                if mode == "meshcore" and now - last_meshcore >= MESHCORE_UPDATE_S:
                    last_meshcore = now
                    await self._emit_meshcore_update(tb)
                if mode == "jtty" and tb.jtty_receiver is not None and now - last_jtty >= JTTY_UPDATE_S:
                    last_jtty = now
                    await self._emit_jtty_update(tb)
                if mode == "aprs" and tb.aprs_deframer is not None and now - last_aprs >= APRS_UPDATE_S:
                    last_aprs = now
                    await self._emit_aprs_update(tb)
                if mode == "adsb" and tb.adsb_deframer is not None and now - last_adsb >= ADSB_UPDATE_S:
                    last_adsb = now
                    await self._emit_adsb_update(tb)
                if mode == "adsl" and now - last_adsl >= ADSL_STATUS_S:
                    last_adsl = now
                    await self._emit_event("adsl_status", {"channels": [
                        {"channel_hz": channel[0], "packets": channel[3].packets, "crc_failures": channel[3].crc_failures}
                        for channel in tb.adsl_channels]})
                receiver = getattr(tb, "ft8_receiver", None)
                if mode == "ft8" and receiver is not None:
                    decoder = getattr(receiver.decoder, "backend", None)
                    state = (decoder, receiver.slots_decoded, receiver.last_error)
                    if state != last_ft8_state or now - last_ft8 >= FT8_STATUS_S:
                        last_ft8_state, last_ft8 = state, now
                        await self._emit_event("ft8_status", {
                            "decoder": decoder, "slots_decoded": receiver.slots_decoded,
                            "last_error": receiver.last_error, "clock_synced": clock.ntp_synchronized(),
                        })
                js8_receiver = getattr(tb, "js8_receiver", None)
                if mode == "js8" and js8_receiver is not None:
                    decoder = getattr(js8_receiver.decoder, "backend", None)
                    state = (decoder, js8_receiver.slots_decoded, js8_receiver.last_error)
                    if state != last_js8_state or now - last_js8 >= JS8_STATUS_S:
                        last_js8_state, last_js8 = state, now
                        await self._emit_event("js8_status", {
                            "decoder": decoder, "periods_decoded": js8_receiver.slots_decoded,
                            "last_error": js8_receiver.last_error, "clock_synced": clock.ntp_synchronized(),
                            "speeds": [tx_js8.speed_info(sm)["name"].lower() for sm in js8_receiver.submodes],
                        })
                if mode == "rade" and getattr(tb, "rade_decoder", None) is not None:
                    dec = tb.rade_decoder
                    state = (dec.synced, round(dec.snr_db), round(dec.freq_offset_hz))
                    if state != last_rade_state or now - last_rade >= RADE_STATUS_S:
                        last_rade_state, last_rade = state, now
                        await self._emit_event("rade_status", {
                            "synced": dec.synced, "snr_db": round(dec.snr_db, 1),
                            "freq_offset_hz": round(dec.freq_offset_hz, 1),
                        })
            except Exception:  # keep the loop alive across rebuilds
                logger.exception("rx housekeeping failed")

    def _on_ft8_decodes(self, slot_start: float, decodes: list) -> None:
        """Decoder thread -> one ft8_slot event per slot with all decodes
        (a busy band yields dozens at once). A slot reported twice (the
        decoder's wait can wake a hair early) is dropped."""
        if slot_start <= self._ft8_last_slot:
            return
        self._ft8_last_slot = slot_start
        utc = time.strftime("%H%M%S", time.gmtime(slot_start))
        self._from_gr_thread(self._emit_event("ft8_slot", {
            "slot_start": slot_start, "utc": utc,
            "decodes": [
                {"snr_db": round(d.snr_db), "dt_s": round(d.dt_s, 1), "freq_hz": round(d.freq_hz),
                 "text": d.text, "sender": ft8_sender_call(d.text)}
                for d in decodes
            ],
        }))

    def _on_js8_decodes(self, slot_start: float, submode: int, decodes: list) -> None:
        """Decoder thread -> one js8_frames event per decoded period (all its frames), then a js8_message
        event for every message that changed (grew, completed or timed out)."""
        speed = tx_js8.speed_info(submode)["name"].lower()
        utc = time.strftime("%H%M%S", time.gmtime(slot_start))
        with self._js8_lock:
            changed = self._js8_assembler.feed(slot_start, submode, decodes)
            changed += self._js8_assembler.expire(slot_start + tx_js8.speed_info(submode)["period_s"])
            messages = [_js8_message_event(m) for m in changed]
        self._from_gr_thread(self._emit_event("js8_frames", {
            "slot_start": slot_start, "utc": utc, "speed": speed,
            "decodes": [{"snr_db": round(d.snr_db), "dt_s": round(d.dt_s, 1), "freq_hz": round(d.freq_hz),
                         "text": d.text, "frame": d.frame, "flags": d.flags} for d in decodes],
        }))
        for m in messages:
            self._from_gr_thread(self._emit_event("js8_message", m))
        auto = self._js8_auto
        if auto is not None and self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(auto.on_decodes, slot_start, submode, decodes)

    def _on_dmr_event(self, entry: dict) -> None:
        """One received call, talker alias, text message or position (pluto_advanced_rx.dmr_ctypes.read_events()), on the
        GNU Radio thread."""
        row = _json_safe({**entry, "utc": time.time()})
        self._dmr_log.append(row)
        self._from_gr_thread(self._emit_event("dmr_message", row))

    def dmr_snapshot(self) -> dict:
        return {"messages": list(self._dmr_log)}

    async def dmr_clear(self) -> None:
        self._dmr_log.clear()

    async def _poll_dmr(self, tb, now: float) -> None:
        """The state of the timeslots (who calls whom, repeater or direct mode, frequency offset): when it changes,
        and once a second while something is on the channel. Also opens and closes the audio like a squelch."""
        slots = list(tb.dmr_decoder.status)
        if any(slot.get("from") is not None for slot in slots):
            self._dmr_voice_at = now
        self._squelch_open = now - self._dmr_voice_at < DMR_SILENCE_HANG_S
        key = tuple((s.get("slot"), s.get("from"), s.get("to"), s.get("color_code"), s.get("repeater"),
                     s.get("encrypted")) for s in slots)
        if key != self._dmr_status_sent or (slots and now - self._dmr_status_at >= DMR_STATUS_S):
            self._dmr_status_sent, self._dmr_status_at = key, now
            await self._emit_event("dmr_status", {"slots": _json_safe(slots)})

    def _on_dv_event(self, mode: str, entry: dict) -> None:
        """One received D-STAR or C4FM call, text or position, on the GNU Radio thread."""
        row = _json_safe({**entry, "mode": mode, "utc": time.time()})
        self._dv_log.append(row)
        self._from_gr_thread(self._emit_event("dv_message", row))

    def _on_dv_detected(self, mode: str | None) -> None:
        self._dv_detected = mode
        self._from_gr_thread(self._emit_event("dv_detected", {"mode": mode}))

    def dv_snapshot(self) -> dict:
        return {"messages": list(self._dv_log), "detected": self._dv_detected}

    async def dv_clear(self) -> None:
        self._dv_log.clear()

    async def _poll_dv(self, decoder, mode: str, now: float) -> None:
        """Like _poll_dmr, for the one call a D-STAR or C4FM channel carries."""
        calls = list(decoder.status)
        if calls:
            self._dv_voice_at = now
        self._squelch_open = now - self._dv_voice_at < DMR_SILENCE_HANG_S
        key = (mode, tuple(tuple(sorted((k, v) for k, v in c.items() if k != "offset_hz")) for c in calls))
        if key != self._dv_status_sent or (calls and now - self._dv_status_at >= DMR_STATUS_S):
            self._dv_status_sent, self._dv_status_at = key, now
            await self._emit_event("dv_status", {"mode": mode, "calls": _json_safe(calls)})

    def _on_m17_fields(self, fields: dict) -> None:
        self._from_gr_thread(self._emit_event("m17_fields", _json_safe(fields)))

    def _from_gr_thread(self, coro) -> None:
        if self._loop is None or self._loop.is_closed():
            coro.close()
            return
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    # -- TX --

    async def _select_tx_mode(self, mode: str, params: dict) -> None:
        if mode not in TX_MODES:
            raise SessionError(f"unsupported tx mode '{mode}'")
        if self.tx.device_type and not _device_sends(self.tx.device_type, mode):
            cls = tx_devices.DEVICE_REGISTRY[self.tx.device_type]
            raise SessionError(f"{cls.display_name} cannot send {mode.upper()}: {cls.supported_modes_reason}")
        if not _tx_mode_available(mode):
            raise SessionError(f"{mode.upper()} is not available on this server (see pluto-tx install-{mode}.sh)",
                               code="not_available", mode=mode)
        if self.keyed:
            raise SessionError("tx: cannot change mode while keyed", code="keyed")
        if self._ft8_armed():
            raise SessionError("tx: FT8 series is armed -- cancel it first")
        await self._cancel_js8("mode_change")  # a mode change ends a running JS8 message
        st = self.tx
        if st.device_type == "aioc":
            params = {}  # deviation, pre-emphasis and CTCSS/DCS are the radio's business
        async with self._tx_lock:
            tuned_before = st.freq_hz
            if mode == "meshcore":
                if self._tx_freq_before_meshcore is None:
                    self._tx_freq_before_meshcore = st.freq_hz
                st.freq_hz = rx_config.MESHCORE_PRESETS[params["preset"]].frequency_hz
                # The LoRa branch is built with one PHY: another one, or a flowgraph built for another mode, needs a rebuild.
                if st.tb is not None and not st.tb.meshcore_phy_matches(params["preset"]):
                    await self._teardown_tx()
            elif self._tx_freq_before_meshcore is not None:
                st.freq_hz, self._tx_freq_before_meshcore = self._tx_freq_before_meshcore, None
                if st.tb is not None:
                    await asyncio.to_thread(st.tb.set_frequency, st.freq_hz)
            if st.tb is not None and st.mode is not None and (mode in ONE_SHOT_TX_MODES) != (st.mode in ONE_SHOT_TX_MODES):
                await self._teardown_tx()  # the audio chain is there or not, see _build_tx()
            if st.tb is None:
                try:
                    st.tb = await asyncio.to_thread(self._build_tx, mode, params)
                except Exception as e:
                    st.freq_hz = tuned_before
                    raise SessionError(f"tx: could not start {st.device_type} ({st.connection}): {e}") from e
                if mode == "meshcore" and st.tb.mode != TX_MODES[mode]:  # a sound card or ESP32-S3: the flowgraph falls back
                    await self._teardown_tx()
                    st.freq_hz, self._tx_freq_before_meshcore = self._tx_freq_before_meshcore, None
                    raise SessionError(f"meshcore: not possible with {st.device_type}, it needs an RF device with LoRa")
            elif st.mode != mode:
                # Live switch, no rebuild -- the same path pluto-tx's own GUI uses.
                await asyncio.to_thread(st.tb.set_mode, TX_MODES[mode])
            try:
                await asyncio.to_thread(_apply_tx_params, st.tb, mode, params,
                                        params.get("alias") or self.station.get("call", ""))
            except (TypeError, ValueError) as e:
                raise SessionError(f"tx: invalid {mode} parameters: {e}") from e
            st.mode = mode
            st.mode_params = dict(params)
        if st.freq_hz != tuned_before:
            await self._emit_event("tuned", {"direction": "tx", "freq_hz": st.freq_hz})
        await self._emit_event("tx_power", _power_info(st.tb) or {"available": False})

    def _browser_mic(self, tb) -> _BrowserMicSource:
        # Like a sound card, the ESP32-S3 takes its samples at its own pace and holds only a little: it needs the lead
        # too (without it the chip ran dry all the time, audible as gaps in what was sent).
        if tb.device.is_audio_only() or tb.device.device_type == "espdr":
            return _BrowserMicSource(self._mic_buffer, MIC_SOUND_CARD_BLOCK_S, MIC_SOUND_CARD_LEAD_S)
        return _BrowserMicSource(self._mic_buffer)

    def _shared_hackrf(self) -> bool:
        return half_duplex.same_hackrf(self.rx.device_type, self.rx.connection, self.tx.device_type, self.tx.connection)

    def _build_tx(self, mode: str, params: dict | None = None, parked: bool | None = None):
        st = self.tx
        if parked is None:
            parked = self._shared_hackrf() and not self._hd_on_air
        if parked:
            half_duplex.register()
        device_type = half_duplex.PARKED_TYPE if parked else st.device_type
        if st.device_type == "espdr" and not self._espdr_ready:
            esp32.register_parked()
            device_type = esp32.PARKED_TYPE
        tb = PlutoTxFlowgraph(
            device_type=device_type, connection=st.connection, frequency=st.freq_hz,
            mode=TX_MODES[mode], source=PlutoTxFlowgraph.SRC_MIC,
            # The server's own microphone is replaced below anyway. With an AIOC it must not even be opened: on a
            # machine without another sound card it would be the AIOC's, which the receiver needs. Likewise next to an
            # ESP32-S3: its server often has no sound card but that one.
            audio_device=None if st.device_type in ("aioc", "espdr") else "",
            meshcore_preset_index=(params or {}).get("preset", 0) if mode == "meshcore" else 0,
        )
        try:
            # Swap the server's local microphone for the browser's: the
            # selector's mic input gets our jitter-buffered source instead.
            # Before start(), so no lock()/unlock() is needed.
            # Modes that render their whole transmission don't use that audio chain, but it would run all the same, with
            # every voice modulator behind it. That cost a receiver in this process 5-15 % of its samples (measured with
            # a Pluto as RX and TX: no MeshCore packet decoded), so there it gets a source that ends at once. Going back
            # to a voice mode rebuilds, see _select_tx_mode().
            mic = self._browser_mic(tb) if mode not in ONE_SHOT_TX_MODES else blocks.vector_source_f([0.0], repeat=False)
            tb.disconnect(tb.mic_source, (tb.source_selector, PlutoTxFlowgraph.SRC_MIC))
            tb.connect(mic, (tb.source_selector, PlutoTxFlowgraph.SRC_MIC))
            tb.web_trx_mic_source = mic  # see _build_rx: connect() keeps no Python reference
            if st.device_type == "aioc":
                tb.device.set_key_limit(self._tx_timeout_s + AIOC_KEY_LIMIT_MARGIN_S)
            elif st.device_type == "espdr":
                tb.device.set_key_limit(self._tx_timeout_s + esp32.KEY_LIMIT_MARGIN_S)
            # The slider always spans the device's whole range (Pluto: up to
            # 0 dB attenuation) -- unlike pluto-tx's GUI there's no separate
            # unlock; the safe default only applies after a restart (see
            # _load_settings) and to a first connect without a saved power.
            tb.power_ceiling = tb.device.primary_stage.max_value
            tb.web_trx_secondary_power = {}  # e.g. HackRF AMP: always off on a new flowgraph
            # Each device keeps its own last power (a HackRF VGA gain of 20 dB
            # means something else than a Pluto attenuation); none saved yet
            # -> the device's safe default the flowgraph starts with.
            saved_power = st.power_by_device.get(st.device_type)
            if saved_power is not None:
                tb.set_target_power(saved_power)
            if st.gains.get("freq_correction_ppm"):
                tb.device.set_frequency_correction_ppm(float(st.gains["freq_correction_ppm"]))
            for name, value in self._tx_settings().items():
                _apply_tx_setting(tb, name, value)
            tb.start()
        except Exception:
            tb.shutdown_safe()
            raise
        return tb

    async def _teardown_tx(self) -> None:
        # Normally already cancelled (disconnect() does it outside the lock);
        # device_safe: never waits, shutdown_safe() below forces the safe state.
        await self._cancel_ft8("disconnect", device_safe=True)
        await self._cancel_js8("disconnect", device_safe=True)
        self._cancel_tx_tasks()
        self.keyed = False
        tb, self.tx.tb = self.tx.tb, None
        if tb is not None:
            await asyncio.to_thread(tb.shutdown_safe)

    async def _rebuild_tx(self, parked: bool) -> None:
        """The same mode and settings on the other kind of device; used to hand a shared HackRF over."""
        async with self._tx_lock:
            await self._open_tx(parked, await self._close_tx())

    async def _sync_shared_hackrf(self) -> None:
        """After a connection changed: the transmitter must not hold a HackRF the receiver needs, and the other way
        round it gets the real one back."""
        tb = self.tx.tb
        if tb is None or self._hd_on_air or self.keyed:
            return
        parked = self._shared_hackrf()
        if isinstance(tb.device, half_duplex.ParkedHackRF) != parked:
            await self._rebuild_tx(parked)

    async def _close_tx(self) -> dict | None:
        """_tx_lock held: release the TX device, keeping what a new flowgraph needs (None: there was none)."""
        tb, self.tx.tb = self.tx.tb, None
        if tb is None:
            return None
        secondary = dict(tb.web_trx_secondary_power)  # the RF amp stays as chosen across a swap
        await asyncio.to_thread(tb.shutdown_safe)
        return secondary

    async def _open_tx(self, parked: bool, secondary: dict | None) -> None:
        """_tx_lock held."""
        mode, params = self.tx.mode, dict(self.tx.mode_params)
        if secondary is None or not mode:
            return
        tb = await asyncio.to_thread(self._build_tx, mode, params, parked)
        try:
            await asyncio.to_thread(_apply_tx_params, tb, mode, params,
                                    params.get("alias") or self.station.get("call", ""))
            for name, value in secondary.items():
                await asyncio.to_thread(tb.set_secondary_power, name, value)
                tb.web_trx_secondary_power[name] = value
        except Exception:
            await asyncio.to_thread(tb.shutdown_safe)
            raise
        if self.tx.mode != mode:  # E-STOP while the device changed hands
            await asyncio.to_thread(tb.shutdown_safe)
            return
        self.tx.tb = tb

    async def _transmit_instead(self) -> None:
        """Half duplex, _tx_lock held: the receiver lets go of the HackRF, the transmitter opens it."""
        if self._hd_on_air:
            return
        self._hd_on_air = True
        async with self._rx_lock:
            await self._teardown_rx()
        await self._emit_event("rx_paused", {"paused": True})
        await self._open_tx(False, await self._close_tx())

    async def _receive_again(self) -> None:
        """Half duplex: back to receive. Safe to call at any time."""
        async with self._tx_lock:
            if not self._hd_on_air or self.keyed:
                return
            secondary = await self._close_tx()  # first: the HackRF must be free for the receiver
            self._hd_on_air = False
            if self.rx.connection is not None and self.rx.mode:
                try:
                    await self._select_rx_mode(self.rx.mode, self.rx.mode_params)
                except SessionError:
                    logger.exception("the receiver did not come back after the transmission")
            await self._open_tx(self._shared_hackrf(), secondary)
            await self._emit_event("rx_paused", {"paused": False})

    def _check_series_possible(self) -> None:
        if self._shared_hackrf():
            raise SessionError("tx: a series needs to receive between its slots, which one HackRF for both directions "
                               "can't do -- use a second receiver", code="half_duplex")

    def _check_dmr_channel(self) -> None:
        """DMR is only sent in direct mode; the receiver knows whether a repeater is on the channel."""
        decoder = getattr(self.rx.tb, "dmr_decoder", None)
        if self.rx.mode == "dmr" and decoder is not None and any(s.get("repeater") for s in decoder.status):
            raise SessionError("dmr: a repeater is on the channel; only direct mode can be sent", code="dmr_repeater")

    def _cancel_tx_tasks(self) -> None:
        for task in (self._unkey_task, self._watchdog_task):
            if task is not None:
                task.cancel()
        self._unkey_task = self._watchdog_task = None

    async def _key(self) -> None:
        try:
            await self._key_now()
        finally:
            if self._hd_on_air and not self.keyed:  # refused, failed or released before it was on the air
                self._keying = False
                await asyncio.shield(self._receive_again())

    async def _key_now(self) -> None:
        if self.tx.device_type == "espdr" and (not self._espdr_ready or self._espdr_switching is not None):
            raise SessionError("tx: prepare the ESP32-S3 for transmitting first", code="espdr_not_prepared")
        async with self._tx_lock:
            tb = self.tx.tb
            mode = self.tx.mode
            if tb is None or mode is None:
                raise SessionError("tx: not connected or no mode selected", code="not_connected", direction="tx")
            if self.keyed:
                return
            if mode == "dmr":
                self._check_dmr_channel()  # before a shared HackRF's receiver goes away
            if self._shared_hackrf():
                releases = self._ptt_releases
                self._mic_buffer.clear()
                self._keying = True  # keep what the microphone delivers while the HackRF changes hands
                await self._transmit_instead()
                tb = self.tx.tb
                if self._ptt_releases != releases or tb is None or self.tx.mode != mode:
                    return
            if mode in DV_MODES:  # the callsign comes from the station data, which can change after select_mode
                try:
                    await asyncio.to_thread(_apply_tx_params, tb, mode, self.tx.mode_params, self.station.get("call", ""))
                except ValueError as e:
                    raise SessionError(f"tx: invalid {mode} parameters: {e}") from e
            if mode == "aprs":  # the station data can change after select_mode
                await asyncio.to_thread(tb.set_aprs, **_aprs_settings(self.station, self.tx.mode_params, self._aprs_ack,
                                                                      self._aprs_message_number + 1))
            meshcore_info = None
            if mode == "meshcore":  # the station data and the channel keys can change after select_mode
                await asyncio.to_thread(tb.set_meshcore_message, **self._meshcore_settings())
                ok, message, meshcore_info = await asyncio.to_thread(tb.prepare_meshcore_tx)
                if not ok:  # every refusal before any RF action
                    raise SessionError(f"meshcore: {message}")
            problem = _tx_problem(tb, mode)
            if problem:
                raise SessionError(f"{mode}: {problem}")
            if not self._hd_on_air:  # else it was cleared before the swap and already holds the first words
                self._mic_buffer.clear()
            self._over_stats = _new_over_stats()
            # Accept mic audio while the device is still keying up (Pluto: LO
            # relock), so the first syllable isn't dropped.
            self._keying = True
            try:
                await asyncio.to_thread(tb.key_ptt)
            except ValueError as e:  # a refusal from the flowgraph, before any RF
                raise SessionError(str(e)) from e
            except Exception:
                # It may have failed with PTT already down.
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(tb.device.force_safe_state)
                raise
            finally:
                self._keying = False
            if self.tx.tb is not tb:
                # E-STOP while key_ptt() ran in its thread: estop()'s shutdown_safe() may have finished before it.
                try:
                    await asyncio.to_thread(tb.shutdown_safe)
                except Exception:
                    logger.exception("shutdown_safe() after an E-STOP during keying failed")
                return
            self.keyed = True
            self._keyed_at = self._last_mic_at = time.monotonic()
        await self._emit_event("keyed", {"mode": mode})
        if mode == "meshcore":
            used_s, budget_s = tb.meshcore_duty_status()
            await self._emit_event("meshcore_sent", {
                **self._meshcore_row(meshcore_info["summary"]), "airtime_s": round(meshcore_info["airtime_s"], 3),
                "duty_used_s": round(used_s, 1), "duty_budget_s": round(budget_s, 1),
            })
            self._unkey_task = asyncio.create_task(self._auto_unkey_after(tb.meshcore_hold_s))
        elif mode == "jtty":
            r = tb.jtty_rendered
            self._jtty_state.add_sent(r.text, tb.jtty_tone_hz)
            await self._emit_event("jtty_sent", {"text": r.text, "frames": len(r.frames), "duration_s": round(tb.jtty_duration_s, 2),
                                                 "substituted": r.substituted, "messages": self._jtty_state.take_changed()})
            self._unkey_task = asyncio.create_task(self._auto_unkey_after(tb.jtty_hold_s))
        elif mode == "aprs":
            if tb.aprs_kind == "message":
                self._aprs_message_number += 1
            await self._emit_event("aprs_sent", {**aprs_codec.summarize(aprs_codec.parse_frame(tb.aprs_frame)),
                                                 "duration_s": round(tb.aprs_duration_s, 3), "automatic": self._aprs_ack is not None,
                                                 "early_s": round(tb.aprs_sent_early_s)})
            self._unkey_task = asyncio.create_task(self._auto_unkey_after(tb.aprs_hold_s))
        elif mode == "pocsag":
            await self._emit_event("pocsag_message", {
                "direction": "tx", "ric": self.tx.mode_params.get("ric"),
                "text": self.tx.mode_params.get("text", ""), "duration_s": round(tb.pocsag_duration_s, 3),
            })
            self._unkey_task = asyncio.create_task(self._auto_unkey_after(tb.pocsag_hold_s))
        elif mode in ONE_SHOT_TX_MODES:
            # The rendered duration is only known after key_ptt() (it renders there).
            duration_s = {"rtty": tb.rtty_duration_s, "psk31": tb.psk31_duration_s}.get(mode, tb.digitext_duration_s)
            await self._emit_event("tx_text", {
                "mode": mode, "text": self.tx.mode_params.get("text", ""), "duration_s": round(duration_s, 2),
            })
            self._unkey_task = asyncio.create_task(self._auto_unkey_after(duration_s + ONE_SHOT_TAIL_S))
        else:
            self._watchdog_task = asyncio.create_task(self._audio_watchdog())

    # -- FT8 transmit series (docs/FT8_PLAN.md 4.3) --

    def _ft8_armed(self) -> bool:
        return self._ft8_series is not None and self._ft8_series.armed

    async def _cancel_ft8(self, reason: str, device_safe: bool = False) -> None:
        """device_safe=False waits for the series to unkey, which needs the TX
        lock -- never call it while holding that lock."""
        series, self._ft8_series = self._ft8_series, None
        if series is not None:
            await series.cancel(reason, device_safe=device_safe)

    async def _arm_ft8(self) -> None:
        self._check_series_possible()
        if self._ft8_armed():
            return
        async with self._tx_lock:
            tb = self.tx.tb
            if tb is None or self.tx.mode != "ft8":
                raise SessionError("tx: not connected or no mode selected", code="not_connected", direction="tx")
            if self.keyed:
                return
            params = dict(self.tx.mode_params)
            text = ft8_series.compose_text(self.station, params)
            if not text:
                raise SessionError("ft8: no message (station callsign or DX callsign missing)")
            await asyncio.to_thread(tb.set_ft8_text, text)
            problem = _tx_problem(tb, "ft8")
            if problem:
                raise SessionError(f"ft8: {problem}")
            await asyncio.to_thread(tb.prepare_ft8)  # synthesize now, not in the seconds before the slot

        async def key(start_at: float) -> float:
            async with self._tx_lock:
                if series.cancelled:  # cancelled while waiting for the lock: never key
                    raise SessionError("ft8: series cancelled")
                if self.tx.tb is not tb:
                    raise SessionError("tx: flowgraph was rebuilt, series ends")
                await asyncio.to_thread(tb.prepare_ft8)  # no-op unless the message changed
                tb.ft8_start_at = start_at  # Ft8TimedSource sends silence up to here
                try:
                    await asyncio.to_thread(tb.key_ptt)
                except ValueError as e:  # a refusal from the flowgraph, before any RF
                    raise SessionError(str(e)) from e
                if self.tx.tb is not tb:
                    # E-STOP while key_ptt() ran in its thread: estop()'s shutdown_safe()
                    # may have finished before it -- force the safe state once more.
                    try:
                        await asyncio.to_thread(tb.shutdown_safe)
                    except Exception:
                        logger.exception("shutdown_safe() after an E-STOP during FT8 keying failed")
                    return 0.0
                self.keyed = True
                self._keyed_at = time.monotonic()
                hold_s = tb.ft8_hold_s
                late_s = getattr(tb, "ft8_late_s", None)
            if late_s is not None:
                await self._emit_event("error", {"message": f"tx: FT8 not sent, the transmitter was only ready "
                                                            f"{late_s:.1f} s after the start time"})
                return hold_s  # 0: unkeyed at once
            await self._emit_event("keyed", {"mode": "ft8", "text": text})
            await self._emit_event("tx_text", {"mode": "ft8", "text": text,
                                               "duration_s": round(tb.ft8_duration_s, 2)})
            return hold_s

        series = ft8_series.Ft8Series(
            plan=_plan_ft8, key=key, unkey=self._unkey, emit=self._emit_event,
            parity=params["slot"], count=params["repeat_count"], parity_of=tx_ft8.slot_parity)
        self._ft8_series = series
        series.start()

    # -- JS8 transmit (pluto-tx docs/JS8_PLAN.md J6): the frames of one message in consecutive periods --

    def _js8_armed(self) -> bool:
        return self._js8_series is not None and self._js8_series.armed

    async def _cancel_js8(self, reason: str, device_safe: bool = False) -> None:
        """device_safe=False waits for the series to unkey, which needs the TX lock -- never call it while
        holding that lock."""
        series, self._js8_series = self._js8_series, None
        if series is not None:
            await series.cancel(reason, device_safe=device_safe)

    async def _arm_js8(self) -> None:
        """PTT in JS8: the message of the TX mode parameters."""
        params = dict(self.tx.mode_params or {})
        try:
            frames, text = await asyncio.to_thread(js8_series.build_message, self.station, params)
        except (ValueError, KeyError) as e:
            raise SessionError(f"js8: {e}") from e
        if await self._arm_js8_frames(params, frames, text, auto=False) and self._js8_auto is not None:
            self._js8_auto.note_manual_tx(text)

    async def _js8_auto_send(self, text: str, offset_hz: float) -> None:
        """JS8 automation (J9): send this text like a typed message, on the TX mode's device and speed."""
        params = dict(self.tx.mode_params or {})
        params["offset_hz"] = float(offset_hz)
        try:
            frames, shown = await asyncio.to_thread(js8_series.build_text, self.station, text, params["submode"])
        except (ValueError, KeyError) as e:
            raise SessionError(f"js8: {e}") from e
        if not await self._arm_js8_frames(params, frames, shown, auto=True):
            raise SessionError("js8: transmitter busy")

    def _js8_tx_state(self) -> dict:
        params = self.tx.mode_params or {}
        ready = self.tx.tb is not None and self.tx.mode == "js8"
        return {"ready": ready, "busy": self.keyed or self._keying or self._js8_armed(),
                "offset_hz": float(params.get("offset_hz", 1500.0)),
                "submode": tx_js8.submode_from_name(params["submode"]) if ready and "submode" in params else None}

    async def js8_automation_request(self, action: str, params: dict) -> None:
        if self._js8_auto is None:
            raise SessionError("JS8 automation is not available")
        await self._js8_auto.request(action, params)

    def operator_activity(self) -> None:
        if self._js8_auto is not None:
            self._js8_auto.operator_active()

    def operator_gone(self) -> None:
        if self._aprs_auto_ack:  # nothing sends for an operator who is not there any more
            asyncio.get_running_loop().create_task(self._set_aprs_auto_ack(False, "operator_gone"))
        if self._js8_auto is not None:
            self._js8_auto.operator_gone()

    async def _arm_js8_frames(self, params: dict, frames: list, text: str, auto: bool) -> bool:
        """Arm one JS8 message (its frames in consecutive periods) -> False if one is already armed."""
        if self._js8_armed():
            return False  # at most one message at a time
        self._check_series_possible()
        async with self._tx_lock:
            tb = self.tx.tb
            if tb is None or self.tx.mode != "js8":
                raise SessionError("tx: not connected or no mode selected", code="not_connected", direction="tx")
            if self.keyed:
                return False
            submode = tx_js8.submode_from_name(params["submode"])
            await asyncio.to_thread(tb.set_js8_message, frames, submode, params["offset_hz"])
            tb.ft8_drift_comp_enabled = bool(params["drift_comp"])
            problem = _tx_problem(tb, "js8")
            if problem:
                raise SessionError(f"js8: {problem}")
            await asyncio.to_thread(tb.prepare_js8)

        def plan(now: float) -> list:
            return tx_js8.plan_frames(now, submode, len(frames), key_early_s=tx_config.JS8_KEY_EARLY_S,
                                      late_max_s=tx_config.JS8_LATE_START_MAX_S,
                                      rekey_early_s=tx_config.JS8_REKEY_EARLY_S)

        async def key(i: int, start_at: float) -> float:
            async with self._tx_lock:
                if series.cancelled:  # cancelled while waiting for the lock: never key
                    raise SessionError("js8: message cancelled")
                if self.tx.tb is not tb:
                    raise SessionError("tx: flowgraph was rebuilt, message ends")
                if i == 0:
                    tb.js8_start_at = start_at  # the flowgraph places every later frame from here
                if self._js8_auto is not None:  # half duplex: the automation ignores what we hear meanwhile
                    self._js8_auto.note_own_frame(start_at, submode)
                try:
                    await asyncio.to_thread(tb.key_ptt)
                except ValueError as e:  # a refusal from the flowgraph, before any RF
                    raise SessionError(str(e)) from e
                if self.tx.tb is not tb:
                    # E-STOP while key_ptt() ran in its thread: force the safe state once more.
                    try:
                        await asyncio.to_thread(tb.shutdown_safe)
                    except Exception:
                        logger.exception("shutdown_safe() after an E-STOP during JS8 keying failed")
                    return 0.0
                self.keyed = True
                self._keyed_at = time.monotonic()
                hold_s = tb.js8_hold_s
            await self._emit_event("keyed", {"mode": "js8", "text": text, "frame": i + 1, "of": len(frames)})
            if i == 0:
                await self._emit_event("tx_text", {
                    "mode": "js8", "text": text, "frames": len(frames),
                    "duration_s": round(tx_js8.transmission_time_s(len(frames), submode), 2)})
            return hold_s

        async def abort() -> None:
            if self.tx.tb is tb:
                await asyncio.to_thread(tb.js8_cancel)

        series = js8_series.Js8Series(
            plan=plan, key=key, unkey=self._unkey, abort=abort, emit=self._emit_event, count=len(frames),
            info={"text": text, "speed": params["submode"], "offset_hz": params["offset_hz"], "auto": auto})
        self._js8_series = series
        series.start()
        return True

    async def _auto_unkey_after(self, seconds: float) -> None:
        """Same self-cancellation trap as SimBackend._auto_unkey_after (see
        docs/DEBUGGING.md): clear the task reference before unkeying."""
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            return
        self._unkey_task = None
        await self._unkey()

    async def _audio_watchdog(self) -> None:
        """While keyed in a voice mode: unkey if the browser stops sending
        microphone audio (closed tab, dropped network -- otherwise the
        transmitter would sit on an open carrier) or the time-out timer
        runs out. Reports jitter-buffer stats once a second."""
        last_report = 0.0
        try:
            while self.keyed:
                await asyncio.sleep(0.2)
                now = time.monotonic()
                reason = None
                if now - self._last_mic_at > MIC_SILENCE_UNKEY_S:
                    reason = f"no microphone audio for {MIC_SILENCE_UNKEY_S:g} s"
                elif now - self._keyed_at > self._tx_timeout_s:
                    reason = f"time-out timer ({self._tx_timeout_s:g} s)"
                if reason:
                    self._watchdog_task = None
                    await self._emit_event("error", {"message": f"tx: unkeyed automatically -- {reason}"})
                    await self._unkey()
                    return
                if now - last_report >= 1.0:
                    last_report = now
                    await self._emit_event("tx_audio", self._tx_audio_stats())
        except asyncio.CancelledError:
            return

    async def _unkey(self) -> None:
        await self._unkey_now()
        if self._hd_on_air and not self.keyed:
            # Shielded: a second "PTT off" cancels the task this may run in.
            await asyncio.shield(self._receive_again())

    async def _unkey_now(self) -> None:
        async with self._tx_lock:
            if not self.keyed:
                return
            self.keyed = False
            tb = self.tx.tb
            if tb is not None:
                try:
                    await asyncio.to_thread(tb.unkey_ptt)
                except Exception:
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(tb.device.force_safe_state)
                    raise
                if self.tx.mode in ("dmr", "dstar", "c4fm"):
                    # The end of the superframe and the terminator, then RF down -- pluto_cli.runtime._tail_wait_tx().
                    deadline = time.monotonic() + tx_config.DV_TAIL_TIMEOUT_S
                    while not tb.dv_done and time.monotonic() < deadline:
                        await asyncio.sleep(0.02)
                    await asyncio.sleep(tx_config.DV_DRAIN_S)
                    await asyncio.to_thread(tb.finish_unkey_dv)
                elif self.tx.mode == "m17":
                    # EOT tail, then RF down -- pluto_cli.runtime._tail_wait_tx().
                    await asyncio.sleep(tx_config.M17_EOT_HOLD_S)
                    await asyncio.to_thread(tb.finish_unkey_m17)
                elif self.tx.mode == "rade" and getattr(tb, "rade_eoo_enabled", False):
                    await asyncio.sleep(tb.rade_eoo_hold_s)
                    await asyncio.to_thread(tb.finish_unkey_rade)
            if self.tx.mode not in ONE_SHOT_TX_MODES:
                stats = self._tx_audio_stats()
                logger.warning("tx over done: %s", stats)
                await self._emit_event("tx_audio", {**stats, "final": True})
            self._mic_buffer.clear()
        await self._emit_event("unkeyed", {"mode": self.tx.mode})

    def _tx_audio_stats(self) -> dict:
        """Per-over microphone diagnostics: what the browser delivered
        (audio seconds vs. wall-clock seconds, largest gap between frames)
        and what the jitter buffer had to do about it."""
        st = self._over_stats
        wall_s = (self._last_mic_at - st["first_at"]) if st["frames"] > 1 else 0.0
        tb = self.tx.tb
        return {
            "compressor_gr_db": round(tb.compressor.gain_reduction_db(), 1) if tb is not None else None,
            "buffer_ms": round(self._mic_buffer.buffered_s * 1000),
            "underruns": self._mic_buffer.underruns,
            "dropped_ms": round(self._mic_buffer.dropped_samples / tx_config.AUDIO_RATE * 1000),
            "frames": st["frames"], "audio_s": round(st["seconds"], 2), "wall_s": round(wall_s, 2),
            "max_gap_ms": round(st["max_gap_s"] * 1000), "rate_hz": st["rate_hz"],
        }

    # -- helpers --

    def _state(self, direction: str) -> _Direction:
        if direction == "tx":
            return self.tx
        if direction == "rx":
            return self.rx
        raise SessionError(f"unknown direction '{direction}'")

    def _device_cls(self, direction: str, device_type: str):
        self._state(direction)
        allowed = RX_DEVICE_TYPES if direction == "rx" else TX_DEVICE_TYPES
        if device_type not in allowed:
            raise SessionError(f"unknown {direction} device type '{device_type}'")
        registry = rx_devices.DEVICE_REGISTRY if direction == "rx" else tx_devices.DEVICE_REGISTRY
        return registry[device_type]


def _load_tx_powers(gains: dict, device_type: str | None) -> dict:
    """Saved TX powers per device, capped after a restart: the TX never
    starts above the device's safe default (Pluto: -20 dB attenuation), a
    lower saved power is kept. A plain "power" from before per-device
    storage belongs to the device that was selected when it was saved.
    Pops both keys from `gains`."""
    powers = dict(gains.pop("power_by_device", None) or {})
    legacy = gains.pop("power", None)
    if legacy is not None and device_type and device_type not in powers:
        powers[device_type] = legacy
    out = {}
    for dev, value in powers.items():
        if dev in tx_devices.DEVICE_REGISTRY:
            out[dev] = min(float(value), tx_devices.DEVICE_REGISTRY[dev].default_power_ceiling)
    return out


def _supports_direct_sampling(device_type: str | None) -> bool:
    return bool(device_type) and getattr(rx_devices.DEVICE_REGISTRY[device_type], "supports_direct_sampling", False)


def _fixed_tune_hz(mode: str | None, params: dict | None) -> float | None:
    """The frequency a mode holds the tuner at, if it does. MeshCore's depends on its preset."""
    if mode == "meshcore":
        return rx_config.MESHCORE_PRESETS[(params or {}).get("preset", 0)].frequency_hz
    return rx_config.fixed_tune_frequency(mode)


def _rx_silent(mode: str | None) -> bool:
    """Data modes: nothing to send to a loudspeaker or browser."""
    return mode == "meshcore" or rx_config.fixed_tune_frequency(mode) is not None


def _rx_mode_available(mode: str) -> bool:
    if mode == "meshcore":
        return RX_MESHCORE_AVAILABLE
    if mode == "ft8":
        return bool(ft8_rx_backends())
    if mode == "js8":
        return JS8_AVAILABLE and bool(js8_rx_backends())
    if mode == "jtty":
        return jtty_codec.available()
    return {"m17": RX_M17_AVAILABLE, "rade": RX_RADE_AVAILABLE, "dmr": RX_DMR_AVAILABLE,
            "dstar": RX_DSTAR_AVAILABLE, "c4fm": RX_C4FM_AVAILABLE}.get(mode, True)


def _crop_to_usable(row, offset_hz: float, span_hz: float, usable_hz: float):
    """The part of a spectrum row that a narrow device really receives. `row` covers span_hz around offset_hz (from the
    device's frequency); -> (row, offset, span) of its overlap with +-usable_hz/2. A view beside it stays as it is."""
    first = offset_hz - span_hz / 2
    low, high = max(first, -usable_hz / 2), min(first + span_hz, usable_hz / 2)
    bin_hz = span_hz / len(row)
    i0, i1 = round((low - first) / bin_hz), round((high - first) / bin_hz)
    if i1 - i0 < 2 or (i0, i1) == (0, len(row)):
        return row, offset_hz, span_hz
    return row[i0:i1], first + (i0 + i1) / 2 * bin_hz, (i1 - i0) * bin_hz


def _frequency_family(device_type: str, device_cls) -> str:
    if _frequency_range(device_cls) is None:
        return "radio"
    return "13cm" if device_type == "espdr" else "sdr"


def _frequency_range(device_cls) -> list | None:
    """None: the program cannot tune this device (a radio tuned by hand)."""
    low, high = device_cls.frequency_range_hz
    return [low, high] if high else None


def _has_power(device_cls) -> bool:
    return any(stage.max_value > stage.min_value for stage in device_cls.power_stages)


def _is_audio_only(tb) -> bool:
    return getattr(tb, "audio_only", False) is True


def _device_receives(device_type: str, mode: str) -> bool:
    if mode not in WEB_DEVICE_MODES.get(device_type, (mode,)):
        return False
    supported = rx_devices.DEVICE_REGISTRY[device_type].supported_rx_modes
    return supported is None or mode in supported


def _device_sends(device_type: str, mode: str) -> bool:
    if mode not in WEB_DEVICE_MODES.get(device_type, (mode,)):
        return False
    return tx_devices.DEVICE_REGISTRY[device_type].supports_mode(PlutoTxFlowgraph.MODE_NAMES[TX_MODES[mode]])


def _tx_mode_available(mode: str) -> bool:
    return {"m17": TX_M17_AVAILABLE, "rade": TX_RADE_AVAILABLE, "dmr": TX_DMR_AVAILABLE, "ft8": TX_FT8_AVAILABLE,
            "dstar": TX_DSTAR_AVAILABLE, "c4fm": TX_C4FM_AVAILABLE,
            "js8": JS8_AVAILABLE, "meshcore": TX_MESHCORE_AVAILABLE, "jtty": jtty_codec.available()}.get(mode, True)


def _js8_rx_submodes(name: str) -> tuple:
    if name == "all":
        return tuple(sorted(tx_js8.SPEEDS.values()))
    return (tx_js8.submode_from_name(name),)


def _js8_message_event(m) -> dict:
    return {"id": m.id, "speed": tx_js8.speed_info(m.submode)["name"].lower(),
            "utc": time.strftime("%H%M%S", time.gmtime(m.first_slot)), "first_slot": m.first_slot,
            "last_slot": m.last_slot, "freq_hz": round(m.freq_hz), "snr_db": round(m.snr_db),
            "sender": m.sender, "to": m.to, "text": m.text, "closed": m.closed,
            "complete": m.complete and not m.incomplete, "incomplete": m.incomplete}


def _plan_ft8(now: float, parity: str) -> tuple[float, float]:
    """(key_at, start_at) for the next transmission -- pluto-tx' own planner and timing."""
    return tx_ft8.plan_transmission(now, parity, tx_config.FT8_KEY_EARLY_S, tx_config.FT8_START_IN_SLOT_S,
                                    tx_config.FT8_LATE_START_MAX_S)


def _new_over_stats() -> dict:
    return {"frames": 0, "seconds": 0.0, "first_at": 0.0, "max_gap_s": 0.0, "rate_hz": None}


def _resolve_connection(device_cls, connection: str) -> str:
    """pluto_cli.runtime.resolve_connection(), minus the CLI's None handling:
    empty means the device class's own default."""
    connection = (connection or "").strip()
    if not connection:
        return device_cls.DEFAULT_CONNECTION
    if device_cls.connection_kind == "uri":
        return normalize_uri(connection)
    return connection


def _rx_gain_info(device_cls) -> dict:
    """What the frontend needs to build the gain controls for a device."""
    return {
        "agc_modes": list(device_cls.agc_modes),
        "default_gain_mode": device_cls.default_gain_mode,
        "stages": [
            {"name": g.name, "label": g.label, "kind": g.kind, "min": g.min_value, "max": g.max_value,
             "step": g.step, "unit": g.unit, "default": g.default_value, "controls_agc": g.controls_agc}
            for g in device_cls.gain_stages
        ],
    }


def _check_rx_gain(device_type: str | None, name: str, value):
    if device_type is None:
        raise SessionError("rx: select a device first")
    device_cls = rx_devices.DEVICE_REGISTRY[device_type]
    if name == "gain_mode":
        if value not in device_cls.agc_modes:
            raise SessionError(f"gain_mode must be one of {list(device_cls.agc_modes)} for {device_type}")
        return value
    stage = next((g for g in device_cls.gain_stages if f"stage:{g.name}" == name), None)
    if stage is None:
        raise SessionError(f"{device_type} has no gain stage '{name[6:]}'")
    if stage.kind == "bool":
        return bool(value)
    value = float(value)
    if not stage.min_value <= value <= stage.max_value:
        raise SessionError(f"{stage.label} must be within {stage.min_value:g}..{stage.max_value:g} {stage.unit}")
    return value


def _rx_gain_build_args(device_cls, gains: dict):
    """Saved gain settings -> AdvancedRxFlowgraph(gain_mode, manual_gain_db,
    gain_values). Settings saved for another device type are ignored."""
    mode = gains.get("gain_mode")
    if mode not in device_cls.agc_modes:
        mode = device_cls.default_gain_mode or rx_config.DEFAULT_GAIN_MODE
    manual_gain_db = rx_config.DEFAULT_MANUAL_GAIN_DB
    gain_values = {}
    for g in device_cls.gain_stages:
        value = gains.get(f"stage:{g.name}")
        if value is None:
            continue
        if g.controls_agc:
            manual_gain_db = float(value)
        else:
            gain_values[g.name] = bool(value) if g.kind == "bool" else float(value)
    agc_stage = next((g for g in device_cls.gain_stages if g.controls_agc), None)
    if agc_stage is not None and f"stage:{agc_stage.name}" not in gains:
        manual_gain_db = agc_stage.default_value
    return mode, manual_gain_db, gain_values or None


def _apply_rx_gain(tb, name: str, value) -> None:
    if name == "gain_mode":
        tb.set_gain_mode(value)
    elif name.startswith("stage:"):
        stage = next(g for g in tb.device.gain_stages if g.name == name[6:])
        if stage.controls_agc:
            tb.set_manual_gain(float(value))
        else:
            tb.device.set_gain(stage.name, value)
    elif _is_audio_only(tb) and name in ("fft_zoom", "fft_avg", "fft_size", "freq_correction_ppm"):
        pass  # no waterfall, no oscillator
    elif name == "fft_zoom":
        tb.set_fft_zoom(max(1, min(int(value), FFT_ZOOM_MAX)))
    elif name == "fft_avg":
        tb.set_fft_avg_count(max(1, min(int(value), FFT_AVG_MAX)))
    elif name == "freq_correction_ppm":
        tb.set_frequency_correction_ppm(float(value))
    elif name == "squelch_db":
        pass  # read live by _squelch_loop
    elif name == "fft_size":
        if int(value) not in rx_config.FFT_SIZE_PRESETS:
            raise SessionError(f"fft_size must be one of {rx_config.FFT_SIZE_PRESETS}")
        tb.set_fft_size(int(value))
    else:
        raise SessionError(f"unknown rx gain '{name}'")


def _check_tx_setting(name: str, value):
    spec = TX_SETTINGS.get(name)
    if spec is None:
        raise SessionError(f"unknown tx setting '{name}'")
    default, _setter, lo, hi = spec
    if isinstance(default, bool):
        return bool(value)
    value = float(value)
    if not lo <= value <= hi:
        raise SessionError(f"{name} must be within {lo}..{hi}")
    return value


def _apply_tx_setting(tb, name: str, value) -> None:
    getattr(tb, TX_SETTINGS[name][1])(value)


def _apply_tx_gain(tb, name: str, value) -> None:
    if name == "power":
        tb.set_target_power(value)
    elif name == "freq_correction_ppm":
        tb.device.set_frequency_correction_ppm(float(value))
    else:
        raise SessionError(f"unknown tx gain '{name}'")


def _aprs_settings(station_data: dict, params: dict, ack: tuple[str, str] | None, number: int) -> dict:
    """The flowgraph's APRS settings at key time; `ack` (addressee, message number) answers a message instead."""
    center = station.locator_center(station_data.get("locator", ""))
    path = () if params["path"] == "none" else tuple(params["path"].split(","))
    settings = {"callsign": station_data.get("call", ""), "path": path, "lat": center[0] if center else None,
                "lon": center[1] if center else None, "symbol": params["symbol"], "comment": params["comment"]}
    if ack is not None:
        return {**settings, "kind": "ack", "to": ack[0], "text": "", "message_id": ack[1]}
    return {**settings, "kind": params["kind"], "to": params["to"], "text": params["text"], "message_id": str(number)}


def _apply_tx_params(tb, mode: str, params: dict, alias: str = "") -> None:
    # params are already validated/normalised by modes.normalize_params().
    if mode == "meshcore":
        tb.set_meshcore_preset(params["preset"])  # the rest is set at key time, see _meshcore_settings()
    elif mode == "jtty":
        tb.set_jtty(params["text"], params["tone_hz"])
        tb.ft8_drift_comp_enabled = bool(params["drift_comp"])
    elif mode == "pocsag":
        _apply_pocsag_params(tb, params)
    elif mode == "rtty":
        tb.set_rtty_text(params.get("text", ""))
        tb.set_rtty_mark_hz(params["mark_hz"])
        tb.set_rtty_shift_hz(params["shift_hz"])
        tb.set_rtty_baud_rate(params["baud"])
        tb.set_rtty_reverse(params["reverse"])
    elif mode == "psk31":
        tb.set_psk31_text(params.get("text", ""))
        tb.set_psk31_tone_hz(params["tone_hz"])
    elif mode == "digitext":
        from pluto_tx import digitext

        tb.set_digitext_text(params.get("text", ""))
        tb.set_digitext_layout(digitext.LAYOUT_VERTICAL if params["layout"] == "vertical"
                               else digitext.LAYOUT_HORIZONTAL)
        tb.set_digitext_zoom(params["zoom"])
        tb.set_digitext_min_freq_hz(params["min_freq_hz"])
    elif mode == "rade":
        tb.set_rade_eoo_enabled(bool(params.get("eoo", False)))
    elif mode == "fm":
        # Already validated/normalised by modes.normalize_params().
        tb.set_fm_deviation(params.get("deviation_hz", tx_config.FM_DEVIATION_HZ))
        tb.set_fm_preemphasis(params.get("preemphasis", tx_config.FM_PREEMPH_DEFAULT))
        ctcss, dcs = params.get("ctcss_hz"), params.get("dcs")
        if ctcss:
            tb.set_subtone("ctcss", float(ctcss))
        elif dcs:
            tb.set_subtone("dcs", tx_dcs.parse_code(dcs))
        else:
            tb.set_subtone("off")
    elif mode == "ft8":
        # The message text is set when the series is armed (_arm_ft8): it is
        # built from the station data, which can change after select_mode.
        tb.set_ft8_tone_hz(params["offset_hz"])
        tb.ft8_drift_comp_enabled = bool(params["drift_comp"])
    elif mode == "js8":
        # The frames are built when the message is armed (_arm_js8), from the station data.
        tb.set_js8_tone_hz(params["offset_hz"])
        tb.ft8_drift_comp_enabled = bool(params["drift_comp"])
    elif mode == "dmr":
        tb.set_dmr_call(params["src_id"], params["dst_id"], params["color_code"], not params["private"], alias)
    elif mode == "dstar":
        tb.set_dstar_call(alias, params["ur"], params["rpt1"], params["rpt2"], params["suffix"], params["text"])
    elif mode == "c4fm":
        tb.set_c4fm_call(alias, params["destination"], params["downlink"], params["uplink"], params["dgid"],
                         params["narrow"])
    elif mode == "m17":
        if "src_callsign" in params:
            tb.set_m17_src_callsign(str(params["src_callsign"]).strip().upper())
        if "dst_callsign" in params:
            tb.set_m17_dst_callsign(str(params["dst_callsign"]).strip().upper())


def _tx_problem(tb, mode: str) -> str | None:
    """Refusals before any RF action, like pluto_cli's preflight checks."""
    if mode == "pocsag":
        return tb.pocsag_problem()
    if mode == "aprs":
        return tb.aprs_problem()
    if mode == "jtty":
        return tb.jtty_problem()
    if mode == "ft8":
        return tb.ft8_problem()
    if mode == "js8":
        return tb.js8_problem()
    if mode == "m17" and not tb.m17_src_callsign:
        return "source callsign is empty"
    if mode == "dmr" and not tb.dmr_encoder.transmitter.ready:
        return dmr_codec.NO_ID
    if mode in DV_MODES and not getattr(tb, f"{mode}_encoder").transmitter.ready:
        return "no callsign: enter it in the station data"
    if mode in ("rtty", "psk31", "digitext") and not getattr(tb, f"{mode}_text").strip():
        return "text is empty"
    return None


def _power_info(tb) -> dict | None:
    """None: the device has no power control."""
    stage = tb.device.primary_stage
    if not _has_power(type(tb.device)):
        return None
    return {
        "label": stage.label, "unit": stage.unit, "min": stage.min_value,
        "ceiling": tb.power_ceiling, "value": tb.target_power,
        "max": stage.max_value, "default_ceiling": type(tb.device).default_power_ceiling,
        # Further switchable stages (HackRF: RF amp +14 dB), current value from
        # what Web-TRX set on this flowgraph -- else the stage's off value.
        "secondary": [
            {"name": p.name, "label": p.label, "kind": p.kind, "min": p.min_value, "max": p.max_value,
             "unit": p.unit,
             "value": getattr(tb, "web_trx_secondary_power", {}).get(p.name, p.off_value)}
            for p in tb.device.power_stages if not p.is_primary
        ],
    }


def _apply_pocsag_params(tb, params: dict) -> None:
    if "ric" in params:
        tb.set_pocsag_ric(int(params["ric"]))
    if "text" in params:
        tb.set_pocsag_text(str(params["text"]))
    if "function" in params:
        tb.set_pocsag_function(int(params["function"]))
    if "baud" in params:
        tb.set_pocsag_baud(int(params["baud"]))
    if "charset" in params:
        tb.set_pocsag_charset(str(params["charset"]))


def _stop_flowgraph(tb) -> None:
    if isinstance(tb, PlutoTxFlowgraph):
        tb.shutdown_safe()
    else:
        tb.shutdown()


def _json_safe(value):
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, bytes):
        return value.hex()
    if hasattr(value, "tolist"):
        return value.tolist()
    return value


def _snapshot_direction(st: _Direction, keyed: bool) -> dict:
    return {
        "radio_freq": st.radio_freq,
        "device_type": st.device_type,
        "connection": st.connection,
        "mode": st.mode,
        "mode_params": dict(st.mode_params),
        "freq_hz": st.freq_hz,
        "gains": dict(st.gains),
        "keyed": keyed,
    }
