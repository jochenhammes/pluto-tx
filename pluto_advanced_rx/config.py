"""Shared constants for the PlutoSDR advanced RX app.

Deliberately its own, independent set of RX-tuning values -- free to diverge
from pluto_tx's own TX-tuning values without risking that app. Only
genuinely generic, non-RX-specific constants/helpers are re-exported from
pluto_tx.config (bandplan/URI helpers, M17 PHY constants that the RX demod
chain must match exactly).
"""
import math

from gnuradio.fft import window

from pluto_tx.config import DEFAULT_URI, DE_AMATEUR_BANDS_HZ, in_amateur_band, normalize_uri  # noqa: F401 (re-exported)
# M17 PHY constants -- genuinely generic (not TX-specific): the RX demod
# chain (flowgraph.py's M17 branch) must use the EXACT same symbol rate/
# RRC shape/deviation the TX side encodes with, so these are re-exported
# rather than duplicated, matching the reasoning above.
from pluto_tx.config import (  # noqa: F401 (re-exported)
    M17_CODEC2_RATE, M17_SYMBOL_RATE, M17_RRC_ALPHA, M17_RRC_NTAPS, M17_RRC_SPS,
    M17_BASEBAND_RATE, M17_DEVIATION_HZ, M17_DEFAULT_DST_CALLSIGN, M17_CALLSIGN_MAX_LEN,
)
# Baseband mode's deviation -- genuinely generic, same reasoning as the M17
# constants above: the RX demod chain (flowgraph.py's Baseband branch) must
# use the SAME deviation the TX side modulates with, or a default-settings
# receiver won't correctly capture a default-settings transmission.
# LoRa/Meshtastic presets + the PHY framing constants the TX chain encodes
# with -- the RX decoder must use the exact same values, so re-exported
# rather than duplicated (same reasoning as the M17 constants above).
from pluto_tx.config import (  # noqa: F401 (re-exported)
    LORA_PRESETS, MESHTASTIC_PRESETS, MESHCORE_PRESETS,
    MESHTASTIC_PREAMBLE_LEN, MESHTASTIC_SYNC_SYMBOLS, MESHTASTIC_DEFAULT_PSK_B64,
    MESHTASTIC_MODEM_NAMES, meshtastic_preset_index, meshtastic_sync_symbols,
)
from pluto_tx.config import BASEBAND_DEVIATION_HZ  # noqa: F401 (re-exported)

# RX baseband ("quadrature") rate presets -- these double as the waterfall's
# "zoom levels": each is the actual AD9361 RX sample rate (and, in "Auto"
# filter mode, the analog RX filter bandwidth the driver derives from it).
# Chosen as clean multiples of DEMOD_IF_RATE so the IF decimation stage below
# always lands on an integer decimation factor. Changing this requires a full
# flowgraph rebuild (GNU Radio FIR/resampler blocks can't change their
# decimation ratio at runtime) -- see gui.py's _on_bandwidth_changed.
#
# Extended on request up to what actually produces data on real hardware --
# each preset here was re-verified. 5M/8M/10M DO work but show real buffer
# overruns ("O" printed by GNU Radio) and audio underruns: the CURRENT
# ip:plutoplus.local / IIOD-network-protocol connection has a measured
# throughput ceiling around ~4.7-4.9 Msps (see README) -- expect choppy
# audio/gaps in the waterfall at these presets until a native USB backend
# is used instead (see README ToDo).
#
# 15M/20M were tried and are NOT included: at that decimation ratio (400:1
# down to DEMOD_IF_RATE) the auto-designed IF filter grows to >13,000 taps,
# which exceeds what GNU Radio's scheduler buffer can feed it per work()
# call -- not just overruns, but a hard scheduler error and ZERO data
# produced. Increasing buffer sizes alone does not fix this (tried,
# confirmed insufficient); it needs a multi-stage/cascaded decimation
# instead of the current single-stage rational_resampler_ccf, which is real
# rework, not a config change -- see README ToDo.
RX_BANDWIDTH_PRESETS = [1_000_000, 2_500_000, 5_000_000, 8_000_000, 10_000_000]
DEFAULT_RX_BANDWIDTH = 2_500_000

# Fixed IF rate the demodulator chain always runs at, regardless of which
# RX_BANDWIDTH_PRESETS entry is selected -- keeps the FM/SSB demod + audio
# resampler chain identical across zoom levels; only the IF decimation
# stage's ratio changes per bandwidth.
DEMOD_IF_RATE = 50_000

AUDIO_RATE = 48_000

# DMR occupies a 12.5 kHz channel; for the waterfall overlay only, the decoder has its own fixed filter.
DMR_CHANNEL_HZ = 12_500
# In DMR mode every RF device is tuned this far below the channel and the signal is mixed back digitally. A HackRF
# does that in the other narrowband modes too, see RxDevice.dc_avoid_offset_hz.
DMR_LO_OFFSET_HZ = 250_000.0
# Looking beside the tuned frequency (set_view_center()): how far from the middle of what the device receives that
# frequency may end up, as a share of the sample rate -- further out the device's filter would cut into the channel --,
# and how close to the middle, where a device with an LO offset has its LO leakage.
VIEW_REACH = 0.4
# Each GNU Radio block has its own thread. Woken for every small piece that arrives they spend more on waking up than on
# the signal, so the busy ones wait for a piece: these many items at most, and no longer than this. Measured on the FM
# receive chain at 2.5 MS/s: about half the processor time.
RF_PIECE_ITEMS = 8192
RF_PIECE_S = 0.003
IF_PIECE_S = 0.010
DECODER_PIECE_ITEMS = 4096  # the Python decoders, which see slow streams
VIEW_LO_CLEAR_HZ = 25_000.0
FM_DEVIATION_HZ = 2500.0  # matches pluto_tx's narrowband voice FM default
SSB_AUDIO_BAND_HZ = (300.0, 2700.0, 300.0)  # (f_lo, f_hi, trans_width), USB

