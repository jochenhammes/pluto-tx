"""ctypes wrapper around libplutodmr.so: the DMR decoder of kbeckmann/esp32-multiband-sdr (GPL-3.0-only) with
mbelib-neo for the AMBE+2 speech, built by ./install.sh dmr (see scripts/install/dmr_wrap.c). Receive only:
direct mode and repeaters, both timeslots, voice of one call at a time, call IDs, talker alias, text messages and
positions. Encrypted calls are reported, not decoded.

The library has global state, so there is one decoder per process, and it is fed from one thread.
"""
import ctypes
import json

import numpy as np

from pluto_tx import paths

SAMPLE_RATE = 100_000  # I/Q in, the channel at 0 Hz
AUDIO_RATE = 48_000    # speech out

DMR_AVAILABLE = False
_lib = None

_FLOATS = np.ctypeslib.ndpointer(np.float32, flags="C_CONTIGUOUS")
_COMPLEX = np.ctypeslib.ndpointer(np.complex64, flags="C_CONTIGUOUS")
_INT16 = np.ctypeslib.ndpointer(np.int16, flags="C_CONTIGUOUS")


def _bind(lib):
    lib.pluto_dmr_reset.argtypes = []
    lib.pluto_dmr_reset.restype = None
    lib.pluto_dmr_feed.argtypes = [_COMPLEX, ctypes.c_int, ctypes.c_double]
    lib.pluto_dmr_feed.restype = None
    lib.pluto_dmr_audio.argtypes = [_FLOATS, ctypes.c_int]
    lib.pluto_dmr_audio.restype = ctypes.c_int
    lib.pluto_dmr_next.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.pluto_dmr_next.restype = ctypes.c_int
    lib.pluto_dmr_status.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.pluto_dmr_status.restype = None
    lib.pluto_dmr_has_voice.argtypes = []
    lib.pluto_dmr_has_voice.restype = ctypes.c_int
    lib.pluto_dmr_selftest.argtypes = []
    lib.pluto_dmr_selftest.restype = ctypes.c_int
    lib.pluto_dmr_testsignal.argtypes = [ctypes.c_int, _INT16, ctypes.c_int]
    lib.pluto_dmr_testsignal.restype = ctypes.c_int


def _load():
    global _lib, DMR_AVAILABLE
    for name in paths.library_candidates("libplutodmr.so"):
        try:
            lib = ctypes.CDLL(name)
            _bind(lib)
        except (OSError, AttributeError):  # missing, or built from another version of dmr_wrap.c
            continue
        _lib, DMR_AVAILABLE = lib, True
        return


_load()


def reset():
    """Forget the calls in progress and the log entries not yet read, e.g. after retuning."""
    _lib.pluto_dmr_reset()


def feed(iq: np.ndarray, khz: float):
    """iq: contiguous complex64 at SAMPLE_RATE, any scale; khz: the tuned frequency, for the log entries."""
    _lib.pluto_dmr_feed(iq, len(iq), khz)


def read_audio(out: np.ndarray) -> int:
    """Fills all of `out` (float32 at AUDIO_RATE), silence where there is no speech -> number of speech samples."""
    return _lib.pluto_dmr_audio(out, len(out))


def _json(buf):
    # Texts come off the air: never let one of them end the receiver.
    try:
        return json.loads(buf.value.decode("utf-8", errors="replace"), strict=False)
    except ValueError:
        return None


def read_events() -> list:
    """New log entries: {"at", "khz", "info", "text", "crc_ok"[, "lat", "lon"]}."""
    events = []
    buf = ctypes.create_string_buffer(4096)
    while _lib.pluto_dmr_next(buf, len(buf)):
        event = _json(buf)
        if event is not None:
            events.append(event)
    return events


def read_status() -> list:
    """The active timeslots: {"slot" (0: unknown, direct mode), "color_code" (-1: unknown), "offset_hz", "repeater"}
    and during a voice call "from", "to", "group", "encrypted"."""
    buf = ctypes.create_string_buffer(1024)
    _lib.pluto_dmr_status(buf, len(buf))
    return _json(buf) or []


def has_voice() -> bool:
    return bool(_lib.pluto_dmr_has_voice())


def testsignal(repeater: bool) -> np.ndarray:
    """A synthetic group call as complex64 at SAMPLE_RATE, 300 Hz above the channel (for the tests; random voice
    bits, so no speech)."""
    raw = np.zeros(2 * 400_000, dtype=np.int16)
    n = _lib.pluto_dmr_testsignal(int(repeater), raw, len(raw) // 2)
    iq = raw[:2 * n].astype(np.float32) / 128.0
    return iq[0::2] + 1j * iq[1::2]
