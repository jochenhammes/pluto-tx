"""Shared constants for the PlutoSDR TX app."""
from dataclasses import dataclass

DEFAULT_URI = "ip:plutoplus.local"

# ADI's documented, fixed default IP for the Pluto's own USB-Ethernet-
# gadget network interface -- also the IP repeatedly confirmed working
# on this project's real hardware whenever ip:plutoplus.local's mDNS
# resolution goes stale/wrong (see netutil.py's scan augmentation).
PLUTO_USB_DEFAULT_IP = "192.168.2.1"

_URI_SCHEMES = ("ip:", "usb:", "local:", "xml:")


def normalize_uri(text: str) -> str:
    """Accept a bare hostname/IP (e.g. 'plutoplus.local', '192.168.1.50') and
    turn it into a libiio network context URI ('ip:...'). An already explicit
    scheme (ip:/usb:/local:/xml:) is left untouched, so typing 'usb:1.5.5'
    still targets a specific USB device directly -- useful when more than one
    Pluto is reachable (e.g. two on the same LAN, or one on USB + one on
    Ethernet)."""
    text = text.strip()
    if not text or text.startswith(_URI_SCHEMES):
        return text
    return f"ip:{text}"

# AD9361 TX attenuation range (dB, 0 = max power, more negative = less power).
# Stay here (not in devices/pluto.py with the rest of the Pluto-specific TX
# device constants) because safety.py -- deliberately independent of the
# device abstraction layer, see devices/pluto.py's module docstring --
# already imports them from here, and devices/pluto.py importing safety.py
# means safety.py importing back from devices/pluto.py would be circular.
MIN_ATTEN = -89.75
MAX_ATTEN = 0.0

# Audio front end.
AUDIO_RATE = 48_000

# Caps how many samples the file throttle (file_throttle in flowgraph.py)
# releases per internal wait cycle. The default (0 = unbounded) lets a
# large accumulated time surplus drain in one big burst whenever
# downstream buffer room opens up -- confirmed on real M17 hardware this
# reliably reproduces RF chopping (gr-m17's m17_coder has zero input
# lookahead: see m17_coder_impl.cc's general_work(), it returns a
# partial/zero frame when fewer than PAYLOAD_BYTES=16 fresh bytes are
# available).
#
# 960 (not a round "~Nms" number) is deliberately chosen to align with
# gr-m17's codec2_encoder, which sits directly downstream of this
# throttle (via m17_audio_resampler, AUDIO_RATE 48000 -> M17_CODEC2_RATE
# 8000, a clean 6:1 decimation) and has the IDENTICAL all-or-nothing
# per-call behavior as m17_coder: codec2_encoder_impl.cc's general_work()
# needs a full CODEC2_SAMPLES_PER_FRAME (160 samples @ 8kHz = 20ms, for
# the CODEC2_MODE_3200 this project uses) of contiguous input or it
# returns 0 output for that call, with zero lookahead buffering. 480
# (the first value tried) yields only 480/6=80 samples @ 8kHz per
# release -- exactly HALF a codec2 frame -- so codec2_encoder needed two
# throttle releases to produce anything, alternating empty/full calls;
# confirmed on real hardware this fixed the earlier full RF-level
# dropouts (gr-m17's own m17_coder no longer starves) but left a
# residual, milder stutter audible in the decoded speech. 960 = one full
# codec2 frame's worth of audio per release (960/6=160 @ 8kHz), so every
# throttle release should let codec2_encoder produce exactly one frame,
# every time. If still audibly imperfect, the DOWNSTREAM chain
# (m17_coder itself, 192-symbol frames) is the next thing to re-check for
# a similar alignment issue -- see M17_CHOPPING_HANDOFF.md.
FILE_THROTTLE_CHUNK_SAMPLES = 960
FILE_LEAD_S = 0.3  # reserve queued ahead of the device when the audio comes from a file
FILE_LEAD_S = 0.3  # reserve queued ahead of the device when the audio comes from a file

DEFAULT_FREQUENCY = 432_150_000  # Hz, matches today's verified carrier test; valid for every device backend
FINE_TUNE_RANGE_HZ = 2_000  # +/- range of the fine-tune spinbox

# Displayed span of the TX waterfall (flowgraph.py's waterfall_zoom_resampler
# decimates the device's full quad_rate down to this before the qtgui
# waterfall sink) -- deliberately much narrower than any device's quad_rate,
# so the actual modulated signal (a few kHz to ~10kHz wide for any mode this
# app supports) fills a meaningful fraction of the display instead of being
# a barely visible sliver, with the resolution improvement coming from the
# narrower span (same 1024-point FFT, far fewer Hz/bin) rather than a bigger
# FFT computed across the full bandwidth.
WATERFALL_ZOOM_BANDWIDTH_HZ = 50_000

# NF (audio) band-pass filter presets, (f_lo, f_hi, trans_width) in Hz.
NF_FILTER_PRESETS = {
    "FM": (300.0, 3000.0, 300.0),
    "SSB": (300.0, 2700.0, 300.0),
}

FM_DEVIATION_HZ = 2500.0  # narrowband voice FM default
# Selectable peak deviation: 2.5 kHz = 12.5 kHz channel ("narrow"), 5 kHz = classic 25 kHz
# ("wide") -- many 2m repeaters/rigs still expect wide; narrow into a wide rig is 6 dB quieter.
FM_DEVIATION_CHOICES_HZ = (2500.0, 5000.0)
# --- FM-only voice stages after the shared dynamics chain (limiter), in this order:
# drive -> pre-emphasis -> clipper -> splatter low-pass -> subtone mix. Measured offline on
# da2jh-test.wav: without the drive the compressor (no makeup gain) left speech peaks at ~0.3,
# i.e. only ~800 Hz p99 deviation of 2.5 kHz; with these values p99 ~74 %, peak ~103 %
# (low-pass overshoot of the clipped peaks), ~1 % of samples clipped. SSB never sees them.
FM_DRIVE_DB = 12.0
FM_PREEMPH_DEFAULT = True
FM_PREEMPH_TAU_S = 750e-6  # narrowband voice FM (6 dB/oct across 300-3000 Hz), see emphasis.py
FM_PREEMPH_F_HI_HZ = 12_000.0
FM_CLIP_LEVEL = 0.75
FM_SPLATTER_CUTOFF_HZ = 3000.0
FM_SPLATTER_TRANS_HZ = 500.0
# Sub-audible tone (CTCSS/DCS) in FM mode: level as a fraction of FM_DEVIATION_HZ; the voice is
# scaled to (1 - level) while a tone is active so the total stays within FM_DEVIATION_HZ.
SUBTONE_LEVEL_DEFAULT_PCT = 12
SUBTONE_LEVEL_RANGE_PCT = (5, 25)
CTCSS_TONES_HZ = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2,
    110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2,
    165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5,
    206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
)
# Baseband mode's own deviation -- deliberately separate from
# FM_DEVIATION_HZ (a fixed narrowband-voice value): operator-adjustable
# via set_baseband_deviation(), sized via Carson's rule (BW ~=
# 2*(deviation+audio_bandwidth)) for whatever digimode content width is
# actually being fed in (RTTY/PSK31/Olivia/MFSK -- can span several kHz,
# wider than typical 3kHz voice/SSB audio). Default is double FM's value
# as a deliberately wider starting point, not tied to voice.
BASEBAND_DEVIATION_HZ = 5000.0
BASEBAND_DEVIATION_RANGE_HZ = (1_000.0, 15_000.0)
DEFAULT_NF_GAIN = 1.0  # manual audio drive multiplier, applied after the compressor