# FM audio low-pass filter (demod noise cleanup above the voice band, AFTER
# quadrature_demod_cf -- distinct from FM_DEMOD_WIDTH below, which band-limits
# the IF/RF signal BEFORE demod).
FM_AUDIO_CUTOFF_HZ = 3000.0
FM_DEEMPH_DEFAULT = True
FM_DEEMPH_TAU_S = 750e-6  # narrowband voice FM, matches pluto_tx's pre-emphasis
FM_AUDIO_TRANS_HZ = 500.0

# --- Demodulator width: an actual, operator-adjustable channel filter, not
# just a display estimate. FM: a real/low-pass-shaped filter (fir_filter_ccc
# with real low-pass taps, symmetric around 0 Hz -- a standard technique for
# band-limiting a complex signal) applied to the IF signal BEFORE
# quadrature_demod_cf, i.e. the actual RF/IF channel width. SSB: directly
# the width of the existing complex_band_pass demodulator filter (f_hi - f_lo,
# with f_lo held fixed -- widening/narrowing extends f_hi). Both are
# runtime-adjustable via set_taps() on the already-connected filter blocks,
# no flowgraph rebuild needed. The waterfall's demod-band overlay is driven
# by these same values, so it now shows the ACTUAL filter width, not an
# estimate.
FM_DEMOD_WIDTH_DEFAULT_HZ = 12_500.0  # standard NBFM channel spacing
FM_DEMOD_WIDTH_RANGE_HZ = (2_500.0, 20_000.0)
FM_CHANNEL_TRANS_HZ = 1_000.0

SSB_DEMOD_WIDTH_DEFAULT_HZ = 3_000.0
SSB_DEMOD_WIDTH_RANGE_HZ = (1_000.0, 5_000.0)
# SSB/LSB audio AGC (agc3_cc on the sideband-filtered IF at DEMOD_IF_RATE, 50 kHz): attack ~2 ms,
# decay ~0.5 s (per-sample IIR rates), ~-14 dBFS RMS audio at the default volume, at most +90 dB of gain.
SSB_AGC_ATTACK_RATE = 1e-2
SSB_AGC_DECAY_RATE = 4e-5
SSB_AGC_REFERENCE = 0.5
SSB_AGC_MAX_GAIN = 10 ** (90 / 20)

# Baseband mode's own IF channel-filter width -- wider range than FM's
# (up to the real ceiling: AUDIO_RATE/2 = 24kHz, tighter than
# DEMOD_IF_RATE/2 = 25kHz -- see flowgraph.py's Baseband branch), since
# its whole point is carrying content wider than typical 3kHz voice/SSB
# audio (RTTY/PSK31/Olivia/MFSK etc.).
BASEBAND_WIDTH_DEFAULT_HZ = 20_000.0
BASEBAND_WIDTH_RANGE_HZ = (2_500.0, 24_000.0)

# RADE V1's OFDM occupied bandwidth -- NOT operator-adjustable (a fixed
# protocol constant, unlike FM/SSB's width sliders above), used only to
# drive the waterfall's RADE demod-band overlay. Derived directly from
# rade_c's own source (verified this session, not assumed): rade_dsp.h
# (RADE_FS=8000, RADE_NC=30, RADE_M=160) and rade_ofdm.c's rade_ofdm_init()
# (Rs'=Fs/M=50Hz, carrier_1_freq=1500-Rs'*Nc/2=750Hz,
# carrier_1_index=round(750/50)=15, carriers at (15+c)*50Hz for c=0..29 ->
# 750-2200Hz) -- the same "centered in the middle of an SSB passband"
# convention already documented for pluto_tx's RADE-over-soundcard feature.
RADE_OFDM_LOW_HZ = 750.0
RADE_OFDM_HIGH_HZ = 2200.0
RADE_OFDM_CENTER_HZ = (RADE_OFDM_LOW_HZ + RADE_OFDM_HIGH_HZ) / 2  # above the tuned frequency (USB)

DEFAULT_FREQUENCY = 432_150_000  # Hz, matches the TX app's default test frequency
FINE_TUNE_RANGE_HZ = 2_000  # +/- range of the fine-tune slider, same as the TX app

GAIN_MODES = ["manual", "slow_attack", "fast_attack", "hybrid"]
DEFAULT_GAIN_MODE = "slow_attack"
DEFAULT_MANUAL_GAIN_DB = 40.0
MANUAL_GAIN_RANGE_DB = (0.0, 73.0)  # AD9361 RX1 gain table range

DEFAULT_NF_GAIN = 1.0  # audio volume multiplier, applied after the demodulator

FFT_SIZE_PRESETS = [1024, 2048, 4096, 8192, 16384]
DEFAULT_FFT_SIZE = 1024

