"""Per-mode parameter schemas -- the web counterpart of pluto-cli's per-mode
flags (pluto_cli/README.md section 4). SessionManager runs
every select_mode request through normalize_params() once, at the protocol
boundary, so each SessionBackend receives the same checked dict with all
defaults filled in: SimBackend just stores it, GnuRadioBackend will map it
onto pluto-tx's live setters (set_fm_deviation(), set_fm_preemphasis(),
set_subtone("ctcss", ...), set_fm_deemphasis() -- none needs a rebuild).

The value tables mirror pluto-tx's pluto_tx/config.py;
tests/test_modes.py checks them against pluto-tx in this repository, so a
change there fails loudly instead of drifting silently. Raises
ValueError (SessionManager turns it into an 'error' event).
"""
from __future__ import annotations

from . import station

MESHCORE_PRESET_COUNT = 2  # pluto_tx.config.MESHCORE_PRESETS, checked by tests/test_modes.py
MESHCORE_KINDS = ("advert", "group", "direct")
MESHCORE_ROUTES = ("flood", "direct")
MESHCORE_ROLES = (1, 2, 3, 4)  # meshcore_codec.ROLE_NAMES without "unknown"
MESHCORE_MAX_NAME_LEN = 32
MESHCORE_MAX_TEXT_LEN = 180  # the codec's own limit in bytes is what finally counts, see prepare_meshcore_tx()

APRS_KINDS = ("beacon", "message")
APRS_PATHS = ("WIDE1-1,WIDE2-1", "WIDE2-1", "none")
APRS_PATH_DEFAULT = "WIDE1-1,WIDE2-1"
APRS_SYMBOL_DEFAULT = "/-"
APRS_MAX_COMMENT_LEN = 43
APRS_MAX_TEXT_LEN = 67

FM_DEVIATION_CHOICES_HZ = (2500.0, 5000.0)
FM_DEVIATION_DEFAULT_HZ = 2500.0
FM_PREEMPHASIS_DEFAULT = True
FM_DEEMPHASIS_DEFAULT = True
CTCSS_TONES_HZ = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2,
    110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2,
    165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5,
    206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
)

# DCS, the digital alternative to CTCSS: code (octal, as written on a radio) plus polarity, e.g. "023N".
# pluto_tx.dcs.STANDARD_CODES and POLARITIES, checked by tests/test_modes.py.
_DCS_CODE_LIST = (
    "023 025 026 031 032 043 047 051 054 065 071 072 073 074 114 115 116 125 131 132 134 143 152 "
    "155 156 162 165 172 174 205 223 226 243 244 245 251 261 263 265 271 306 311 315 331 343 346 "
    "351 364 365 371 411 412 413 423 431 432 445 464 465 466 503 506 516 532 546 565 606 612 624 "
    "627 631 632 654 662 664 703 712 723 731 732 734 743 754")
DCS_CODES = tuple(_DCS_CODE_LIST.split())
DCS_POLARITIES = ("N", "I")

# PSK31 (pluto_tx/psk31.py): BPSK31 at an audio tone above the dial, same tone for both directions.
PSK31_TONE_DEFAULT_HZ = 2500.0
PSK31_TONE_RANGE_HZ = (300.0, 2700.0)
PSK31_MAX_TEXT_LEN = 120

RTTY_MARK_HZ_DEFAULT = 2125.0
RTTY_MARK_HZ_RANGE = (300.0, 2700.0)
RTTY_SHIFT_HZ_DEFAULT = 170.0
RTTY_SHIFT_HZ_PRESETS = (170.0, 425.0, 850.0)
RTTY_BAUD_RATE_DEFAULT = 45.45
RTTY_BAUD_RATE_PRESETS = (45.45, 50.0, 75.0, 100.0)
RTTY_MAX_TEXT_LEN = 120

# Waterfall Writer ("digitext" in pluto-tx): text drawn into the receiver's
# waterfall. zoom 1..8 mirrors pluto-tx's GUI; min_freq_hz is the audio
# offset of the lettering above the carrier (USB).
DIGITEXT_MAX_TEXT_LEN = 40
DIGITEXT_LAYOUTS = ("horizontal", "vertical")
DIGITEXT_ZOOM_RANGE = (1, 8)
DIGITEXT_MIN_FREQ_HZ = 4000.0
DIGITEXT_MIN_FREQ_HZ_FLOOR = 300.0