# --- NF dynamics processing: noise gate, compressor, smooth limiter -------
# Signal order: ptt_mute -> nf_filter -> gate -> agc -> compressor ->
# nf_gain -> limiter_smooth -> limiter (existing hard-clip safety backstop,
# unchanged). See pluto_tx/dynamics.py for the algorithm and pluto_tx/
# flowgraph.py for the wiring. Values below are starting points from general
# broadcast-audio convention, not yet re-validated against this project's
# actual mic/WAV levels -- treat as a reasonable default, not gospel.
AGC_ATTACK_RATE = 0.01  # analog.agc2_ff rates, per sample (see flowgraph.py)
AGC_DECAY_RATE = 1e-4
GATE_THRESHOLD_DB = -50.0
GATE_ALPHA = 0.0001  # analog.pwr_squelch_ff's internal averaging filter gain
GATE_RAMP_SAMPLES = 480  # ~10ms at AUDIO_RATE, sinusoidal attack/release ramp
GATE_BYPASS_THRESHOLD_DB = -100.0  # pwr_squelch_ff has no enable/disable API; this
# floor threshold is the bypass trick -- effectively never gates (see set_gate_enabled)

COMPRESSOR_THRESHOLD_DB = -18.0
COMPRESSOR_RATIO = 4.0  # whole number: the GUI's ratio slider is integer-stepped
COMPRESSOR_KNEE_DB = 6.0
COMPRESSOR_ATTACK_MS = 8.0
COMPRESSOR_RELEASE_MS = 120.0

LIMITER_THRESHOLD_DB = -3.0
LIMITER_RATIO = 20.0
LIMITER_KNEE_DB = 1.0
LIMITER_ATTACK_MS = 1.0
LIMITER_RELEASE_MS = 60.0

# --- M17 digital voice (optional -- needs gr-m17, see ./install.sh m17) ------
# Parameters below are taken from gr-m17's own real reference flowgraphs
# (examples/transmitterPLUTOSDR.grc), not re-derived from the M17 spec, and
# verified this session by an actual offline m17_coder->m17_decoder
# round-trip (encoded test bytes decoded correctly, including src/dst
# callsigns recovered from the LSF). The M17 branch deliberately bypasses
# nf_filter/gate/agc/compressor/nf_gain/limiter_smooth/limiter (the analog-
# modulation dynamics chain) -- it taps ptt_mute's output directly. Codec2
# has its own internal level handling; a broadcast-style compressor ahead of
# a low-bitrate vocoder is more likely to hurt intelligibility than help.
M17_CODEC2_RATE = 8_000  # codec2's fixed input rate
M17_SYMBOL_RATE = 4_800  # M17's native baud rate
M17_RRC_ALPHA = 0.5
M17_RRC_NTAPS = 81
M17_RRC_SPS = 10  # samples/symbol after RRC pulse shaping
M17_BASEBAND_RATE = M17_SYMBOL_RATE * M17_RRC_SPS  # 48,000 Hz, post-RRC/pre-FM-mod
M17_DEVIATION_HZ = 800.0  # FM deviation for the outer (+-1) symbol level

M17_DEFAULT_DST_CALLSIGN = "@ALL"  # standard M17 broadcast destination
M17_CALLSIGN_MAX_LEN = 9  # m17_coder truncates to this; GUI should validate the same

# unkey_ptt() in M17 mode can't cut RF instantly like FM/SSB -- the encoder
# needs a short tail (>= 1 final frame + eot_cnt EOT frames, ~80ms minimum
# with defaults) to actually transmit a clean EOT so the receiver doesn't
# hang. M17_EOT_HOLD_S is how long the GUI waits before lowering
# attenuation; M17_EOT_HOLD_WATCHDOG_S is a hard ceiling in case something
# goes wrong. Both are conservative placeholders -- gr-m17's real-hardware
# tail latency (scheduling/USB/IIOD buffering on top of the ~80ms
# theoretical minimum) is unmeasured; needs calibration against a real PTT
# release, which requires explicit operator approval to test (see README).
M17_EOT_HOLD_S = 0.4
M17_EOT_HOLD_WATCHDOG_S = 2.0

# --- FreeDV 2020/2020B digital voice (needs libcodec2 with LPCNet support --
# already a transitive dependency of the `gnuradio` apt package via
# libgnuradio-vocoder, confirmed this session; no separate install script
# needed, unlike M17). freedv_tx() outputs a plain modulated AUDIO waveform
# (not IQ symbols like M17), so the FreeDV branch reuses this app's existing
# Hilbert-based USB modulation technique (its own dedicated instances) --
# see pluto_tx/flowgraph.py. Like M17, bypasses the analog dynamics chain
# (nf_filter/gate/agc/compressor/nf_gain/limiter_smooth/limiter): compressing/
# AGC-ing an already-modulated OFDM waveform would corrupt it.
FREEDV_SPEECH_RATE = 16_000  # freedv_get_speech_sample_rate(), fixed for 2020/2020B
FREEDV_MODEM_RATE = 8_000  # freedv_get_modem_sample_rate(), fixed for 2020/2020B
# Mirrors freedv_ctypes.FREEDV_MODE_2020 (kept as a plain int here so config.py
# stays free of the gnuradio/ctypes import, matching M17's constants above).
FREEDV_DEFAULT_MODE = 8  # FREEDV_MODE_2020 (vs. FREEDV_MODE_2020B = 16)

FREEDV_CALLSIGN_MAX_LEN = 9  # matches M17_CALLSIGN_MAX_LEN; reliable_text itself allows more