# --- Pluto RX libiio buffer size -- an OPTIONAL, RX-app-only tuning knob.
# Real throughput testing this session (direct-Ethernet-cabled Pluto+,
# Z7010 SoC) found the achievable clean sample rate is capped not by link
# speed (both ends confirmed Gigabit) but by this client-side libiio
# buffer size (iio.fmcomms2_source_fc32()'s 3rd arg): the app's original
# hardcoded 32768 (0x8000) plateaus around ~9-10 Msps, while 262144 (8x)
# reliably reached ~11-12 Msps -- a real ~20-25% gain, matching a
# documented LibreSDR-project tuning tip. Larger still (1M/2M) measured
# WORSE, confirming a real sweet spot, not "bigger is always better".
#
# Receivers only: pluto_tx keeps its own size, a larger one was never measured against its PTT/E-STOP/M17 tail timing.
PLUTO_RX_BUFFER_SIZE_PRESETS = [32768, 65536, 131072, 262144, 524288]
# The default is large because the Pluto's few kernel buffers are all that bridges a stall of the flowgraph: with
# 32768 (13 ms each at 2.5 MS/s) the app lost samples in 4 of 4 DMR receptions over the network, one call arriving as
# 2 to 6; with 262144 (105 ms) in 0 of 4. A plain capture to a file lost nothing with either size.
PLUTO_RX_BUFFER_SIZE_DEFAULT = 262144

# --- Waterfall widget (pyqtgraph) -------------------------------------------
WATERFALL_HISTORY_ROWS = 200  # rolling time-history depth of the waterfall image
WATERFALL_POLL_INTERVAL_MS = 33  # ~30 Hz GUI-side poll of fft_probe's latest row
# RTL-SDR (gr-soapy) USB transfer size: ~14 ms of samples per transfer at 2.4 MS/s instead of
# librtlsdr's ~55 ms, so the waterfall gets evenly spaced rows (see devices/rtlsdr.py).
RTL_SOAPY_BUFFLEN_BYTES = 65536
FFT_COMPUTE_RATE_HZ = 15  # fft_probe's own compute throttle, independent of poll rate/sample rate
WATERFALL_WINDOW = window.WIN_BLACKMAN_hARRIS  # matches GNU Radio's own qtgui.waterfall_sink_c default window
WATERFALL_COLORMAP = "viridis"
# Start-up color/Y-axis levels (no per-frame autoscale), replaced ~1 s after every connect by the
# auto-level below. Measured with a Pluto+ at its default AGC: noise floor ~-16 dB, strong signals
# up to ~+9 dB -- the old (-80, 0) put the noise at 80 % of the height and clipped the signals.
WATERFALL_DB_RANGE = (-35.0, 25.0)
# Auto-level (after connect, and via the "Auto" button): floor/ceiling = noise floor - BELOW / + ABOVE,
# i.e. the noise sits at a quarter of the height with 45 dB of headroom for signals. The noise floor is
# the median of the per-row medians over AUTOLEVEL_ROWS spectra, taken after AUTOLEVEL_SETTLE_S (AGC).
WATERFALL_AUTOLEVEL_BELOW_DB = 15.0
WATERFALL_AUTOLEVEL_ABOVE_DB = 45.0
WATERFALL_AUTOLEVEL_SETTLE_S = 1.0
WATERFALL_AUTOLEVEL_ROWS = 20
FFT_AVG_DEFAULT = 3  # spectra averaged (in power) per displayed row

# --- RADE V1 "Auto Fine-Tune" (rade_autotune.py + gui.py's _autotune_*
# state machine) -- see the RADE auto-tune plan for the full rationale.
# TARGET_SNR_DB is relative to the window's own local noise floor, NOT an
# absolute FftProbe dB reading -- a real bug found calibrating this on real
# hardware: FftProbe's dB scale is unnormalized FFT output, so its absolute
# magnitude shifts by tens of dB with fft_size/zoom (measured: peak_db=53
# at zoom=16 for a signal that would read far lower at zoom=1). An absolute
# target read a genuinely overloaded RTL-SDR front-end as needing MORE
# gain. peak-floor cancels that offset out -- see
# rade_autotune.measure_peak_snr_db()'s docstring.
# TARGET_SNR_DB/DWELL_S got a first real-hardware validation pass this
# session (Pluto TX -> RTL-SDR RX, both real, at 432.15MHz): a real-hardware
# SNR-vs-gain sweep found this RTL-SDR's own peak SNR sits right around
# 29dB at a non-overloaded TX power, and a full deliberately-mistuned
# (+900Hz, 5dB gain, true optimum ~30dB) end-to-end Auto Fine-Tune run
# reached genuine RADE sync via the Stage 2 frequency sweep. Still coarse --
# only one antenna/distance/TX-power combination tested, and the reached
# lock was marginal (SNR ~-4dB, brief) -- but no longer a pure guess.
RADE_AUTOTUNE_TARGET_SNR_DB = 30.0
RADE_AUTOTUNE_SNR_TOLERANCE_DB = 5.0
RADE_AUTOTUNE_MAX_GAIN_STEP_DB = 20.0  # per-iteration clamp, safety against wild single-step jumps
RADE_AUTOTUNE_DWELL_S = 4.0
RADE_AUTOTUNE_CENTRED_HZ = 15.0  # after a lock, a remaining offset below this is left alone
# Widened/densified this session (was (100,-100,200,-200,400,-400,800,-800),
# 8 points, big gaps between 400 and 800): 12 points, denser at the low end,
# reaches further out (+-1200Hz vs +-800Hz) -- raises the worst-case Stage-2
# frequency-sweep time from 32s to 48s (12*DWELL_S), total worst case (Stage
# 1 + freq sweep + gain sweep) from ~54s to ~70s. A deliberately bounded
# increase, not an open-ended/continuous search -- see rade_autotune plan.
# RADE itself only finds a signal within about +-50 Hz (RADE_ACQ_FRANGE in rade_c); 80 Hz apart, every offset
# comes within 40 Hz of one step.
RADE_AUTOTUNE_FREQ_SWEEP_STEPS_HZ = (80, -80, 160, -160, 240, -240, 320, -320, 400, -400, 480, -480, 560, -560)
RADE_AUTOTUNE_GAIN_SWEEP_STEPS_DB = (-6.0, 6.0, -12.0, 12.0)
RADE_AUTOTUNE_MIN_ZOOM = 16
RADE_AUTOTUNE_SETTLE_S = 0.4  # after a zoom/frequency/gain change, before trusting a fresh FFT row
# Radius around the search center EXCLUDED from the noise-floor estimate
# (measure_noise_floor_db()/measure_peak_snr_db()/estimate_signal_center()'s
# internal floor) -- a real bug found and fixed this session: both used to
# take the floor's percentile from the SAME +-FINE_TUNE_RANGE_HZ (2kHz)
# window used to find the peak, which RADE's own ~1.45kHz-wide OFDM signal
# (RADE_OFDM_LOW_HZ/HIGH_HZ above) can dominate, inflating the "floor" and
# biasing both the centering estimate and the gain-SNR correction. Set to
# RADE's half-bandwidth (~725Hz) plus margin for not-yet-corrected mistuning
# (matches the sweep's largest step above) -- NOT a recalibration of
# TARGET_SNR_DB itself, which may need a fresh real-hardware pass now that
# the floor is measured correctly (see README ToDo).
RADE_AUTOTUNE_NOISE_EXCLUDE_HZ = 1500.0

