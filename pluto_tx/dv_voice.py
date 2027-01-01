"""The vocoders of D-STAR and C4FM, from libplutodv.so (scripts/install/dv_voice.c, ./install.sh digital). Speech is
160 samples of 16 bit at 8 kHz (20 ms); a coded frame is one byte per bit, 72 for D-STAR (as on the air) and 49 for
C4FM's V/D mode 2.
"""
import ctypes

import numpy as np

from . import paths

AUDIO_RATE = 8_000
SAMPLES = 160
DSTAR, YSF = 0, 1
BITS = {DSTAR: 72, YSF: 49}

VOICE_AVAILABLE = False
_lib = None

_PCM = np.ctypeslib.ndpointer(np.int16, flags="C_CONTIGUOUS")
_BITS = np.ctypeslib.ndpointer(np.uint8, flags="C_CONTIGUOUS")


def _load():
    global _lib, VOICE_AVAILABLE
    for name in paths.library_candidates("libplutodv.so"):
        try:
            lib = ctypes.CDLL(name)
            for new in (lib.pluto_dv_encoder_new, lib.pluto_dv_decoder_new):
                new.argtypes, new.restype = [ctypes.c_int], ctypes.c_void_p
            lib.pluto_dv_free.argtypes, lib.pluto_dv_free.restype = [ctypes.c_void_p], None
            lib.pluto_dv_reset.argtypes, lib.pluto_dv_reset.restype = [ctypes.c_void_p], None
            lib.pluto_dv_encode.argtypes, lib.pluto_dv_encode.restype = [ctypes.c_void_p, _PCM, _BITS], ctypes.c_int
            lib.pluto_dv_decode.argtypes, lib.pluto_dv_decode.restype = [ctypes.c_void_p, _BITS, _PCM], ctypes.c_int
        except (OSError, AttributeError):  # missing, or built from another version
            continue
        _lib, VOICE_AVAILABLE = lib, True
        return


_load()

NOT_BUILT = "the digital voice library is not built -- see ./install.sh digital"


class _Vocoder:
    def __init__(self, codec: int, new):
        if not VOICE_AVAILABLE:
            raise RuntimeError(NOT_BUILT)
        self.codec = codec
        self._state = getattr(_lib, new)(codec)
        if not self._state:
            raise RuntimeError("the vocoder could not be created")

    def reset(self):
        """Before a new transmission."""
        _lib.pluto_dv_reset(self._state)

    def __del__(self):
        if getattr(self, "_state", None) and _lib is not None:  # None: the interpreter is shutting down
            _lib.pluto_dv_free(self._state)
            self._state = None


class Encoder(_Vocoder):
    def __init__(self, codec: int):
        super().__init__(codec, "pluto_dv_encoder_new")

    def encode(self, pcm: np.ndarray) -> np.ndarray:
        """pcm: SAMPLES int16 -> BITS[codec] bits, all zero if the encoder fails."""
        bits = np.zeros(BITS[self.codec], np.uint8)
        _lib.pluto_dv_encode(self._state, np.ascontiguousarray(pcm, np.int16), bits)
        return bits


class Decoder(_Vocoder):
    def __init__(self, codec: int):
        super().__init__(codec, "pluto_dv_decoder_new")

    def decode(self, bits: np.ndarray):
        """BITS[codec] bits -> (SAMPLES int16, bit errors the FEC saw; -1 with silence if the frame is unusable)."""
        pcm = np.zeros(SAMPLES, np.int16)
        errors = _lib.pluto_dv_decode(self._state, np.ascontiguousarray(bits, np.uint8), pcm)
        return pcm, errors
