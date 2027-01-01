"""DMR transmit in direct mode (simplex, without a repeater): what goes on the air, without GNU Radio.

A transmission is the voice LC header (who calls whom), voice superframes of six bursts (360 ms) and the terminator.
Voice bursts B to E carry the "embedded" link control, which lets a receiver that joins late see the call; every other
superframe it is replaced by the talker alias, normally the callsign.

Bits, speech coding (AMBE+2, mbelib-neo) and modulation are in scripts/install/dmr_tx.c, part of libplutodv.so
(./install.sh digital, GPL-3.0-only). The block for the flowgraph is pluto_tx/dv_block.py.
"""
import ctypes
import threading

import numpy as np

from . import paths

AUDIO_RATE = 8_000     # speech in
SAMPLE_RATE = 48_000   # complex baseband out
PERIOD_IN = 480        # 60 ms of speech: the three vocoder frames of one burst
PERIOD_OUT = 2_880     # 60 ms: one burst and the other timeslot, which stays silent
BURSTS = 6             # of a voice superframe
HEADERS = 2            # voice LC headers ahead of the speech
TERMINATORS = 1
# Silence the block puts ahead of a call. A burst can only be coded once its 60 ms of speech are there; without a
# reserve between here and the antenna every hiccup runs the transmitter dry and shifts the rest of the call, and a
# receiver that expects a burst every 60 ms loses it (seen on a Pluto).
LEAD_PERIODS = 4

ID_MAX = 0xFFFFFF
DEFAULT_TALKGROUP = 9
DEFAULT_COLOR_CODE = 1
ALIAS_MAX = 27         # characters: 6 in the alias header and 7 in each of three blocks

FLCO_GROUP = 0
FLCO_PRIVATE = 3
FLCO_ALIAS_HEADER = 4  # the blocks are 5, 6, 7
ALIAS_FORMAT_8BIT = 1

NO_ID = "no DMR ID set: a DMR transmission carries your own ID (radioid.net)"

DMR_TX_AVAILABLE = False
_lib = None

_LC = ctypes.POINTER(ctypes.c_uint8)
_PCM = np.ctypeslib.ndpointer(np.int16, flags="C_CONTIGUOUS")
_IQ = np.ctypeslib.ndpointer(np.complex64, flags="C_CONTIGUOUS")


def _load():
    global _lib, DMR_TX_AVAILABLE
    for name in paths.digital_voice_candidates():
        try:
            lib = ctypes.CDLL(name)
            lib.pluto_dmr_tx_reset.argtypes = []
            lib.pluto_dmr_tx_reset.restype = ctypes.c_int
            lib.pluto_dmr_tx_lc.argtypes = [ctypes.c_int, ctypes.c_int, _LC, _IQ]
            lib.pluto_dmr_tx_lc.restype = None
            lib.pluto_dmr_tx_voice.argtypes = [ctypes.c_int, ctypes.c_int, _LC, _PCM, _IQ]
            lib.pluto_dmr_tx_voice.restype = ctypes.c_int
        except (OSError, AttributeError):  # missing, or a build that only receives
            continue
        _lib, DMR_TX_AVAILABLE = lib, True
        return


_load()


def _bytes(data):
    return (ctypes.c_uint8 * len(data)).from_buffer_copy(data)


def call_lc(source: int, destination: int, group: bool = True) -> bytes:
    """The 9 bytes of link control of a voice call."""
    for name, value in (("source", source), ("destination", destination)):
        if not 1 <= value <= ID_MAX:
            raise ValueError(f"DMR {name} ID must be 1..{ID_MAX}, not {value}")
    return (bytes([FLCO_GROUP if group else FLCO_PRIVATE, 0, 0])
            + destination.to_bytes(3, "big") + source.to_bytes(3, "big"))


def alias_lcs(alias: str) -> list:
    """The talker alias as link control: the header and as many blocks as the text needs; none without a text."""
    if not alias:
        return []
    if len(alias) > ALIAS_MAX or not (alias.isascii() and alias.isprintable()):
        raise ValueError(f"the DMR talker alias is at most {ALIAS_MAX} printable ASCII characters")
    data = alias.encode("ascii")
    lcs = [bytes([FLCO_ALIAS_HEADER, 0, ALIAS_FORMAT_8BIT << 6 | len(data) << 1]) + data[:6].ljust(6, b"\0")]
    for block, at in enumerate(range(6, len(data), 7), start=1):
        lcs.append(bytes([FLCO_ALIAS_HEADER + block, 0]) + data[at:at + 7].ljust(7, b"\0"))
    return lcs