# --- File Broadcast (repetitive file-broadcast mode) -- MIRRORED copy of
# pluto_tx/config.py's FILEBROADCAST_* PHY block, MUST stay byte-for-byte
# in sync with it (see that file's own comment for the full rationale and
# Phase 0 real-hardware provenance of these exact numbers). A mismatch here
# silently breaks the real link -- the demodulator would assume the wrong
# deviation/working_rate for what the transmitter is actually sending.
FILEBROADCAST_SYMBOL_RATE_HZ = 100_000.0
FILEBROADCAST_DEVIATION_HZ = 50_000.0  # h=1 (deviation = symbol_rate/2)
FILEBROADCAST_BT = 0.35
FILEBROADCAST_SPS = 5
FILEBROADCAST_WORKING_RATE_HZ = FILEBROADCAST_SYMBOL_RATE_HZ * FILEBROADCAST_SPS  # 500,000 Hz
# digital.gfsk_demod's own symbol_sync_ff loop bandwidth -- its DEFAULT
# (0.175) reproducibly cycle-slips mid-transmission at 100kbaud on real
# hardware (Phase 0 finding); 0.005 gave BER well under 0.2%, twice,
# reproducibly. RX-side only -- this is the copy that's actually read.
FILEBROADCAST_GAIN_MU = 0.005
FILEBROADCAST_CHUNK_SIZE = 64  # see pluto_tx/config.py's sizing rationale (frame survival vs. overhead)
FILEBROADCAST_MAX_FILENAME_LEN = 64

# --- PSK31 RX (BPSK31 keyboard-to-keyboard chat digimode) -- MIRRORED copy
# of pluto_tx/config.py's PSK31_* PHY block (symbol rate/tone defaults,
# MUST stay in sync -- see that file's own comment for the full real-
# hardware provenance), plus RX-only demod-chain/AFC constants that have
# no TX-side equivalent (pluto_tx never receives).
PSK31_SYMBOL_RATE_HZ = 31.25
# 2500Hz -- kept in sync with pluto_tx/config.py's own PSK31_DEFAULT_TONE_HZ
# (see its comment for the real-hardware mirror-image finding that
# motivated raising it from 1500Hz): this RX default is the search center
# psk31_afc_step() starts from, so it must match what a fresh TX session
# actually sends by default, or a fresh RX session wouldn't find it at all
# (the real signal would sit outside PSK31_AFC_SEARCH_RADIUS_HZ of a
# stale 1500Hz assumption).
PSK31_DEFAULT_TONE_HZ = 2500.0
PSK31_TONE_RANGE_HZ = (300.0, 2700.0)
# Approximate BPSK31 occupied bandwidth, for the waterfall's PSK31 marker
# overlay ONLY -- not a precise RF bandwidth model. A small multiple of the
# real 31.25 baud symbol rate, so the overlay is visually proportionate to
# the actual narrow signal instead of reusing an unrelated, much wider
# FM/SSB/RADE demod-band constant (see gui.py's _sync_waterfall()).
PSK31_DISPLAY_BANDWIDTH_HZ = PSK31_SYMBOL_RATE_HZ * 4