# FT8 receive (pluto_advanced_rx: decoder next to USB). "auto" = jt9 (WSJT-X's
# decoder, finds the most) if installed, else ft8_lib.
FT8_DECODERS = ("auto", "jt9", "ft8lib")
FT8_DECODER_DEFAULT = "auto"
FT8_BAND_HZ = (100.0, 3100.0)  # audio band the RX decoder looks at, above the USB dial frequency

# FT8 transmit (pluto_tx/ft8.py, pluto_tx/config.py). The message text itself is
# built by pluto-tx' compose() from the station data and these parameters; only
# ft8_lib knows whether it packs (GnuRadioBackend checks with ft8_problem()).
FT8_MESSAGE_KINDS = ("cq", "reply", "report", "r_report", "rrr", "rr73", "73", "free")
FT8_FREE_TEXT_MAX = 13
FT8_REPORT_RANGE_DB = (-30, 30)
FT8_TONE_RANGE_HZ = (200.0, 2900.0)
FT8_TONE_DEFAULT_HZ = 1500.0
FT8_SLOTS = ("any", "even", "odd")  # next slot / 1st :00 :30 / 2nd :15 :45
FT8_MAX_REPEATS = 20  # same as ft8_series.FT8_MAX_REPEATS

# JS8 (pluto_tx/js8*.py, pluto-tx docs/js8/SPEC.md). A message is built by
# pluto-tx' js8_message (exactly as JS8Call builds it) from the station data
# and these parameters; its frames go out in consecutive periods of the speed.
JS8_SUBMODES = ("normal", "fast", "turbo", "slow")
JS8_RX_SUBMODES = (*JS8_SUBMODES, "all")
JS8_SUBMODE_DEFAULT = "normal"
JS8_PERIOD_S = {"normal": 15.0, "fast": 10.0, "turbo": 6.0, "slow": 30.0}
JS8_BANDWIDTH_HZ = {"normal": 50.0, "fast": 80.0, "turbo": 160.0, "slow": 25.0}
JS8_DECODERS = ("auto", "js8", "own")  # js8 = JS8Call's own decoder (tools/js8ref), own = numpy
JS8_DECODER_DEFAULT = "auto"
JS8_BAND_HZ = (100.0, 3100.0)
JS8_MESSAGE_KINDS = ("cq", "hb", "allcall", "directed", "snr_query", "snr_reply", "ack", "free")
JS8_TEXT_MAX = 400          # the frame limit below is the real bound
JS8_REPORT_RANGE_DB = (-30, 30)
JS8_TONE_RANGE_HZ = (200.0, 3000.0)  # the whole signal (offset .. offset + bandwidth) stays inside
JS8_TONE_DEFAULT_HZ = 1500.0
JS8_MAX_FRAMES = 20

# JTTY (pluto_tx/jtty_codec.py, docs/jtty/SPEC.md), checked against pluto_tx/config.py by test_modes.py.
JTTY_MAX_TEXT_LEN = 80
JTTY_TONE_RANGE_HZ = (200.0, 2800.0)
JTTY_TONE_DEFAULT_HZ = 1500.0
JTTY_RX_FREQ_DEFAULT_HZ = 1500
JTTY_RX_TOLERANCE_DEFAULT_HZ = 50
JTTY_RX_TOLERANCE_RANGE_HZ = (10, 500)
WFM_DEEMPHASIS_CHOICES_US = (50, 75, 0)  # pluto_advanced_rx.wfm.DEEMPHASIS_CHOICES_US, checked by tests/test_modes.py
WFM_DEEMPHASIS_DEFAULT_US = 50
JTTY_DIAL_FREQS_HZ = (1_839_000, 3_572_000, 7_078_000, 10_140_000, 14_090_000, 18_104_000, 21_090_000, 24_920_000,
                      28_090_000, 50_160_000, 144_160_000)