# --- Digitext (waterfall-text digimode, pluto_tx/digitext.py) --------------
# Renders ASCII text to a pixel bitmap (Pillow) and encodes it via direct
# additive sine-tone synthesis so ANY receiver's FFT/waterfall shows the
# text, right-side up and readable -- see digitext.py's module docstring for
# the exact column->frequency/row->time mapping and the horizontal/vertical
# layout distinction. Like M17/FreeDV, bypasses the analog dynamics chain
# (nf_filter/gate/agc/compressor/nf_gain/limiter_smooth/limiter) and, unlike
# ALL of them, doesn't tap ptt_mute's mic/file audio at all -- the "source"
# is the typed text, not live audio, so there's nothing upstream to mute.
#
# Second real-hardware round this session: the FIRST implementation (an
# inverse-STFT/overlap-add encoding, with DIGITEXT_FRAME_LEN/_HOP_LEN/
# _ROW_HOLD_FRAMES -- since removed) turned out to only reconstruct cleanly
# when a receiver's OWN analysis FFT happened to match those internal
# parameters -- verified offline this session: the same signal looked
# reasonable under matching analysis parameters but degraded into
# unrecognizable noise under an independent, mismatched FFT size, which is
# exactly what any real, independent receiver (SDR++, GQRX, RTL-SDR) is.
# Replaced with direct additive tone synthesis (see digitext.py), which has
# no such dependency. A second finding: many simultaneous close-together
# tones (a solid letter stroke needs several adjacent columns) beat/
# interfere and can look patchy in a short observation window -- addressed
# by DIGITEXT_COL_DOWNSAMPLE (fewer, coarser columns) and generous
# DIGITEXT_HZ_PER_COL/_ROW_DWELL_S (wide separation, long per-row dwell, so
# a real continuously-scrolling waterfall gets many independent looks per
# row instead of depending on any single snapshot).
#
# All values below are again a first estimate for the NEW encoding,
# informed by this session's offline diagnosis (not yet a second real
# on-air confirmation) -- see README's Digitext section for the full
# writeup and what's still open.
DIGITEXT_DEFAULT_TEXT = "DA2JH"
DIGITEXT_MAX_TEXT_LEN = 40  # a sanity cap only (avoid a runaway-long message) -- there is
# deliberately no bandwidth cap/warning any more (removed by explicit request); the GUI's live
# estimate label still shows the projected bandwidth, it just no longer blocks or flags anything.
DIGITEXT_FONT_SIZE_PX = 16
DIGITEXT_SAMPLE_RATE = AUDIO_RATE  # reused -- goes through the same Hilbert/SSB chain as FreeDV
DIGITEXT_COL_DOWNSAMPLE = 1  # 1 = no downsampling -- a real-hardware test this session found that
# max-pooling adjacent columns (a previous value of 2) merges thin strokes/gaps together, destroying
# letter shapes outright (verified: a binary-thresholded render of the downsampled bitmap was
# unreadable even though the SAME text at native resolution was clearly "DA2JH") -- bandwidth is
# instead managed via DIGITEXT_HZ_PER_COL and the operator's own zoom-factor choice (GUI, 1x-8x).
DIGITEXT_HZ_PER_COL = 45.0  # Hz between adjacent logical columns -- wide enough to resist inter-tone beating
DIGITEXT_ROW_DWELL_S = 0.15  # seconds each image row is held -- real feedback this session: at the
# original 0.35s, letters looked horizontally stretched/squashed on a real waterfall (12 rows * 0.35s
# = 4.2s tall vs. 50 cols * 45Hz = 2250Hz wide for "DA2JH" -- a very flat aspect ratio) and the
# operator asked for rows to play faster. Still long enough to give a real, continuously-scrolling
# waterfall multiple independent FFT looks per row (the original anti-beating reason for holding each
# row at all, see encode_bitmap_to_audio's docstring) -- just less of a margin than before. If beating/
# patchiness reappears on real hardware, raise this back up rather than reducing DIGITEXT_HZ_PER_COL,
# which exists for the same reason.
# Lowest frequency bin used -- a REAL bug found and fixed on real hardware
# this session: this used to be ~23Hz (2 bins), deep in hilbert_fc(401,
# WIN_HAMMING)'s poor-response dead zone near DC (same transformer design
# as digitext_ssb_mod), which visibly collapsed the intended readable text
# into an unreadable, ultra-narrowband blob on a real receiver's waterfall.
# Raised from an initially-tried 300Hz to 4000Hz after a SECOND real-hardware
# finding: real over-the-air Pluto TX captures showed only ~13-18dB image
# (mirror) sideband suppression, vs. 60-94dB measured for the exact same
# digital signal at every stage up to the DAC in isolated chain tests. This
# proves the digital/software path is clean and the residual mirror image is
# an analog AD9361 TX IQ-imbalance characteristic of this hardware (already
# documented separately for FreeDV's OFDM signal in this project's history),
# not a Digitext bug -- so it cannot be fixed in software. 4000Hz instead
# pushes the real signal and its mirror far enough apart that they no longer
# visually overlap near the carrier; both real over-the-air tests (horizontal
# "DA2JH", vertical "DA2") confirmed the mirror is no longer visible even
# though the underlying ~13-18dB suppression ratio is unchanged.
DIGITEXT_MIN_FREQ_HZ = 4000.0  # default value AND the GUI offset slider's maximum (see below)
# Slider floor, by explicit request ("Slider... 4000Hz soll das Maximum sein, ich
# würde gerne kleinere Werte probieren") -- 300Hz is the lowest value this session
# already found safe from the DC dead zone above (bug 1), so it's a sensible floor
# for hands-on experimentation; going lower risks reintroducing that exact issue.
# The mirror-image trade-off (bug 5 above) is a spectrum of "how separated do the
# real signal and its mirror look", not a hard pass/fail line -- letting the
# operator slide down from the known-good 4000Hz and directly see the real result
# on their own receiver is more useful than a second guessed "safe" constant.
DIGITEXT_MIN_FREQ_HZ_FLOOR = 300.0
DIGITEXT_TRANSCEIVER_MIN_FREQ_HZ = 400.0  # about 2.2 kHz of text then fits a transceiver's SSB filter
# True silence appended after the message -- belt-and-suspenders alongside
# the GUI's auto-unkey timer for a second REAL bug found this session: RF
# continued transmitting (looked like an unmodulated carrier) well past
# when the message should have ended. Guarantees the modulator's LAST
# input is genuine silence regardless of exact auto-unkey timing.
DIGITEXT_TAIL_S = 0.15
# Unconditional backstop, in addition to the primary GUI auto-unkey timer
# (digitext_duration_s, itself now includes DIGITEXT_TAIL_S) -- mirrors the
# already-established M17_EOT_HOLD_WATCHDOG_S pattern above ("a hard
# ceiling in case something goes wrong"). Forces unkey_ptt() this long
# AFTER the primary timer was supposed to have already fired, regardless of
# self.tb.keyed state -- calling unkey_ptt() again when already unkeyed is
# a harmless no-op.
DIGITEXT_AUTO_UNKEY_WATCHDOG_S = 2.0