# Fixed working rate the demod chain (Costas loop/symbol_sync_ff) runs at,
# decimated down from DEMOD_IF_RATE via psk31_tone_filter. Raised from the
# originally-verified 1000Hz to 2000Hz as part of the Phase 4.5 continuous-
# drift rework (see PSK31_XLATE_CUTOFF_HZ's own comment): a higher working
# rate gives psk31_tone_filter's own decimated Nyquist (working_rate/2) more
# headroom for a wider passband without aliasing, AND (a free side effect,
# since digital.costas_loop_cc's loop_bw is a normalized rad/sample value)
# doubles the Costas loop's own default +-1.0 rad/sample frequency-capture
# range from roughly +-159Hz to +-318Hz for the same PSK31_LOOP_BW. sps =
# 2000/31.25 = 64, still a comfortable margin (matches FILEBROADCAST_SPS's
# own sps>=4 lesson).
PSK31_WORKING_RATE_HZ = 2_000.0
# psk31_tone_filter's low-pass cutoff/transition (Hz).
#
# Phase 0 (original, narrow-passband + periodic-external-retune AFC
# design): 100Hz/80Hz, real-hardware-verified against that era's
# characterized drift (slow, over MINUTES, between separate short test
# sessions). A WIDER passband (250/150Hz) was tried then and made results
# WORSE (more admitted noise hurt Costas lock more than the wider margin
# helped).
#
# Phase 4.5 (this rework): real end-to-end testing with the actual app
# classes found a DIFFERENT, much faster problem Phase 0 never
# characterized -- a CONTINUOUS, near-linear intra-message drift of
# roughly 8-19Hz/s, ~400-500Hz over a single ~25s message with no sign of
# leveling off. The AFC's own external-retune mechanism (psk31_afc_step())
# now deliberately stops retuning once a message is actively decoding (see
# its own docstring) and instead relies on the Costas loop's own
# continuous closed-loop tracking to absorb further drift for the REST of
# a message once locked -- which requires the passband to stay wide enough
# to contain a full message's worst-case drift on its own, unlike Phase
# 0's design where the filter only ever needed to bracket a slow, between-
# message offset. Widened to 700Hz/200Hz (stopband edge at 900Hz, still
# comfortably under the new 2000Hz working rate's 1000Hz Nyquist) as the
# Phase 4.5 starting candidate -- Phase 0's own "wider is worse" finding
# was measured against the OLD, slower-drift problem shape and a design
# that still retuned mid-message; it does not necessarily still hold here
# and needs its own real-hardware re-verification, not a blind carry-over
# in either direction.
PSK31_XLATE_CUTOFF_HZ = 700.0
PSK31_XLATE_TRANS_HZ = 200.0
# Costas loop / symbol_sync_ff loop bandwidth (radians/sample). Phase 0
# real-hardware-verified this exact value against ITS OWN narrow-passband/
# periodic-retune design (a 3x SLOWER loop, mirroring the direction that
# fixed FILEBROADCAST_GAIN_MU's own GFSK cycle-slip problem, made results
# WORSE then). Left unchanged as the Phase 4.5 starting candidate -- the
# working-rate increase above already doubles its EFFECTIVE Hz bandwidth
# for free (loop_bw is normalized to working_rate), which may be enough
# continuous-tracking headroom on its own; re-verify on real hardware
# before tuning this independently.
PSK31_LOOP_BW = 2 * math.pi / 30
# Averaging time of the level the signal is divided by ahead of the two loops above, many symbols long.
PSK31_LEVEL_TIME_S = 0.25