def client_options() -> dict:
    """Choice lists the frontend builds its dropdowns from (sent in the
    'hello' event) -- keeps these tables in exactly one place."""
    return {
        "fm": {
            "deviation_choices_hz": list(FM_DEVIATION_CHOICES_HZ),
            "deviation_default_hz": FM_DEVIATION_DEFAULT_HZ,
            "preemphasis_default": FM_PREEMPHASIS_DEFAULT,
            "deemphasis_default": FM_DEEMPHASIS_DEFAULT,
            "ctcss_tones_hz": list(CTCSS_TONES_HZ),
            "dcs_codes": list(DCS_CODES),
        },
        "psk31": {
            "tone_default_hz": PSK31_TONE_DEFAULT_HZ, "tone_range_hz": list(PSK31_TONE_RANGE_HZ),
            "max_text_len": PSK31_MAX_TEXT_LEN,
        },
        "wfm": {"deemphasis_choices_us": list(WFM_DEEMPHASIS_CHOICES_US), "deemphasis_default_us": WFM_DEEMPHASIS_DEFAULT_US},
        "rtty": {
            "mark_hz_default": RTTY_MARK_HZ_DEFAULT, "mark_hz_range": list(RTTY_MARK_HZ_RANGE),
            "shift_hz_default": RTTY_SHIFT_HZ_DEFAULT, "shift_hz_choices": list(RTTY_SHIFT_HZ_PRESETS),
            "baud_default": RTTY_BAUD_RATE_DEFAULT, "baud_choices": list(RTTY_BAUD_RATE_PRESETS),
            "max_text_len": RTTY_MAX_TEXT_LEN,
        },
        "ft8": {
            "decoders": list(FT8_DECODERS), "band_hz": list(FT8_BAND_HZ),
            "message_kinds": list(FT8_MESSAGE_KINDS), "free_text_max": FT8_FREE_TEXT_MAX,
            "report_range_db": list(FT8_REPORT_RANGE_DB), "tone_range_hz": list(FT8_TONE_RANGE_HZ),
            "tone_default_hz": FT8_TONE_DEFAULT_HZ, "slots": list(FT8_SLOTS), "max_repeats": FT8_MAX_REPEATS,
        },
        "jtty": {
            "max_text_len": JTTY_MAX_TEXT_LEN, "tone_range_hz": list(JTTY_TONE_RANGE_HZ), "tone_default_hz": JTTY_TONE_DEFAULT_HZ,
            "rx_freq_default_hz": JTTY_RX_FREQ_DEFAULT_HZ, "tolerance_default_hz": JTTY_RX_TOLERANCE_DEFAULT_HZ,
            "tolerance_range_hz": list(JTTY_RX_TOLERANCE_RANGE_HZ), "dial_freqs_hz": list(JTTY_DIAL_FREQS_HZ),
        },
        "js8": {
            "submodes": list(JS8_SUBMODES), "rx_submodes": list(JS8_RX_SUBMODES),
            "submode_default": JS8_SUBMODE_DEFAULT, "period_s": dict(JS8_PERIOD_S),
            "bandwidth_hz": dict(JS8_BANDWIDTH_HZ), "decoders": list(JS8_DECODERS),
            "band_hz": list(JS8_BAND_HZ), "message_kinds": list(JS8_MESSAGE_KINDS), "text_max": JS8_TEXT_MAX,
            "report_range_db": list(JS8_REPORT_RANGE_DB), "tone_range_hz": list(JS8_TONE_RANGE_HZ),
            "tone_default_hz": JS8_TONE_DEFAULT_HZ, "max_frames": JS8_MAX_FRAMES,
        },
        "digitext": {
            "layouts": list(DIGITEXT_LAYOUTS), "zoom_range": list(DIGITEXT_ZOOM_RANGE),
            "min_freq_hz_range": [DIGITEXT_MIN_FREQ_HZ_FLOOR, DIGITEXT_MIN_FREQ_HZ],
            "min_freq_hz_default": DIGITEXT_MIN_FREQ_HZ, "max_text_len": DIGITEXT_MAX_TEXT_LEN,
        },
    }


