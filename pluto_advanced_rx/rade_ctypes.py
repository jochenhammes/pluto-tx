"""ctypes wrapper around librade.so's rade_api.h (RADE V2 modem: features <->
IQ). Built from source by ./install.sh rade (freedv/rade_c) -- no upstream
Python bindings exist. Mirrors freedv_ctypes.py's overall shape (lazy
dlopen, an *_AVAILABLE flag, a Session class wrapping one native handle).

RADE_COMP (rade_api.h: struct { float real; float imag; }) is binary-
identical to numpy's complex64 (two contiguous float32, no padding -- both
fields are 4-byte and the struct is naturally 8-byte aligned), so IQ
buffers are passed as plain numpy complex64 arrays reinterpreted through a
ctypes.Structure pointer, no manual (re,im) unpacking needed anywhere.

V2 only (RADE_MODE_V2). The library has to be rade_c 2.0 (API 2.5) or newer: an older build also accepts
RADE_MODE_V2 but then speaks a pre-release waveform with other model weights, which must never go on the air, so
it counts as not available (run ./install.sh rade). model_file is ignored (built-in weights). V2 has no data
bits in its End-of-Over frame.
"""
import ctypes

import numpy as np

from pluto_tx import paths

# Sample rates used by the RADE modem (rade_api.h) -- fixed, not queried at
# runtime (rade_api.h itself defines them as compile-time constants).
RADE_MODEM_SAMPLE_RATE = 8000    # IQ waveform sample rate
RADE_SPEECH_SAMPLE_RATE = 16000  # speech (lpcnet_demo) sample rate

RADE_AVAILABLE = False
_lib = None

RADE_MODE_V2 = 0x10
RADE_VERBOSE_0 = 0x8
MIN_API = (2, 5)  # rade_c 2.0.0


class RadeComp(ctypes.Structure):
    _fields_ = [("real", ctypes.c_float), ("imag", ctypes.c_float)]


def _load():
    global _lib, RADE_AVAILABLE

    # Both artifacts are required -- librade.so alone can't synthesize
    # speech (the FARGAN/LPCNet speech<->feature conversion is NOT exported
    # by librade.so, confirmed via nm -D during this integration's
    # feasibility spike; lpcnet_demo, a separate CLI tool built alongside
    # it, is the only way to reach it -- see lpcnet_subprocess.py).
    if paths.program("lpcnet_demo") is None:
        return

    lib = None
    for name in paths.library_candidates("librade.so"):
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        return

    try:
        lib.rade_version.restype = ctypes.c_int
        lib.rade_version.argtypes = []
        lib.rade_version_minor.restype = ctypes.c_int
        lib.rade_version_minor.argtypes = []
        if (lib.rade_version(), lib.rade_version_minor()) < MIN_API:
            return
        lib.rade_initialize.restype = None
        lib.rade_initialize.argtypes = []
        lib.rade_open.restype = ctypes.c_void_p
        lib.rade_open.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.rade_close.restype = None
        lib.rade_close.argtypes = [ctypes.c_void_p]
        lib.rade_n_tx_out.restype = ctypes.c_int
        lib.rade_n_tx_out.argtypes = [ctypes.c_void_p]
        lib.rade_n_tx_eoo_out.restype = ctypes.c_int
        lib.rade_n_tx_eoo_out.argtypes = [ctypes.c_void_p]
        lib.rade_nin_max.restype = ctypes.c_int
        lib.rade_nin_max.argtypes = [ctypes.c_void_p]
        lib.rade_n_features_in_out.restype = ctypes.c_int
        lib.rade_n_features_in_out.argtypes = [ctypes.c_void_p]
        lib.rade_tx.restype = ctypes.c_int
        lib.rade_tx.argtypes = [ctypes.c_void_p, ctypes.POINTER(RadeComp), ctypes.POINTER(ctypes.c_float)]
        lib.rade_tx_eoo.restype = ctypes.c_int
        lib.rade_tx_eoo.argtypes = [ctypes.c_void_p, ctypes.POINTER(RadeComp)]
        lib.rade_nin.restype = ctypes.c_int
        lib.rade_nin.argtypes = [ctypes.c_void_p]
        lib.rade_rx.restype = ctypes.c_int
        lib.rade_rx.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_float), ctypes.POINTER(RadeComp),
        ]
        lib.rade_sync.restype = ctypes.c_int
        lib.rade_sync.argtypes = [ctypes.c_void_p]
        lib.rade_freq_offset.restype = ctypes.c_float
        lib.rade_freq_offset.argtypes = [ctypes.c_void_p]
        lib.rade_snrdB_3k_est.restype = ctypes.c_float
        lib.rade_snrdB_3k_est.argtypes = [ctypes.c_void_p]
        lib.rade_mistune.restype = ctypes.c_int
        lib.rade_mistune.argtypes = [ctypes.c_void_p]
    except AttributeError:
        return  # symbol missing -- unexpected build of librade.so

    lib.rade_initialize()  # must run before any other RADE function (rade_api.h)

    # Runtime sanity check, not just symbol presence -- open+close a real
    # V2 session once at import time, mirroring freedv_ctypes.py.
    handle = lib.rade_open(b"", RADE_MODE_V2 | RADE_VERBOSE_0)
    if not handle:
        return
    lib.rade_close(handle)

    _lib = lib
    RADE_AVAILABLE = True