# --- PSK31 AFC (frequency-drift compensation) -----------------------------
# Real over-the-air testing (Phase 0) found a substantial, CONTINUOUSLY
# DRIFTING TX/RX frequency offset between this project's own Pluto+RTL-SDR
# pairing -- both a slow, between-message drift (Phase 0, >150Hz over ~40
# minutes) and (Phase 4.5, found once real end-to-end testing with the
# actual app classes was tried, not just standalone scripts) a much
# faster, sustained, CONTINUOUS intra-message drift (~4-19Hz/s, ~400-500Hz
# over a single ~25s message, never leveling off). Design (current, Phase
# 4.5): a SECOND, dedicated FftProbe (psk31_afc_probe, see flowgraph.py)
# taps if_filter's output at real frequency resolution (~12Hz/bin at
# DEMOD_IF_RATE=50kHz here) independent of the main waterfall's own zoom/
# display state; periodically, rade_autotune.estimate_signal_center()
# (REUSED, not reimplemented -- this mode's own plan explicitly
# recommended reusing RADE's Auto Fine-Tune machinery) finds the tone's
# actual current position, anchored at the operator's own stable nominal
# (psk31_tone_hz, not a walking center -- see psk31_afc_step()'s own
# docstring for why). AdvancedRxFlowgraph.psk31_afc_step() only retunes
# psk31_tone_filter when that estimate differs from the current tuning by
# more than the LARGE PSK31_AFC_DEADBAND_HZ below -- ordinary continuous
# drift stays under the deadband and is deliberately left to the Costas
# loop's own NCO to track on its own (see PSK31_XLATE_CUTOFF_HZ/
# PSK31_LOOP_BW above for the wide-passband/fast-loop half of this design
# that makes that possible); external retuning becomes a rare, coarse
# correction (e.g. the initial gap between nominal and the real drifted
# position at the start of a session), not a constant fight with the
# loop's own tracking. Two smaller-deadband/gated-retune variants were
# tried first and rejected -- see psk31_afc_step()'s own docstring for the
# real-hardware findings that ruled each one out. This design (wide
# passband + fast loop + large-deadband coarse retuning) is the one
# CONFIRMED via a real over-the-air test with the actual
# PlutoTxFlowgraph/AdvancedRxFlowgraph classes (not a standalone script)
# to correctly decode a full test message end-to-end.
PSK31_AFC_FFT_SIZE = 4096
PSK31_AFC_COMPUTE_RATE_HZ = 20  # FftProbe's own internal compute throttle
PSK31_AFC_POLL_INTERVAL_S = 2.0  # how often gui.py's _poll_psk31() actually calls psk31_afc_step()
PSK31_AFC_SEARCH_RADIUS_HZ = 600.0  # margin above the largest drift actually observed (~430Hz) this session
# Real, IMPORTANT finding from wiring this up against real Pluto hardware
# (432.15MHz, no PSK31 signal transmitting -- just real RF background):
# RADE_AUTOTUNE's own default threshold_db=6.0 (a sensible choice for
# RADE's own use, an ALWAYS-present-while-tuned-in wide OFDM signal) is
# FAR too permissive here -- with no real PSK31 tone present at all,
# estimate_signal_center() still returned a confident-looking estimate at
# 6/10/15/20dB, repeatedly, across a real live 8-poll test (this is
# actually mostly a property of the estimator itself, not noisy hardware:
# a power-weighted centroid computed over a symmetric search window with
# no real single dominant peak systematically regrades toward the
# window's own center, i.e. `freq_hz`, on roughly-flat/symmetric noise --
# RADE's own Auto Fine-Tune masks this by only ever trusting an estimate
# that emerges from its own coarse frequency SWEEP with dwell time, not a
# single bare snapshot; PSK31's simpler one-shot use of the same function
# needed its own real threshold instead). 25.0dB reliably rejected the
# real background in all 8 live samples (est=None every time) while a
# separate deliberately weak synthetic test signal (heavy added noise,
# ~44dB local peak SNR -- comfortably weaker than the ~88dB seen with an
# actual strong real over-the-air PSK31 signal in Phase 0 testing) was
# still found and correctly located at this same threshold. Residual risk
# accepted deliberately, not fixed further: a genuinely strong, STABLE
# real interferer landing inside the search window could in principle
# still fool this -- this mode is a best-effort, operator-supervised
# receive aid (the operator sees the transcript and can always retune
# set_psk31_tone_hz() manually), the same "passive, best-effort" posture
# already established for File Broadcast's RX side, not a claim of a
# bulletproof automatic system.
PSK31_AFC_THRESHOLD_DB = 25.0
# LARGE deadband, by design (Phase 4.5) -- see PSK31_AFC section's own
# comment above and psk31_afc_step()'s docstring for the full real-
# hardware story. The original value (15Hz) forced a retune on almost
# every poll given real continuous drift, fighting the Costas loop's own
# tracking; 120Hz confirmed (real over-the-air test, actual app classes)
# to let the loop absorb ordinary intra-message drift on its own while
# still catching genuinely large offsets (e.g. a session's starting gap
# from the operator's nominal).
PSK31_AFC_DEADBAND_HZ = 120.0

# --- RTTY RX (2-tone FSK Baudot digimode) -- MIRRORED defaults of
# pluto_tx/config.py's RTTY_* block (mark/shift/baud presets, MUST stay
# in sync), plus RX-only demod-chain/AFC constants with no TX-side
# equivalent. Unlike PSK31 (fixed 31.25 baud, Costas-loop phase-tracked),
# RTTY's shift/baud are real runtime-adjustable settings and its
# quadrature-discriminator demod has no continuous carrier-tracking loop
# of its own -- see pluto_advanced_rx/flowgraph.py's RTTY branch and
# rtty_deframer.py's own docstring for why it uses open-loop UART-style

# --- POCSAG paging RX (see pluto_advanced_rx/pocsag_deframer.py, pluto_tx/pocsag_codec.py) ---
POCSAG_BAUD_RATES = (512, 1200, 2400)  # decoded in parallel
POCSAG_DEVIATION_HZ = 4500.0  # discriminator scaling: +-4.5 kHz -> +-1
POCSAG_CHANNEL_CUTOFF_HZ = 9000.0  # channel low-pass at the ~50 kHz IF (25 kHz channel spacing)
POCSAG_CHANNEL_TRANS_HZ = 3000.0
POCSAG_DC_TAU_S = 0.05  # discriminator DC (carrier offset) removal time constant
POCSAG_LOWPASS_BAUD_FACTOR = 0.6  # per-baud symbol low-pass cutoff = factor * baud
POCSAG_LOOP_BW = 2 * math.pi / 100

# framing instead of PSK31's symbol_sync_ff approach.
RTTY_MARK_HZ_DEFAULT = 2125.0
RTTY_MARK_HZ_RANGE = (300.0, 2700.0)
RTTY_SHIFT_HZ_DEFAULT = 170.0
RTTY_SHIFT_HZ_PRESETS = (170.0, 425.0, 850.0)
RTTY_BAUD_RATE_DEFAULT = 45.45
RTTY_BAUD_RATE_PRESETS = (45.45, 50.0, 75.0, 100.0)
RTTY_STOP_BITS = 1.5