def normalize_params(direction: str, mode: str, params: dict) -> dict:
    if mode == "fm":
        return _fm_tx(params) if direction == "tx" else _fm_rx(params)
    if mode == "wfm" and direction == "rx":
        _reject_unknown(params, {"stereo", "deemphasis_us"}, "wfm")
        deemphasis = _number(params, "deemphasis_us", WFM_DEEMPHASIS_DEFAULT_US, "wfm")
        if deemphasis not in WFM_DEEMPHASIS_CHOICES_US:
            raise ValueError(f"wfm: deemphasis_us must be one of {WFM_DEEMPHASIS_CHOICES_US}")
        return {"stereo": _bool(params, "stereo", True), "deemphasis_us": int(deemphasis)}
    if mode == "rtty":
        return _rtty(params, with_text=direction == "tx")
    if mode == "psk31":
        return _psk31(params, with_text=direction == "tx")
    if mode == "digitext" and direction == "tx":
        return _digitext(params)
    if mode == "ft8" and direction == "rx":
        _reject_unknown(params, {"decoder"}, "ft8")
        decoder = params.get("decoder", FT8_DECODER_DEFAULT)
        if decoder not in FT8_DECODERS:
            raise ValueError(f"ft8: decoder must be one of {FT8_DECODERS}")
        return {"decoder": decoder}
    if mode == "ft8" and direction == "tx":
        return _ft8_tx(params)
    if mode == "jtty" and direction == "rx":
        return _jtty_rx(params)
    if mode == "jtty" and direction == "tx":
        _reject_unknown(params, {"text", "tone_hz", "drift_comp"}, "jtty")
        lo, hi = JTTY_TONE_RANGE_HZ
        tone = _number(params, "tone_hz", JTTY_TONE_DEFAULT_HZ, "jtty")
        if not lo <= tone <= hi:
            raise ValueError(f"jtty: tone_hz must be {lo:.0f}..{hi:.0f}")
        return {"text": _text(params, JTTY_MAX_TEXT_LEN, "jtty"), "tone_hz": tone, "drift_comp": _bool(params, "drift_comp", True)}
    if mode == "js8" and direction == "rx":
        _reject_unknown(params, {"submode", "decoder"}, "js8")
        submode = params.get("submode", JS8_SUBMODE_DEFAULT)
        if submode not in JS8_RX_SUBMODES:
            raise ValueError(f"js8: submode must be one of {JS8_RX_SUBMODES}")
        decoder = params.get("decoder", JS8_DECODER_DEFAULT)
        if decoder not in JS8_DECODERS:
            raise ValueError(f"js8: decoder must be one of {JS8_DECODERS}")
        return {"submode": submode, "decoder": decoder}
    if mode == "js8" and direction == "tx":
        return _js8_tx(params)
    if mode in ("adsl", "adsb", "aprs") and direction == "rx":
        _reject_unknown(params, set(), mode)
        return {}
    if mode == "meshcore" and direction == "rx":
        _reject_unknown(params, {"preset"}, "meshcore")
        return {"preset": _meshcore_preset(params)}
    if mode == "meshcore" and direction == "tx":
        return _meshcore_tx(params)
    if mode == "aprs" and direction == "tx":
        return _aprs_tx(params)
    if mode == "dmr":
        return _dmr_tx(params) if direction == "tx" else {}
    if mode == "dstar":
        return _dstar_tx(params) if direction == "tx" else {}
    if mode == "c4fm":
        return _c4fm_tx(params) if direction == "tx" else {}
    if mode == "rade" and direction == "tx":
        _reject_unknown(params, {"eoo"}, "rade")
        return {"eoo": _bool(params, "eoo", False)}
    return dict(params)


DMR_ID_MAX = 0xFFFFFF
DMR_ALIAS_MAX = 27  # pluto_tx.dmr_codec.ALIAS_MAX, checked by tests/test_modes.py


def _dmr_tx(params: dict) -> dict:
    """Direct mode only. src_id 0: not entered yet, keying is refused (the ID identifies the operator)."""
    _reject_unknown(params, {"src_id", "dst_id", "private", "color_code", "alias"}, "dmr")
    out = {}
    for key, default, low, high in (("src_id", 0, 0, DMR_ID_MAX), ("dst_id", 9, 1, DMR_ID_MAX),
                                    ("color_code", 1, 0, 15)):
        value = params.get(key, default)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"dmr: {key} must be an integer {low}..{high}")
        out[key] = value
    alias = _text(params, DMR_ALIAS_MAX, "dmr", "alias").strip()
    if not (alias.isascii() and alias.isprintable()):
        raise ValueError("dmr: alias must be printable ASCII")
    return {**out, "private": _bool(params, "private", False), "alias": alias}