# --- File Broadcast (repetitive file-broadcast mode, private-link only --
# see pluto-tx-file-broadcast-briefing.md and the plan at
# ~/.claude/plans/swirling-waddling-noodle.md). GFSK PHY parameters below
# are the exact, real-hardware-verified result of Phase 0's staged
# complexity/bandwidth test ladder (2026-09-11 session, direct-cable +
# 40dB-attenuator bench link, Pluto TX -> RTL-SDR RX): 100kbaud, h=1
# (deviation = symbol_rate/2), BT=0.35, with digital.gfsk_demod's OWN
# gain_mu explicitly set to 0.005 (NOT its default 0.175, which
# reproducibly cycle-slips mid-transmission at this rate -- see the plan's
# Phase 0 progress log) gave BER well under 0.2% on real hardware, twice,
# reproducibly. h=1 instead of the plan's originally-PLANNED h~=0.5: real
# testing found h=0.5 has a much tighter, not-yet-solved SNR/noise margin
# at this rate on this specific hardware pairing -- h~=0.5 was always
# flagged in the plan as a planning-stage estimate to be calibrated by the
# real test, not a fixed requirement.
#
# MUST STAY IN SYNC with pluto_advanced_rx/config.py's mirrored copy of
# these same PHY values -- this project's established pattern for TX/RX
# constants that must match exactly across the two independent app
# packages (see e.g. rade_ctypes.py's own per-package copies). A mismatch
# here silently breaks the real link (wrong deviation/rate assumed by the
# demodulator), not a loud error.
FILEBROADCAST_SYMBOL_RATE_HZ = 100_000.0
FILEBROADCAST_DEVIATION_HZ = 50_000.0  # h=1 (deviation = symbol_rate/2)
FILEBROADCAST_BT = 0.35
# samples/symbol: gives working_rate = SYMBOL_RATE*SPS = 500,000Hz, which
# divides Pluto's fixed 2.5MHz TX rate cleanly (interpolation=5) -- the
# EXACT sps/working_rate combination Phase 0's final real-hardware test
# verified (>=8 taps/branch in the polyphase TX resampler, the confirmed
# root cause of Stage 4's original failure -- see the plan). Do not change
# this without re-verifying taps/branch against whatever TX device's actual
# quad_rate is in use.
FILEBROADCAST_SPS = 5
FILEBROADCAST_WORKING_RATE_HZ = FILEBROADCAST_SYMBOL_RATE_HZ * FILEBROADCAST_SPS  # 500,000 Hz
# RX-only (digital.gfsk_demod's symbol_sync_ff loop bandwidth) -- listed
# here anyway (TX never reads it) purely so both config.py copies carry the
# complete, matched parameter set in one place, per the "must stay in sync"
# note above.
FILEBROADCAST_GAIN_MU = 0.005

# --- Frame format sizing: CHUNK_SIZE trades per-frame overhead (14 fixed
# bytes: SYNC_WORD not counted -- see filebroadcast.py -- + type/file_id/
# offset/length/crc16) against per-frame SURVIVAL PROBABILITY at the real
# measured link BER (a single bit error anywhere in a frame fails its
# CRC-16, discarding the whole frame -- expected/designed-for, since the
# round-robin rotation retries every chunk repeatedly, but a smaller chunk
# obviously fails less often per attempt). At CHUNK_SIZE=200 (an earlier,
# unconsidered default) and Phase 0's real measured BER range
# (0.06%-0.2%), a 214-byte/1712-bit frame's survival probability is only
# ~11-36% per rotation pass -- computed (not guessed) as
# (1-ber)**(frame_bytes*8). CHUNK_SIZE=64 (78-byte/624-bit frames) raises
# that to ~44-69% over the same BER range, a real, worthwhile improvement
# for how fast a file actually completes, at a modest overhead cost
# (14/64=22% vs 14/200=7%) -- picked deliberately, not a round number.
FILEBROADCAST_CHUNK_SIZE = 64
FILEBROADCAST_MAX_FILENAME_LEN = 64  # matches filebroadcast.MAX_FILENAME_LEN

# --- PSK31 (BPSK31 keyboard-to-keyboard chat digimode) -- see
# pluto_tx/psk31.py and the plan at ~/.claude/plans/swirling-waddling-noodle.md.
# Symbol rate is fixed by international PSK31 convention, not adjustable.
PSK31_SYMBOL_RATE_HZ = 31.25
# Real, measured finding (post-Phase-5 session): a real over-the-air
# capture at the original 1500Hz default showed THREE distinct peaks
# close together in the waterfall/spectrum -- the real PSK31 tone, a
# carrier/LO-leakage spike near 0Hz, and a mirror-image spur (confirmed,
# via a no-TX control capture, to be caused by our own transmission, not
# external RF) -- this is the SAME already-documented AD9361 TX IQ-
# imbalance mirror-image characteristic behind DIGITEXT_MIN_FREQ_HZ's own
# real-hardware finding (~13-18dB image suppression measured for this
# exact Hilbert-based USB modulation chain, an analog hardware
# characteristic, not fixable in software), just far more visible here
# because 1500Hz sits much closer to the carrier than Digitext's own
# 4000Hz default. Raised to 2500Hz -- doubles the carrier-to-signal
# separation (and therefore the signal-to-mirror separation too, since
# the mirror sits at -tone_hz) -- while staying within PSK31_TONE_RANGE_HZ
# below and the conventional SSB voice passband PSK31 traffic expects for
# real interop (unlike Digitext, which has no such convention constraint
# and can use a far higher offset).
PSK31_DEFAULT_TONE_HZ = 2500.0
# Sanity range for the operator's tone-offset control (mirrors
# DIGITEXT_MIN_FREQ_HZ_FLOOR/DIGITEXT_MIN_FREQ_HZ's own offset-slider
# idiom) -- a typical SSB voice passband.
PSK31_TONE_RANGE_HZ = (300.0, 2700.0)
PSK31_MAX_TEXT_LEN = 120  # a sanity cap only, mirrors DIGITEXT_MAX_TEXT_LEN
# Real, measured finding from this mode's own Phase 0 real-hardware
# testing: the receiver's Costas loop (carrier phase) and symbol_sync_ff
# (symbol timing) genuinely need real SETTLE TIME on real hardware to
# reach stable lock, not the tens-of-milliseconds scale GFSK's own
# preamble needed. Each idle preamble character costs exactly 3 bits
# (Varicode "1" for space + the "00" inter-character separator), i.e.
# `chars * 3 / PSK31_SYMBOL_RATE_HZ` real seconds -- Phase 0's own
# original write-up here MISCALCULATED this as ~1 bit/char (a 3x
# underestimate, caught and fixed during the Phase 4.5 rework below) --
# 16 chars is really ~1.54s (not "~0.5s"), 60 chars ~5.76s (not "~1.9s"),
# 150 chars ~14.4s (not "~4.8s").
#
# Phase 0 (original design: narrow +-100Hz static passband, small-deadband
# periodic external retune): 16 chars alone was NOT sufficient (looked
# adequate on one short test message, but a longer message revealed real,
# reproducible mid-transmission decode failure); 60 chars still failed;
# 150 chars worked reproducibly; shipped at 200 chars (~19.2s) as margin.
#
# Phase 4.5 (this rework: wide +-700Hz static passband, fast Costas loop,
# large-deadband coarse-only external retune -- see pluto_advanced_rx/
# config.py's own PSK31_AFC/PSK31_XLATE_CUTOFF_HZ/PSK31_LOOP_BW comments):
# the redesigned chain locks MUCH faster -- real over-the-air re-testing
# with the actual PlutoTxFlowgraph/AdvancedRxFlowgraph classes found even
# 16 chars (~1.54s) decoded a short message correctly, and 30 chars
# (~2.88s) AND 60 chars (~5.76s) both decoded a longer (70-char) message
# 100% correctly, reproducibly, using the real production AFC poll cadence
# (PSK31_AFC_POLL_INTERVAL_S=2.0s). Set to 60 chars -- 2x margin above the
# also-confirmed-working 30 chars, comfortably above one AFC poll interval
# so the coarse correction reliably lands during the preamble rather than
# the real payload -- a large reduction from the old 200 (19.2s), not a
# re-verification of that old value under the new design.
PSK31_PREAMBLE_CHARS = 60
PSK31_TAIL_S = 0.15  # mirrors DIGITEXT_TAIL_S's own real-hardware-motivated rationale
# Unconditional backstop watchdog, mirrors DIGITEXT_AUTO_UNKEY_WATCHDOG_S.
PSK31_AUTO_UNKEY_WATCHDOG_S = 2.0
# Real, measured, and important caveat: this specific Pluto+RTL-SDR
# pairing shows a REAL frequency offset between TX and RX that DRIFTS --
# both slowly between separate sessions (Phase 0: >150Hz over ~40 minutes)
# and, found later (Phase 4.5), continuously and much faster WITHIN a
# single message (~4-19Hz/s, ~400-500Hz over ~25s, never leveling off).
# PSK31's tiny occupied bandwidth makes this a serious problem a fixed/
# hardcoded correction cannot solve. There is deliberately NO frequency-
# correction constant here: pluto_advanced_rx (which actually receives)
# owns a real, working AFC -- see its own config.py's PSK31_AFC_*/
# PSK31_XLATE_CUTOFF_HZ/PSK31_LOOP_BW comments for the current design
# (reuses pluto_advanced_rx/rade_autotune.py's Auto Fine-Tune machinery
# for coarse acquisition, combined with a wide passband + fast Costas loop
# so the receiver's own carrier tracking absorbs ordinary continuous
# drift) and psk31_afc_step()'s docstring for the real-hardware findings
# that shaped it, including two earlier designs that were tried and
# rejected.