# Fixed working rate rtty_band_filter decimates DEMOD_IF_RATE down to --
# unlike PSK31_WORKING_RATE_HZ (tied to the Costas loop's own sps
# requirement), this is sized purely to comfortably contain the widest
# supported shift preset (850Hz) plus filter guard band while staying
# far above what even the fastest baud preset (100) needs for the RX
# deframer's own oversampled edge-timing arithmetic (5000/100=50
# samples/bit, vs. 5000/45.45=~110 at the slowest -- both comfortably
# oversampled). Deliberately NOT tied to baud_rate the way an earlier
# draft of this design considered -- keeping it fixed means a baud-rate
# change only updates cheap arithmetic inside rtty_deframer.py's
# set_baud_rate(), no GNU Radio block reconfiguration at all.
RTTY_WORKING_RATE_HZ = 5_000.0
# rtty_band_filter's cutoff/transition are sized from the CONFIGURED
# shift (cutoff = shift_hz/2 + this margin) via set_rtty_shift_hz()'s
# set_taps() retune, the same already-proven live-retune pattern as
# set_fm_demod_width()/set_ssb_demod_width()/set_baseband_width() --
# see flowgraph.py. 300Hz gives comfortable margin at both the
# narrowest (170Hz) and widest (850Hz) shift presets while staying well
# under RTTY_WORKING_RATE_HZ/2's 2500Hz Nyquist even at 850Hz shift
# (cutoff=725Hz there).
RTTY_FILTER_GUARD_HZ = 300.0
# rtty_lowpass (smooths the quadrature-demod discriminator output before
# slicing) -- a single FIXED cutoff/transition sized for the FASTEST
# baud preset (100, needing the widest passband), not retuned per baud
# change: given RTTY_WORKING_RATE_HZ's large oversampling margin at
# every baud preset, a filter wide enough for 100 baud is never too
# narrow for a slower one, just marginally less noise-rejecting -- an
# acceptable, simpler trade-off vs. adding a second baud-triggered
# GNU Radio retune alongside rtty_band_filter's shift-triggered one.
RTTY_LOWPASS_CUTOFF_HZ = 150.0
RTTY_LOWPASS_TRANS_HZ = 100.0

# --- RTTY AFC (frequency-drift compensation) -- a dedicated FftProbe and
# rade_autotune.estimate_tone_pair_offset(). Only the offset common to both
# tones is estimated, with the configured shift: two separate searches around
# mark and space each saw both tones (radius > shift), the measured shift
# collapsed to about 0 Hz and the slicer's threshold landed on a tone.
RTTY_AFC_FFT_SIZE = 4096
RTTY_AFC_COMPUTE_RATE_HZ = 20
# More frequent than PSK31_AFC_POLL_INTERVAL_S (2.0s) and a smaller
# deadband than PSK31_AFC_DEADBAND_HZ (120Hz) -- deliberate, NOT a
# blind carry-over: PSK31's Costas loop continuously tracks ordinary
# drift on its own between AFC polls, so PSK31's AFC only needs to catch
# rare, large corrections. RTTY's quadrature-discriminator demod has no
# equivalent continuous tracking at all, so AFC is the ONLY mechanism
# correcting drift here -- starting candidates only, not yet real-
# hardware-verified (unlike PSK31_AFC_THRESHOLD_DB/DEADBAND_HZ's own
# documented real over-the-air calibration history above).
RTTY_AFC_POLL_INTERVAL_S = 1.0
RTTY_AFC_SEARCH_MARGIN_HZ = 300.0  # how far off, either way, a signal is searched for
RTTY_AFC_THRESHOLD_DB = 25.0  # starting point, mirrors PSK31_AFC_THRESHOLD_DB's real-hardware-verified value
RTTY_AFC_DEADBAND_HZ = 30.0  # the decoder alone copes with about +-60 Hz

# --- FT8 (pluto_advanced_rx/ft8_rx.py, ft8_decoder.py) ------------------------------------------------
# USB audio band handed to the decoder (the decoders search it all; WSJT-X's default is 200-3000 Hz).
FT8_BAND_HZ = (100.0, 3100.0)
FT8_BAND_TRANS_HZ = 200.0
# Decode a slot this long after its start: signals end at 13.14 s + their DT (decoders accept up to ~+2.5 s).
FT8_DECODE_AT_S = 14.8
# Wall-clock delay between a sample being on the air and reaching Ft8Receiver.work() (device buffering).
FT8_RX_LATENCY_S = 0.0
# "auto" = WSJT-X's jt9 if installed (finds ~1.5x more), else ft8_lib; or force "jt9" / "ft8lib".
FT8_DECODER_BACKEND = "auto"

# --- JS8 (pluto_advanced_rx/js8_rx.py, js8_decoder.py, js8_assembly.py; docs/js8/SPEC.md) ----------------
# Same USB audio path and band as FT8; JS8Call's heartbeat sub-band is 500-1000 Hz, traffic anywhere.
JS8_BAND_HZ = FT8_BAND_HZ
JS8_BAND_TRANS_HZ = FT8_BAND_TRANS_HZ
# A period [t, t + period) is decoded at t + period + this (all of it is in the ring buffer by then).
JS8_DECODE_LAG_S = 0.3
JS8_RX_LATENCY_S = FT8_RX_LATENCY_S
# "auto" = tools/js8ref (JS8Call's own decoder, ./install.sh js8) if built, else the numpy decoder; or
# force "js8" / "own".
JS8_DECODER_BACKEND = "auto"
# Speeds decoded by default (Varicode submode ids: 0 Normal, 1 Fast, 2 Turbo, 4 Slow)
JS8_DEFAULT_SUBMODES = (0,)