# pluto_tx.dstar_codec and ysf_codec, checked by tests/test_modes.py
DSTAR_CALL_LENGTH = 8
DSTAR_SUFFIX_LENGTH = 4
DSTAR_TEXT_LENGTH = 20
C4FM_CALL_LENGTH = 10


def _field(params: dict, key: str, length: int, mode: str, default: str = "") -> str:
    value = params.get(key, default)
    if not (isinstance(value, str) and value.isascii() and value.isprintable() and len(value.strip()) <= length):
        raise ValueError(f"{mode}: {key} must be at most {length} printable ASCII characters")
    return value.strip()


def _dstar_tx(params: dict) -> dict:
    """The own callsign comes from the station data, not from here."""
    _reject_unknown(params, {"ur", "rpt1", "rpt2", "suffix", "text"}, "dstar")
    out = {key: _field(params, key, DSTAR_CALL_LENGTH, "dstar").upper() for key in ("ur", "rpt1", "rpt2")}
    out["ur"] = out["ur"] or "CQCQCQ"
    out["suffix"] = _field(params, "suffix", DSTAR_SUFFIX_LENGTH, "dstar").upper()
    return {**out, "text": _field(params, "text", DSTAR_TEXT_LENGTH, "dstar")}


def _c4fm_tx(params: dict) -> dict:
    _reject_unknown(params, {"destination", "downlink", "uplink", "dgid", "narrow"}, "c4fm")
    out = {key: _field(params, key, C4FM_CALL_LENGTH, "c4fm").upper() for key in ("destination", "downlink", "uplink")}
    out["destination"] = out["destination"] or "ALL"
    dgid = params.get("dgid", 0)
    if not isinstance(dgid, int) or isinstance(dgid, bool) or not 0 <= dgid <= 99:
        raise ValueError("c4fm: dgid must be an integer 0..99")
    return {**out, "dgid": dgid, "narrow": _bool(params, "narrow", False)}


def _jtty_rx(params: dict) -> dict:
    _reject_unknown(params, {"freq_hz", "tolerance_hz"}, "jtty")
    lo, hi = JTTY_TONE_RANGE_HZ
    freq = _number(params, "freq_hz", JTTY_RX_FREQ_DEFAULT_HZ, "jtty")
    if not lo <= freq <= hi:
        raise ValueError(f"jtty: freq_hz must be {lo:.0f}..{hi:.0f}")
    tolerance = _number(params, "tolerance_hz", JTTY_RX_TOLERANCE_DEFAULT_HZ, "jtty")
    if not JTTY_RX_TOLERANCE_RANGE_HZ[0] <= tolerance <= JTTY_RX_TOLERANCE_RANGE_HZ[1]:
        raise ValueError(f"jtty: tolerance_hz must be {JTTY_RX_TOLERANCE_RANGE_HZ[0]}..{JTTY_RX_TOLERANCE_RANGE_HZ[1]}")
    return {"freq_hz": int(freq), "tolerance_hz": int(tolerance)}


def _meshcore_preset(params: dict) -> int:
    preset = params.get("preset", 0)
    if type(preset) is not int or not 0 <= preset < MESHCORE_PRESET_COUNT:
        raise ValueError(f"meshcore: preset must be 0..{MESHCORE_PRESET_COUNT - 1}")
    return preset