# --- RTTY (2-tone FSK, Baudot/ITA2 US-commercial-variant digimode) --
# see pluto_tx/rtty.py. Unlike PSK31's fixed 31.25 baud, both baud rate
# and shift (mark/space tone separation) are real, user-adjustable
# settings here -- matching real RTTY practice where different bands/
# eras/services use different combinations.
RTTY_BAUD_RATE_DEFAULT = 45.45  # the classic ham-RTTY "60wpm" rate
RTTY_BAUD_RATE_PRESETS = (45.45, 50.0, 75.0, 100.0)
RTTY_SHIFT_HZ_DEFAULT = 170.0  # the standard narrow-shift ham RTTY convention
RTTY_SHIFT_HZ_PRESETS = (170.0, 425.0, 850.0)
# Mark=2125Hz/Shift=170Hz (Space=2295Hz) is the conventional HF-RTTY
# audio tone pair used by countless real rigs/software (fldigi, MMTTY,
# etc.) -- picked as this project's default for the same interop reason
# PSK31_DEFAULT_TONE_HZ was picked to sit inside the normal SSB voice
# passband.
RTTY_MARK_HZ_DEFAULT = 2125.0
RTTY_MARK_HZ_RANGE = (300.0, 2700.0)  # mirrors PSK31_TONE_RANGE_HZ's own SSB-passband rationale
RTTY_STOP_BITS = 1.5  # standard for ham RTTY regardless of baud rate; not exposed as a separate setting
RTTY_MAX_TEXT_LEN = 120  # mirrors PSK31_MAX_TEXT_LEN
# Continuous idle-mark preamble duration, letting the RX chain's filters/
# AGC settle before real content starts -- deliberately NOT an
# alternating "RY diddle" pattern, which would generate spurious
# mark->space edges against this project's open-loop, edge-triggered RX
# deframer (see pluto_tx/rtty.py's module docstring for the real
# encode/decode round-trip test that caught this).
RTTY_PREAMBLE_S = 1.0
RTTY_TAIL_S = 0.2  # mirrors PSK31_TAIL_S's own real-hardware-motivated rationale
RTTY_AUTO_UNKEY_WATCHDOG_S = 2.0  # mirrors PSK31_AUTO_UNKEY_WATCHDOG_S

# --- DMR direct mode (pluto_tx/dmr_codec.py, dmr.py) ---------------------------------------------------------
# After the PTT release the call is completed (up to a superframe of 360 ms and the terminator), then the buffers
# between the encoder and the antenna have to run empty before the transmitter is turned down.
DV_DRAIN_S = 0.9  # digital voice: the silence sent ahead (DMR 240 ms, D-STAR 120 ms) is part of that
DV_TAIL_TIMEOUT_S = 3.0  # turned down at the latest then, whatever the encoder says

# --- Repeat series for the one-shot digimodes (GUI and CLI) ---
REPEAT_COUNT_MAX = 999  # transmissions per PTT press (1 = send once)
REPEAT_INTERVAL_RANGE_S = (1.0, 86400.0)  # pause between the end of one transmission and the start of the next
REPEAT_INTERVAL_DEFAULT_S = 10.0

# --- APRS (AX.25, AFSK 1200 Bd), see pluto_tx/aprs.py / aprs_codec.py
APRS_FREQ_HZ = 144_800_000  # the European APRS channel
APRS_DEVIATION_HZ = 3000.0
APRS_TX_TAIL_S = 0.4
APRS_SOUNDCARD_LEVEL = 0.5  # to a radio's microphone input: it adds its own pre-emphasis
APRS_MIN_INTERVAL_S = 30.0  # the channel is shared: sooner than this gets a warning, an automatic answer does not go out
APRS_DEFAULT_PATH = ("WIDE1-1", "WIDE2-1")
APRS_PATHS = (("WIDE1-1", "WIDE2-1"), ("WIDE2-1",), ())
APRS_DEFAULT_SYMBOL = "/-"  # a house: this is a home station by default
APRS_DESTINATION = "APZPTX"  # APZ is the range reserved for experimental software

# --- POCSAG paging (ITU-R M.584), see pluto_tx/pocsag.py / pocsag_codec.py ---
POCSAG_BAUD_PRESETS = (512, 1200, 2400)
POCSAG_BAUD_DEFAULT = 1200
POCSAG_DEVIATION_HZ = 4500.0  # standard: +-4.5 kHz on 25 kHz channels; logic 1 = lower frequency
POCSAG_DEFAULT_RIC = 1234567  # test RIC, not a real subscriber
POCSAG_MAX_TEXT_LEN = 120
POCSAG_TX_TAIL_S = 0.4  # hold after the audio ends (resampler/sink latency), then unkey
POCSAG_AUTO_UNKEY_WATCHDOG_S = 2.0
POCSAG_SOUNDCARD_LEVEL = 0.7  # output level to a sound card (radio data/mic input); set the radio's input for +-4.5 kHz