# --- JTTY (pluto_advanced_rx/jtty_rx.py, docs/jtty/SPEC.md) ------------------------------------------------
# Same USB audio path as FT8. The decoder searches JTTY_RX_FREQ_HZ +- the tolerance and two fixed 300 Hz channels around
# 1350 and 1650 Hz, clipped to the band; a signal elsewhere needs the frequency set to it.
JTTY_BAND_HZ = FT8_BAND_HZ
JTTY_BAND_TRANS_HZ = FT8_BAND_TRANS_HZ
JTTY_RX_FREQ_HZ = 1500
JTTY_RX_TOLERANCE_HZ = 50
JTTY_SEARCH_BAND_HZ = (200, 2800)
JTTY_RX_LATENCY_S = FT8_RX_LATENCY_S
# On 23 cm a cold Pluto starts around +300 Hz (docs/jtty/TESTS.md), which reaches the edge of those channels. Measured on
# 15 min of a real band: under 2 % of real time at +-500 Hz, and few more false decodes.
JTTY_HIGH_BAND_HZ = 1_000_000_000
JTTY_HIGH_BAND_TOLERANCE_HZ = 500
JTTY_QUEUE_S = 60             # of audio waiting for a stalled codec, before samples are dropped

# --- APRS RX: FM, 12.5/25 kHz channel. Not locked: other regions use other frequencies.
APRS_DEFAULT_FREQ_HZ = 144_800_000
APRS_DEVIATION_HZ = 3000.0  # only scales the discriminator; the demodulator compares tones, not levels
APRS_CHANNEL_CUTOFF_HZ = 7000.0  # measured: 8000/3000 lost 2 of 5 real packets, 7000/2000 none; 3.5 kHz offset still decodes
APRS_CHANNEL_TRANS_HZ = 2000.0
APRS_AUDIO_RATE_HZ = 12_500  # target; the demodulator accepts whatever the decimation gives
APRS_AUDIO_CUTOFF_HZ = 3500.0
APRS_AUDIO_TRANS_HZ = 1500.0


def is_data_only(mode):
    """Modes that only make sense as data: no sound in pluto-cli."""
    return mode in ("adsl", "adsb", "aprs")


def mode_default_frequency(mode):
    """Where entering the mode tunes: locked for fixed-tune modes, a starting point otherwise."""
    if mode == "aprs":
        return APRS_DEFAULT_FREQ_HZ
    return fixed_tune_frequency(mode)


# --- Modes that hold the tuner themselves (ADS-L, ADS-B): their frequency, the lowest usable sample rate, a usable gain for
# an RTL-SDR whose operator left it at its 20 dB default, and the waterfall zoom. Data only: they never play audio.
def fixed_tune_frequency(mode):
    return {"adsl": ADSL_LO_HZ, "adsb": ADSB_FREQ_HZ}.get(mode)


WFM_MIN_SAMPLE_RATE_HZ = 960_000  # wfm.MIN_SAMPLE_RATE_HZ (tests/test_wfm_rx_app.py checks they agree)
WFM_DEEMPHASIS_DEFAULT_US = 50
WFM_BAND_HALF_WIDTH_HZ = 120_000  # the waterfall marker: a stereo signal's sidebands


def fixed_tune_min_rate(mode):
    return {"adsl": ADSL_MIN_SAMPLE_RATE_HZ, "adsb": ADSB_MIN_SAMPLE_RATE_HZ, "wfm": WFM_MIN_SAMPLE_RATE_HZ}.get(mode, 0)


def fixed_tune_rtl_gain(mode):
    return {"adsl": ADSL_RTL_TUNER_GAIN_DB, "adsb": ADSB_RTL_TUNER_GAIN_DB}.get(mode)


def fixed_tune_view_zoom(mode, sample_rate_hz):
    return adsl_view_zoom(sample_rate_hz) if mode == "adsl" else 1


# --- ADS-B RX (1090 MHz, docs/adsb/SPEC.md). Exactly on the channel: the signal needs the whole sampled bandwidth, a DC
# blocker takes care of the spike HackRF and RTL-SDR leave there.
ADSB_FREQ_HZ = 1_090_000_000
ADSB_RTL_TUNER_GAIN_DB = 40.0
ADSB_MIN_SAMPLE_RATE_HZ = 2_400_000
ADSB_DC_BLOCKER_SAMPLES = 1024

# --- ADS-L RX (EASA ADS-L 4 SRD860, M-band, docs/adsl/SPEC.md). One LO for both channels, placed so that neither lands
# on the DC spike HackRF and RTL-SDR do not correct, and the O-band channel (869.525 MHz) still fits later.
ADSL_LO_HZ = 868_850_000
ADSL_CHANNELS_HZ = (868_200_000, 868_400_000)
# The waterfall shows the channels left and right of its middle, without moving the tuner (see the LO above).
ADSL_VIEW_CENTER_HZ = 868_300_000
ADSL_VIEW_MIN_SPAN_HZ = 500_000
ADSL_VIEW_ZOOMS = (24, 16, 12, 8, 6, 4, 3, 2)


def adsl_view_zoom(sample_rate_hz):
    """Largest zoom whose span still shows both channels with their bandwidth."""
    return next((z for z in ADSL_VIEW_ZOOMS if sample_rate_hz / z >= ADSL_VIEW_MIN_SPAN_HZ), 1)


# The RTL-SDR's general default of 20 dB loses most packets of a weak sender (measured, docs/adsl/SPEC.md).
ADSL_RTL_TUNER_GAIN_DB = 40.0
ADSL_MIN_SAMPLE_RATE_HZ = 1_800_000  # the farther channel is 650 kHz off the LO; device filters roll off near the edge