def _meshcore_tx(params: dict) -> dict:
    # A channel goes by name: parameters reach every browser and the TX log, its key must not (radio_backend).
    _reject_unknown(params, {"preset", "kind", "name", "text", "route", "role", "channel", "recipient", "with_position"}, "meshcore")
    kind = params.get("kind", "advert")
    if kind not in MESHCORE_KINDS:
        raise ValueError(f"meshcore: kind must be one of {MESHCORE_KINDS}")
    route = params.get("route", "flood")
    if route not in MESHCORE_ROUTES:
        raise ValueError(f"meshcore: route must be one of {MESHCORE_ROUTES}")
    role = params.get("role", 1)
    if type(role) is not int or role not in MESHCORE_ROLES:
        raise ValueError(f"meshcore: role must be one of {MESHCORE_ROLES}")
    recipient = _text(params, 64, "meshcore", "recipient").strip().lower()
    if recipient and not (len(recipient) == 64 and all(c in "0123456789abcdef" for c in recipient)):
        raise ValueError("meshcore: recipient must be a public key of 64 hex digits")
    return {"preset": _meshcore_preset(params), "kind": kind, "route": route, "role": role, "recipient": recipient,
            "name": _text(params, MESHCORE_MAX_NAME_LEN, "meshcore", "name"), "text": _text(params, MESHCORE_MAX_TEXT_LEN, "meshcore"),
            "channel": _text(params, 32, "meshcore", "channel").strip() or "Public",
            "with_position": _bool(params, "with_position", False)}


def _aprs_tx(params: dict) -> dict:
    # Callsign and position come from the station data at key time, the message number from the backend.
    _reject_unknown(params, {"kind", "path", "symbol", "comment", "to", "text"}, "aprs")
    kind = params.get("kind", "beacon")
    if kind not in APRS_KINDS:
        raise ValueError(f"aprs: kind must be one of {APRS_KINDS}")
    path = params.get("path", APRS_PATH_DEFAULT)
    if path not in APRS_PATHS:
        raise ValueError(f"aprs: path must be one of {APRS_PATHS}")
    symbol = params.get("symbol", APRS_SYMBOL_DEFAULT)
    if not isinstance(symbol, str) or len(symbol) != 2:
        raise ValueError("aprs: symbol must be two characters, table and code")
    return {"kind": kind, "path": path, "symbol": symbol, "comment": _text(params, APRS_MAX_COMMENT_LEN, "aprs", "comment"),
            "to": _text(params, 9, "aprs", "to").strip().upper(), "text": _text(params, APRS_MAX_TEXT_LEN, "aprs")}


def _rtty(params: dict, with_text: bool) -> dict:
    allowed = {"mark_hz", "shift_hz", "baud", "reverse"} | ({"text"} if with_text else set())
    _reject_unknown(params, allowed, "rtty")
    mark = _number(params, "mark_hz", RTTY_MARK_HZ_DEFAULT, "rtty")
    lo, hi = RTTY_MARK_HZ_RANGE
    if not lo <= mark <= hi:
        raise ValueError(f"rtty: mark_hz must be within {lo:g}..{hi:g} Hz")
    shift = _choice(params, "shift_hz", RTTY_SHIFT_HZ_DEFAULT, RTTY_SHIFT_HZ_PRESETS, "rtty")
    baud = _choice(params, "baud", RTTY_BAUD_RATE_DEFAULT, RTTY_BAUD_RATE_PRESETS, "rtty")
    out = {"mark_hz": mark, "shift_hz": shift, "baud": baud, "reverse": _bool(params, "reverse", False)}
    if with_text:
        out["text"] = _text(params, RTTY_MAX_TEXT_LEN, "rtty")
    return out


def _psk31(params: dict, with_text: bool) -> dict:
    _reject_unknown(params, {"tone_hz"} | ({"text"} if with_text else set()), "psk31")
    tone = _number(params, "tone_hz", PSK31_TONE_DEFAULT_HZ, "psk31")
    lo, hi = PSK31_TONE_RANGE_HZ
    if not lo <= tone <= hi:
        raise ValueError(f"psk31: tone_hz must be within {lo:g}..{hi:g} Hz")
    out = {"tone_hz": tone}
    if with_text:
        out["text"] = _text(params, PSK31_MAX_TEXT_LEN, "psk31")
    return out