_load()


class RadeSession:
    """One rade_open() handle (V2). Not thread-safe -- use from a single
    thread (satisfied naturally when driven from one GNU Radio block's work
    thread, same assumption gr-m17's blocks and FreeDVSession make)."""

    def __init__(self):
        if not RADE_AVAILABLE:
            raise RuntimeError("RADE V2 support not available (see ./install.sh rade)")
        self._r = _lib.rade_open(b"", RADE_MODE_V2 | RADE_VERBOSE_0)
        if not self._r:
            raise RuntimeError("rade_open() failed")

        self.n_features_in_out = _lib.rade_n_features_in_out(self._r)
        self.n_tx_out = _lib.rade_n_tx_out(self._r)
        self.n_tx_eoo_out = _lib.rade_n_tx_eoo_out(self._r)
        self.nin_max = _lib.rade_nin_max(self._r)

    def nin(self) -> int:
        """RX input frame size is NOT fixed -- must be queried before EVERY
        rx() call (rade_api.h's own comment on rade_nin())."""
        return _lib.rade_nin(self._r)

    def tx(self, features_in: np.ndarray) -> np.ndarray:
        """features_in: float32 array of exactly n_features_in_out. Returns
        a complex64 array of exactly n_tx_out IQ samples @ 8kHz."""
        features_in = np.ascontiguousarray(features_in, dtype=np.float32)
        if features_in.size != self.n_features_in_out:
            raise ValueError(f"expected {self.n_features_in_out} features, got {features_in.size}")
        tx_out = np.empty(self.n_tx_out, dtype=np.complex64)
        n = _lib.rade_tx(
            self._r, tx_out.ctypes.data_as(ctypes.POINTER(RadeComp)),
            features_in.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        )
        return tx_out[:n]

    def tx_eoo(self) -> np.ndarray:
        """One-shot End-of-Over IQ tail. Returns a complex64 array of
        exactly n_tx_eoo_out samples."""
        eoo_out = np.empty(self.n_tx_eoo_out, dtype=np.complex64)
        n = _lib.rade_tx_eoo(self._r, eoo_out.ctypes.data_as(ctypes.POINTER(RadeComp)))
        return eoo_out[:n]

    def rx(self, rx_in: np.ndarray):
        """rx_in: complex64 array of exactly nin() samples (call nin()
        first -- the required size changes call to call). Returns
        (features_out_or_None, has_eoo: bool)."""
        rx_in = np.ascontiguousarray(rx_in, dtype=np.complex64)
        features_out = np.empty(self.n_features_in_out, dtype=np.float32)
        has_eoo = ctypes.c_int(0)
        n = _lib.rade_rx(
            self._r,
            features_out.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            ctypes.byref(has_eoo),
            None,  # V2 carries no End-of-Over bits
            rx_in.ctypes.data_as(ctypes.POINTER(RadeComp)),
        )
        if n <= 0:
            return None, bool(has_eoo.value)
        return features_out[:n].copy(), bool(has_eoo.value)

    def sync(self) -> bool:
        return bool(_lib.rade_sync(self._r))

    def freq_offset(self) -> float:
        return float(_lib.rade_freq_offset(self._r))

    def mistune(self) -> int:
        """Without sync only: +1 if the signal sits 31..94Hz above the modem's range, -1 below it, else 0."""
        return int(_lib.rade_mistune(self._r))

    def snr_db(self) -> float:
        return float(_lib.rade_snrdB_3k_est(self._r))

    def close(self):
        if self._r is not None:
            _lib.rade_close(self._r)
            self._r = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