# --- LoRa Mesh (Meshtastic/MeshCore interop, PHY not yet built -- Phase 0
# of /home/hammesj/.claude/plans/swirling-waddling-noodle.md) -- via
# gr-lora_sdr (./install.sh lora, optional GPL-3.0 dependency, gated like
# gr-m17/M17_AVAILABLE once the actual mode exists). SF/BW/CR and region
# frequency ranges below are NOT guessed: EU_433/EU_868 range, duty-cycle,
# and power-limit values were fetched directly from Meshtastic firmware's
# own source (RadioInterface.cpp's RDEF() region table) this session, and
# LongFast's SF/BW/CR from the project's Meshtastic protocol reference
# (see the plan's Referenzmaterial section). MeshCore-EU's preset is the
# project's own already-cited reference default.
#
# regulatory_label/ham_mode_required encode the plan's central regulatory
# finding: 433 MHz sits inside the German 70cm amateur allocation (RED
# self-build exemption applies, but Ham Mode -- no encryption + periodic
# callsign ID -- is legally REQUIRED there); 868 MHz is pure ISM/SRD
# (certification status for uncertified Pluto/HackRF hardware is
# genuinely unresolved -- a risk the user has knowingly accepted -- but
# no amateur-radio encryption restriction applies there, and duty-cycle
# is the only hard SRD limit to enforce). See the plan's own
# "Regulatorik" section for the full analysis; this must stay visible in
# the GUI once built, not just documented here.
@dataclass(frozen=True)
class LoraPreset:
    name: str
    frequency_hz: float
    spreading_factor: int
    bandwidth_hz: float
    coding_rate: str  # e.g. "4/5"
    duty_cycle_limit: float  # 0.10 = 10%, the SRD limit this preset's band enforces
    ham_mode_required: bool  # True only on amateur-allocated spectrum (433 MHz)
    regulatory_label: str  # shown in the GUI, must stay attached to the preset, not just this file
    # Meshtastic only: the primary channel's default name (= the modem preset's display name). It feeds
    # the packet's channel-hash byte AND (via djb2 hash) the frequency slot the firmware picks.
    default_channel_name: str = "LongFast"
    # True only for PHY parameter sets measured against a real Meshtastic node. Everything else is
    # built from the firmware's preset table but its on-air sync symbols are extrapolated.
    phy_verified: bool = False
    # On-air framing that is not part of SF/BW/CR: preamble length in symbols and the sync word.
    # sync_word None = Meshtastic's measured sync symbols (meshtastic_sync_symbols(sf)); an int is a
    # sync-word byte (MeshCore: 0x12 -> symbols 8, 16), a 2-tuple raw symbol values.
    preamble_len: int = 16
    sync_word: object = None


# Meshtastic EU_433 region: 433.0-434.0 MHz, 10% duty cycle, 10 dBm power
# limit -- from RDEF(EU_433, 433.0f, 434.0f, 10, 0, 10, true, false, false)
# in Meshtastic firmware's src/mesh/RadioInterface.cpp (fetched, not
# assumed). The carrier of each Meshtastic preset below is computed with
# the firmware's own slot formula (meshtastic_channel_frequency_hz()).
LORA_MESHTASTIC_EU433_FREQ_RANGE_HZ = (433_000_000.0, 434_000_000.0)
LORA_MESHTASTIC_EU433_DUTY_CYCLE = 0.10
LORA_MESHTASTIC_EU433_POWER_LIMIT_DBM = 10.0

# Meshtastic EU_868 region: 869.4-869.65 MHz (a NARROW slice, not "868
# MHz" generically), 10% duty cycle, 27 dBm power limit -- from
# RDEF(EU_868, 869.4f, 869.65f, 10, 0, 27, false, false, false), same
# source. Note Meshtastic's own EU_868 region already enforces the
# correct 10% SRD duty-cycle limit -- MeshCore's own ~50% default (see
# MeshCore preset below) does NOT, and must be overridden.
LORA_MESHTASTIC_EU868_FREQ_RANGE_HZ = (869_400_000.0, 869_650_000.0)
LORA_MESHTASTIC_EU868_DUTY_CYCLE = 0.10
LORA_MESHTASTIC_EU868_POWER_LIMIT_DBM = 27.0

# Real on-air Meshtastic LoRa framing, MEASURED (not assumed) from a real
# capture of a stock Heltec V3 (2026-09-19, manual symbol-level dechirp of
# the recorded burst, then confirmed by frame_sync's own "netid1/netid2"
# diagnostic): 16 preamble upchirps, and the two sync-word symbol VALUES
# are (16, 2008). NOT derivable from a single sync-word byte via the
# usual (nibble << 3) rule -- 2008 is not a multiple of 8 -- which is why
# no sync_word byte value (0x12, 0x2B, ...) ever matched, on either the RX
# or the TX side. gr-lora_sdr's modulate/frame_sync accept a 2-element
# list as raw symbol values, bypassing that rule. See pluto_tx/lora.py.
MESHTASTIC_PREAMBLE_LEN = 16
MESHTASTIC_SYNC_SYMBOLS = (16, 2008)  # at SF11; other SFs: meshtastic_sync_symbols(sf), defined below

def meshtastic_sync_symbols(sf: int):
    """On-air sync symbol values for Meshtastic at spreading factor `sf`.
    MEASURED only at SF11 (16, 2008) -- see MESHTASTIC_SYNC_SYMBOLS. The
    other SFs use the extrapolation (16, 2**sf - 40): 2008 is the nominal
    88 (= 0xB << 3) with the SF-7 upper symbol bits all set, and that
    formula reproduces 2008 at SF11. Unverified elsewhere -- check against a
    real node before trusting a preset (LoraPreset.phy_verified)."""
    return (16, 2 ** sf - 40)


def meshtastic_channel_name_hash(name: str) -> int:
    """djb2, exactly as the firmware's hash() in RadioInterface.cpp."""
    h = 5381
    for c in name.encode("utf-8"):
        h = (h * 33 + c) & 0xFFFFFFFF
    return h