def _ft8_tx(params: dict) -> dict:
    _reject_unknown(params, {"kind", "dx_call", "report_db", "free_text", "offset_hz", "slot", "drift_comp",
                             "repeat_count"}, "ft8")
    kind = params.get("kind", "cq")
    if kind not in FT8_MESSAGE_KINDS:
        raise ValueError(f"ft8: kind must be one of {FT8_MESSAGE_KINDS}")
    dx_call = params.get("dx_call", "")
    if not isinstance(dx_call, str):
        raise ValueError("ft8: dx_call must be a string")  # noqa: TRY004 -- one error type for all bad client input
    dx_call = dx_call.strip().upper()
    if dx_call:
        station.normalize(dx_call, "")  # same callsign rule as the station's own
    report = params.get("report_db", -10)
    lo, hi = FT8_REPORT_RANGE_DB
    if not isinstance(report, int) or isinstance(report, bool) or not lo <= report <= hi:
        raise ValueError(f"ft8: report_db must be an integer {lo}..{hi}")
    offset = _number(params, "offset_hz", FT8_TONE_DEFAULT_HZ, "ft8")
    lo_hz, hi_hz = FT8_TONE_RANGE_HZ
    if not lo_hz <= offset <= hi_hz:
        raise ValueError(f"ft8: offset_hz must be within {lo_hz:g}..{hi_hz:g} Hz")
    slot = params.get("slot", "any")
    if slot not in FT8_SLOTS:
        raise ValueError(f"ft8: slot must be one of {FT8_SLOTS}")
    repeats = params.get("repeat_count", 1)
    if not isinstance(repeats, int) or isinstance(repeats, bool) or not 1 <= repeats <= FT8_MAX_REPEATS:
        raise ValueError(f"ft8: repeat_count must be an integer 1..{FT8_MAX_REPEATS}")
    return {
        "kind": kind, "dx_call": dx_call, "report_db": report,
        "free_text": _text(params, FT8_FREE_TEXT_MAX, "ft8", key="free_text").upper(),
        "offset_hz": offset, "slot": slot, "drift_comp": _bool(params, "drift_comp", True),
        "repeat_count": repeats,
    }


def _js8_tx(params: dict) -> dict:
    _reject_unknown(params, {"kind", "to", "text", "report_db", "submode", "offset_hz", "drift_comp"}, "js8")
    kind = params.get("kind", "cq")
    if kind not in JS8_MESSAGE_KINDS:
        raise ValueError(f"js8: kind must be one of {JS8_MESSAGE_KINDS}")
    to = params.get("to", "")
    if not isinstance(to, str):
        raise ValueError("js8: to must be a string")  # noqa: TRY004 -- one error type for all bad client input
    to = to.strip().upper()
    if to and not to.startswith("@"):
        station.normalize(to, "")  # same callsign rule as the station's own; groups (@...) pass
    report = params.get("report_db", -10)
    lo, hi = JS8_REPORT_RANGE_DB
    if not isinstance(report, int) or isinstance(report, bool) or not lo <= report <= hi:
        raise ValueError(f"js8: report_db must be an integer {lo}..{hi}")
    submode = params.get("submode", JS8_SUBMODE_DEFAULT)
    if submode not in JS8_SUBMODES:
        raise ValueError(f"js8: submode must be one of {JS8_SUBMODES}")
    offset = _number(params, "offset_hz", JS8_TONE_DEFAULT_HZ, "js8")
    lo_hz, hi_hz = JS8_TONE_RANGE_HZ
    if not (lo_hz <= offset and offset + JS8_BANDWIDTH_HZ[submode] <= hi_hz):
        raise ValueError(f"js8: offset_hz must keep the {JS8_BANDWIDTH_HZ[submode]:g} Hz wide signal inside "
                         f"{lo_hz:g}..{hi_hz:g} Hz")
    return {
        "kind": kind, "to": to, "text": _text(params, JS8_TEXT_MAX, "js8"), "report_db": report,
        "submode": submode, "offset_hz": offset, "drift_comp": _bool(params, "drift_comp", True),
    }