class DmrTransmitter:
    """One call after the other. period() is called for every 60 ms of speech and returns 60 ms of baseband: silence
    (all zero, no carrier) unless a call is running. start() and end() may be called from another thread.

    The headers take 60 ms each, by which the speech is delayed; end() sends what is still waiting, completes the
    superframe with silence and then the terminator. `done` is False from start() until that has been returned.
    """

    period_in, period_out, lead_periods = PERIOD_IN, PERIOD_OUT, LEAD_PERIODS

    def __init__(self, source_id: int = 0, destination_id: int = DEFAULT_TALKGROUP,
                 color_code: int = DEFAULT_COLOR_CODE, group: bool = True, alias: str = ""):
        if not DMR_TX_AVAILABLE:
            raise RuntimeError("DMR is not available -- see ./install.sh digital")
        self._lock = threading.Lock()
        self._state = "idle"
        self._lead = 0
        self.set_call(source_id, destination_id, color_code, group, alias)

    def set_call(self, source_id: int, destination_id: int, color_code: int = DEFAULT_COLOR_CODE,
                 group: bool = True, alias: str = ""):
        """For the next start(). source_id 0: not set yet, start() refuses."""
        if not 0 <= color_code <= 15:
            raise ValueError(f"the DMR color code is 0..15, not {color_code}")
        aliases = alias_lcs(alias)
        main = call_lc(source_id, destination_id, group) if source_id else None
        with self._lock:
            self.source_id, self.color_code = source_id, color_code
            self._next_lc, self._next_aliases = main, aliases

    @property
    def ready(self) -> bool:
        """An ID is set, start() will not refuse."""
        return self._next_lc is not None

    def check_ready(self):
        """Raise ValueError with the reason if a call cannot be started."""
        if self._next_lc is None:
            raise ValueError(NO_ID)

    def start(self):
        with self._lock:
            if self._next_lc is None:
                raise ValueError(NO_ID)
            if _lib.pluto_dmr_tx_reset():
                raise RuntimeError("the AMBE+2 encoder could not be created")
            # Every other superframe the call itself, in between one part of the talker alias in turn.
            self._embedded = [lc for alias in self._next_aliases for lc in (self._next_lc, alias)] or [self._next_lc]
            self._lc, self._color = self._next_lc, self.color_code
            self._speech = np.zeros(0, np.int16)
            self._headers, self._terminators = HEADERS, TERMINATORS
            self._superframe = self._burst = 0
            self._ending = False
            self._take = 0  # periods of input still accepted after end()
            self._state = "header"
            self._lead = LEAD_PERIODS

    def take_lead(self) -> int:
        """Periods of silence to send ahead of a call that has just started, once per call."""
        with self._lock:
            lead, self._lead = self._lead, 0
        return lead

    def end(self):
        with self._lock:
            if self._state != "idle" and not self._ending:
                self._ending = True
                self._take = 1  # the speech that was on its way when the key was released

    def abort(self):
        """Nothing more after the burst already returned, no terminator."""
        with self._lock:
            self._state = "idle"

    @property
    def done(self) -> bool:
        return self._state == "idle"

    def period(self, speech: np.ndarray) -> np.ndarray:
        """speech: PERIOD_IN samples at AUDIO_RATE, +-1 -> PERIOD_OUT complex64 samples at SAMPLE_RATE, amplitude 1."""
        out = np.zeros(PERIOD_OUT, np.complex64)
        with self._lock:
            if self._state == "idle":
                return out
            if not self._ending or self._take > 0:
                pcm = (np.clip(speech, -1.0, 1.0) * 32767.0).astype(np.int16)
                self._speech = np.concatenate((self._speech, pcm))
                if self._ending:
                    self._take -= 1
            if self._state == "header":
                _lib.pluto_dmr_tx_lc(0, self._color, _bytes(self._lc), out)
                self._headers -= 1
                if not self._headers:
                    self._state = "voice"
            elif self._state == "voice":
                self._voice(out)
            else:
                _lib.pluto_dmr_tx_lc(1, self._color, _bytes(self._lc), out)
                self._terminators -= 1
                if not self._terminators:
                    self._state = "idle"
        return out

    def _voice(self, out):
        pcm = np.zeros(PERIOD_IN, np.int16)
        n = min(PERIOD_IN, len(self._speech))
        pcm[:n] = self._speech[:n]
        self._speech = self._speech[n:]
        lc = self._embedded[self._superframe % len(self._embedded)]
        if _lib.pluto_dmr_tx_voice(self._burst, self._color, _bytes(lc), pcm, out):
            out[:] = 0  # the encoder failed: rather nothing than a broken burst
        self._burst = (self._burst + 1) % BURSTS
        if self._burst == 0:
            self._superframe += 1
            if self._ending and not self._take and not len(self._speech):
                self._state = "terminator"