def meshtastic_channel_frequency_hz(region_start_hz: int, region_end_hz: int, bandwidth_hz: int,
                                    channel_name: str) -> float:
    """Carrier the Meshtastic firmware picks for a primary channel: the region
    is cut into floor(span / bw) slots and slot = djb2(channel name) % slots
    (RadioInterface.cpp applyModemConfig(); EU regions have spacing 0)."""
    n_slots = (int(region_end_hz) - int(region_start_hz)) // int(bandwidth_hz)
    slot = meshtastic_channel_name_hash(channel_name) % n_slots
    return float(region_start_hz + bandwidth_hz // 2 + slot * bandwidth_hz)


# Meshtastic modem presets (firmware src/mesh/MeshRadio.h modemPresetToParams()
# + DisplayFormatters.cpp for the names; the display name is also the default
# primary channel name): (display name, SF, bandwidth Hz, coding rate).
MESHTASTIC_MODEM_PRESETS = (
    ("LongFast", 11, 250_000, "4/5"),
    ("LongModerate", 11, 125_000, "4/8"),  # firmware display name is "LongMod"
    ("LongSlow", 12, 125_000, "4/8"),
    ("MediumFast", 9, 250_000, "4/5"),
    ("MediumSlow", 10, 250_000, "4/5"),
    ("ShortFast", 7, 250_000, "4/5"),
    ("ShortSlow", 8, 250_000, "4/5"),
    ("ShortTurbo", 7, 500_000, "4/5"),
    ("LongTurbo", 11, 500_000, "4/8"),
)
_MESHTASTIC_CHANNEL_NAME = {"LongModerate": "LongMod"}  # display name differs from the preset title

_EU433_LABEL = (
    "433 MHz -- amateurfunkrechtlich abgesichert (DE 70cm-Band, "
    "RED-Eigenbau-Ausnahme), Ham Mode Pflicht (keine Verschluesselung, Rufzeichen-ID)"
)
_EU868_LABEL = (
    "868 MHz -- ISM/SRD, Zertifizierungsstatus fuer unzertifizierte "
    "Pluto/HackRF-Hardware ungeklaert (eigenes Risiko), kein Ham Mode "
    "noetig, Verschluesselung erlaubt, 10% Duty-Cycle zwingend"
)


def _meshtastic_presets():
    regions = (
        ("EU433", LORA_MESHTASTIC_EU433_FREQ_RANGE_HZ, LORA_MESHTASTIC_EU433_DUTY_CYCLE, True, _EU433_LABEL),
        ("EU868", LORA_MESHTASTIC_EU868_FREQ_RANGE_HZ, LORA_MESHTASTIC_EU868_DUTY_CYCLE, False, _EU868_LABEL),
    )
    for title, sf, bw, cr in MESHTASTIC_MODEM_PRESETS:
        channel = _MESHTASTIC_CHANNEL_NAME.get(title, title)
        for region, (lo, hi), duty, ham, label in regions:
            if hi - lo < bw:
                continue  # the firmware refuses a preset wider than the region (EU868: no 500 kHz presets)
            yield LoraPreset(
                name=f"Meshtastic {title} ({region})",
                frequency_hz=meshtastic_channel_frequency_hz(int(lo), int(hi), bw, channel),
                spreading_factor=sf, bandwidth_hz=float(bw), coding_rate=cr,
                duty_cycle_limit=duty, ham_mode_required=ham, regulatory_label=label,
                default_channel_name=channel, phy_verified=(title == "LongFast"),
            )


_MESHCORE_868_LABEL = (
    "868 MHz -- ISM/SRD, Zertifizierungsstatus ungeklaert (eigenes "
    "Risiko), kein Ham Mode noetig (MeshCore-Text ist immer verschluesselt), 10% "
    "Duty-Cycle zwingend durchsetzen (MeshCores Standardverhalten NICHT uebernehmen)"
)

LORA_PRESETS = tuple(_meshtastic_presets()) + (
    LoraPreset(
        name="MeshCore EU/UK Narrow",
        frequency_hz=869_618_000.0,
        spreading_factor=8, bandwidth_hz=62_500.0, coding_rate="8",
        duty_cycle_limit=0.10,  # NOT MeshCore's own ~50% default -- must be enforced independently, see above
        ham_mode_required=False,
        regulatory_label=_MESHCORE_868_LABEL,
        # Measured 2026-09-20 on a real Heltec V3 (HackRF IQ + ESP32/SX1276 reference packets): 32 preamble
        # upchirps, sync symbols (8, 16) = sync word 0x12, CR 4/8, SF8, 62.5 kHz; our TX chirp symbols and our RX
        # decoder match those bursts symbol for symbol.
        preamble_len=32, sync_word=0x12, phy_verified=True,
    ),
    LoraPreset(
        name="MeshCore EU/UK 250 kHz (unverified)",
        frequency_hz=869_525_000.0,
        spreading_factor=11, bandwidth_hz=250_000.0, coding_rate="5",
        duty_cycle_limit=0.10, ham_mode_required=False,
        regulatory_label=_MESHCORE_868_LABEL,
        preamble_len=32, sync_word=0x12, phy_verified=False,
    ),
)

# Presets the apps expose as the Meshtastic and MeshCore digimodes (TX + RX).
MESHTASTIC_PRESETS = tuple(p for p in LORA_PRESETS if p.name.startswith("Meshtastic"))
MESHCORE_PRESETS = tuple(p for p in LORA_PRESETS if p.name.startswith("MeshCore"))
MESHTASTIC_MODEM_NAMES = tuple(m[0] for m in MESHTASTIC_MODEM_PRESETS)


def meshtastic_preset_index(modem: str, region: str) -> int:
    """Index into MESHTASTIC_PRESETS for e.g. ("ShortFast", "EU868"); raises
    ValueError if that combination doesn't exist (no 500 kHz presets on EU868)."""
    wanted = f"Meshtastic {modem} ({region.upper()})"
    for i, p in enumerate(MESHTASTIC_PRESETS):
        if p.name == wanted:
            return i
    raise ValueError(f"no preset {modem!r} in region {region.upper()} "
                     f"(the region is narrower than the preset's bandwidth)")


# Meshtastic TX. Text payload limit in UTF-8 bytes: the LoRa payload ceiling is
# 255 B, minus the 16 B mesh header, minus protobuf framing/overhead; 200 is
# the conservative value the official apps also use.
MESHTASTIC_TEXT_MAX_BYTES = 200
# Hop limit for packets we originate (Meshtastic default is 3). Nearby nodes
# will rebroadcast up to this many hops -- keep it low to not load the mesh.
MESHTASTIC_DEFAULT_HOP_LIMIT = 3
MESHTASTIC_MAX_HOP_LIMIT = 7
# Seconds of RF hold after the computed airtime before the one-shot PTT auto-
# unkeys: covers the encoder's trailing silence (20 symbols), the delay block
# (10 symbols) and resampler/sink latency, so the frame's last symbol is out.
MESHTASTIC_TX_TAIL_S = 0.6
# Hard watchdog for a hung one-shot TX beyond airtime + tail (seconds).
MESHTASTIC_TX_WATCHDOG_MARGIN_S = 3.0
# Meshtastic app-visible default channel PSK shorthand ("AQ==" == 0x01).
MESHTASTIC_DEFAULT_PSK_B64 = "AQ=="
# Analog RF bandwidth to request from the TX device while a LoRa preset is
# active (the Pluto default of 200 kHz would clip the +-125 kHz LongFast edges).
LORA_TX_RF_BANDWIDTH_MARGIN = 1.2

# German amateur radio band edges, used only for a non-blocking sanity
# warning in the GUI -- independent of which TX device backend is active.
# German amateur bands, licence class A (AFuV Anlage 1). HF: every band, so digimodes (FT8/JS8/...) work on all
# of them -- the Pluto+ itself only transmits from 47 MHz up (devices/pluto.py), HF needs the HackRF or a radio
# via Soundcard/AIOC. Further bands (6 m, 4 m, 9 cm and up) only once checked against the AFuV.
DE_AMATEUR_BANDS_HZ = [
    ("160m", 1_810_000, 2_000_000),
    ("80m", 3_500_000, 3_800_000),
    ("60m", 5_351_500, 5_366_500),
    ("40m", 7_000_000, 7_200_000),
    ("30m", 10_100_000, 10_150_000),
    ("20m", 14_000_000, 14_350_000),
    ("17m", 18_068_000, 18_168_000),
    ("15m", 21_000_000, 21_450_000),
    ("12m", 24_890_000, 24_990_000),
    ("10m", 28_000_000, 29_700_000),
    ("6m", 50_000_000, 52_000_000),
    ("4m", 70_000_000, 70_500_000),
    ("2m", 144_000_000, 146_000_000),
    ("70cm", 430_000_000, 440_000_000),
    ("23cm", 1_240_000_000, 1_300_000_000),
    ("13cm", 2_320_000_000, 2_450_000_000),  # the ESP32-S3 device sends only here
]


def in_amateur_band(freq_hz: float):
    """Return the band name containing freq_hz, or None if out of all known bands."""
    for name, lo, hi in DE_AMATEUR_BANDS_HZ:
        if lo <= freq_hz <= hi:
            return name
    return None


# --- FT8 (pluto_tx/ft8.py, RX: pluto_advanced_rx/ft8_decoder.py) -------------------------------------
# Audio frequency of tone 0 (the signal occupies tone_hz .. tone_hz + 50 Hz), inside the SSB passband.
FT8_DEFAULT_TONE_HZ = 1500.0
FT8_TONE_RANGE_HZ = (200.0, 2900.0)
FT8_IQ_LEVEL = 0.7            # constant-envelope signal, same headroom as the other digimodes
FT8_SOUNDCARD_LEVEL = 0.5     # audio level into Soundcard/AIOC (the radio's mic input)
FT8_TAIL_S = 0.1
FT8_AUTO_UNKEY_WATCHDOG_S = 2.0
# Signals start 0.5 s into the 15 s UTC slot (WSJT-X convention; receivers accept roughly -2..+2.5 s).
FT8_SLOT_S = 15.0
FT8_START_IN_SLOT_S = 0.5
# A PTT press this late into a matching slot still keys immediately (the receiver sees DT up to ~+1.5 s,
# well inside the decoders' window); later presses wait for the next matching slot.
FT8_LATE_START_MAX_S = 1.0
# key_ptt() is called this long before the signal is due: covers the source swap (the graph's
# unlock() alone takes 0.5-2 s on a Pluto+); Ft8TimedSource (ft8_source.py) sends silence until then.
FT8_KEY_EARLY_S = 3.0
# Buffering between Ft8TimedSource and the antenna: the source switches to the signal this much early.
# Measured 0.11 s on a Pluto+ (signal onset vs. slot start in time-stamped RTL-SDR captures).
FT8_TX_LATENCY_S = 0.11
# If the signal can only start later than this into its slot (DT +2 s; decoders accept about +2.5 s), it is not sent.
FT8_TX_MAX_LATE_S = 2.5
# Reference-oscillator drift of the device while it transmits FT8, pre-compensated with an opposite
# chirp (PlutoTxFlowgraph.ft8_drift_hz_per_s()), in ppb/s of the carrier frequency:
#   tx + warmup * exp(-t_since_flowgraph_start / warmup_tau) + cooldown * (1 - exp(-pause / cooldown_tau))
# Fitted to a Pluto+ (Tezuka) on 2026-09-27 over the air at 432.15 and 1296.15 MHz, 22 frames measured
# against their known tones: -2.8..-3.0 ppb/s in the first frame after start, ~-0.95 ppb/s once warm at
# a 30 s cadence, ~-1.2 ppb/s after 2-5 min pauses. Residual error ~+-0.3 ppb/s (+-0.4 Hz/s at
# 1296 MHz instead of -1.2..-1.4 Hz/s uncompensated; FT8's tone spacing is 6.25 Hz per 12.6 s frame).
FT8_DRIFT_MODEL = {
    "pluto": dict(tx_ppb_s=-0.95, warmup_ppb_s=-1.9, warmup_tau_s=45.0, cooldown_ppb_s=-0.3, cooldown_tau_s=60.0),
}


# --- JS8 (pluto_tx/js8*.py, docs/js8/SPEC.md; RX: pluto_advanced_rx/js8_*.py) -------------------------
# Audio frequency of tone 0 (the signal occupies tone_hz .. tone_hz + 8 tone spacings, 25-160 Hz).
# --- JTTY (pluto_tx/jtty_codec.py, docs/jtty/SPEC.md): whole messages through WSJT-X's own wsjt-codec.
FREEDV_SOUNDCARD_LEVEL = 1.0              # FreeDV modem audio as it comes from freedv_tx(), set after measuring its peak
SSB_SOUNDCARD_LEVEL = 0.5                 # SSB voice as audio, into a transceiver's data input
JTTY_DEFAULT_TONE_HZ = 1500.0             # the lowest tone; the signal is 127 Hz wide above it
JTTY_TONE_RANGE_HZ = (200.0, 2800.0)      # the codec renders higher, but no receiver decodes above about 2950 Hz
JTTY_MAX_TEXT_LEN = 80                    # a receiver keeps no more of a message
JTTY_AUDIO_LEVEL = 0.7                    # constant-envelope signal, same headroom as FT8 and JS8
JTTY_SOUNDCARD_LEVEL = 0.5                # into a radio's mic input, as FT8 and JS8
JTTY_TX_TAIL_S = 0.4                      # hold after the audio ends (resampler/sink latency), then unkey
# Pause after which a device counts as cold again for the drift model (measured on the air, docs/jtty/TESTS.md):
# after 25 min the first frame on 1296 MHz drifted -4.4 Hz/s, like a freshly started device.
JTTY_DRIFT_COLD_PAUSE_S = 300.0
# WSJT-X's own list (models/FrequencyList.cpp, v3.3.0-beta5): provisional meeting places, USB dial, change with activity.
JTTY_DIAL_FREQS_HZ = (1_839_000, 3_572_000, 7_078_000, 10_140_000, 14_090_000, 18_104_000, 21_090_000, 24_920_000,
                      28_090_000, 50_160_000, 144_160_000)

JS8_DEFAULT_TONE_HZ = 1500.0
JS8_TONE_RANGE_HZ = (200.0, 3000.0)       # the whole signal stays inside this audio range
JS8_IQ_LEVEL = FT8_IQ_LEVEL
JS8_SOUNDCARD_LEVEL = FT8_SOUNDCARD_LEVEL
JS8_TAIL_S = FT8_TAIL_S
JS8_AUTO_UNKEY_WATCHDOG_S = FT8_AUTO_UNKEY_WATCHDOG_S
# The first frame is keyed this long ahead (covers the one source swap, like FT8_KEY_EARLY_S); every
# later frame only needs the RF path keyed again (no graph lock), JS8_REKEY_EARLY_S ahead.
JS8_KEY_EARLY_S = FT8_KEY_EARLY_S
JS8_REKEY_EARLY_S = 0.5
# No late start into a running period (unlike FT8): None = the first period that starts at least
# JS8_KEY_EARLY_S from now (js8.plan_frames(); J7 on the air: a late first frame plus the source swap gave
# DT +2.6 s for the whole message).
JS8_LATE_START_MAX_S = None
JS8_TX_LATENCY_S = FT8_TX_LATENCY_S
# An unkey this long (or more) before a frame's scheduled end counts as an abort of the whole message.
JS8_ABORT_MARGIN_S = 0.05