def _digitext(params: dict) -> dict:
    _reject_unknown(params, {"text", "layout", "zoom", "min_freq_hz"}, "digitext")
    layout = params.get("layout", "horizontal")
    if layout not in DIGITEXT_LAYOUTS:
        raise ValueError(f"digitext: layout must be one of {DIGITEXT_LAYOUTS}")
    zoom = params.get("zoom", 1)
    if not isinstance(zoom, int) or isinstance(zoom, bool) or not DIGITEXT_ZOOM_RANGE[0] <= zoom <= DIGITEXT_ZOOM_RANGE[1]:
        raise ValueError(f"digitext: zoom must be an integer {DIGITEXT_ZOOM_RANGE[0]}..{DIGITEXT_ZOOM_RANGE[1]}")
    min_freq = _number(params, "min_freq_hz", DIGITEXT_MIN_FREQ_HZ, "digitext")
    if not DIGITEXT_MIN_FREQ_HZ_FLOOR <= min_freq <= DIGITEXT_MIN_FREQ_HZ:
        raise ValueError(f"digitext: min_freq_hz must be within {DIGITEXT_MIN_FREQ_HZ_FLOOR:g}..{DIGITEXT_MIN_FREQ_HZ:g}")
    return {"text": _text(params, DIGITEXT_MAX_TEXT_LEN, "digitext"), "layout": layout, "zoom": zoom,
            "min_freq_hz": min_freq}


def _text(params: dict, max_len: int, mode: str, key: str = "text") -> str:
    text = params.get(key, "")
    if not isinstance(text, str):
        raise ValueError(f"{mode}: {key} must be a string")  # noqa: TRY004 -- one error type for all bad client input
    if len(text) > max_len:
        raise ValueError(f"{mode}: {key} is longer than {max_len} characters")
    return text


def _number(params: dict, key: str, default: float, mode: str) -> float:
    value = params.get(key, default)
    if not _is_number(value):
        raise ValueError(f"{mode}: {key} must be a number, got {value!r}")
    return float(value)


def _choice(params: dict, key: str, default: float, choices: tuple, mode: str) -> float:
    value = _number(params, key, default, mode)
    match = next((c for c in choices if abs(c - value) < 1e-6), None)
    if match is None:
        raise ValueError(f"{mode}: {key} must be one of {choices}, got {value:g}")
    return match


def _fm_tx(params: dict) -> dict:
    _reject_unknown(params, {"deviation_hz", "preemphasis", "ctcss_hz", "dcs"})
    deviation = params.get("deviation_hz", FM_DEVIATION_DEFAULT_HZ)
    if not _is_number(deviation) or float(deviation) not in FM_DEVIATION_CHOICES_HZ:
        raise ValueError(f"fm: deviation_hz must be one of {FM_DEVIATION_CHOICES_HZ}, got {deviation!r}")
    ctcss = params.get("ctcss_hz")
    if ctcss is not None:
        if not _is_number(ctcss):
            raise ValueError(f"fm: ctcss_hz must be a number or null, got {ctcss!r}")
        # Match within rounding so 88.5 / 88.50 / 88.4999 from a UI all land on the standard tone.
        match = next((t for t in CTCSS_TONES_HZ if abs(t - float(ctcss)) < 0.05), None)
        if match is None:
            raise ValueError(f"fm: {ctcss} Hz is not a standard CTCSS tone")
        ctcss = match
    dcs = params.get("dcs")
    if dcs is not None:
        if not (isinstance(dcs, str) and dcs[:-1] in DCS_CODES and dcs[-1:] in DCS_POLARITIES):
            raise ValueError(f"fm: dcs must be a standard code with polarity (like 023N) or null, got {dcs!r}")
        if ctcss is not None:
            raise ValueError("fm: choose either a CTCSS tone or a DCS code, not both")
    return {
        "deviation_hz": float(deviation),
        "preemphasis": _bool(params, "preemphasis", FM_PREEMPHASIS_DEFAULT),
        "ctcss_hz": ctcss,
        "dcs": dcs,
    }


def _fm_rx(params: dict) -> dict:
    _reject_unknown(params, {"deemphasis"})
    return {"deemphasis": _bool(params, "deemphasis", FM_DEEMPHASIS_DEFAULT)}


def _reject_unknown(params: dict, allowed: set[str], mode: str = "fm") -> None:
    unknown = set(params) - allowed
    if unknown:
        raise ValueError(f"{mode}: unknown parameter(s) {sorted(unknown)}")


def _bool(params: dict, key: str, default: bool) -> bool:
    value = params.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be true or false, got {value!r}")  # noqa: TRY004 -- one error type for all bad client input
    return value


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)
