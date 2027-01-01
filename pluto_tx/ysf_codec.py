"""C4FM (Yaesu System Fusion), digital narrow ("DN", V/D mode 2): the coding of what is on the air, and the
transmitter. Without GNU Radio; the receiver is pluto_advanced_rx/ysf_rx.py.

4800 symbols/s 4FSK, a frame of 100 ms = 480 symbols: 20 of sync, 100 of FICH (frame information: which frame this
is; 32 bits, Golay and convolutional code) and 360 of payload. A transmission is a header frame, communication frames
and a terminator. A communication frame of V/D mode 2 holds five blocks, each 40 bits of data (together 10 bytes,
which by the frame number are a callsign or other text) and 104 bits of one 20 ms speech frame (AMBE+2, 49 bits, the
27 most important ones sent three times). Header and terminator carry the four callsigns at once.

The framing follows G4KLX's MMDVM and MMDVMHost (GPL-2.0-or-later).
"""
from dataclasses import dataclass

import numpy as np

from . import dv_bits, dv_tx, dv_voice

SYMBOL_RATE = 4800
UNIT_HZ = 900.0         # a symbol of +-1; the outer ones, +-3, deviate by 2700 Hz
NARROW_UNIT_HZ = 450.0  # what some radios and repeaters use: 1350 Hz
FRAME_SYMBOLS = 480
FRAME_BITS = 960
SYNC = dv_bits.bytes_to_bits(bytes([0xD4, 0x71, 0xC9, 0x63, 0x4D]))
FICH_AT, PAYLOAD_AT = 40, 240  # bits within a frame
PAYLOAD_BITS = 720
BLOCKS = 5
VCH_BITS = 104
CALL_LENGTH = 10
DEFAULT_DESTINATION = "ALL"

FI_HEADER, FI_COMMUNICATION, FI_TERMINATOR, FI_TEST = range(4)
DT_VD1, DT_DATA_FR, DT_VD2, DT_VOICE_FR = range(4)
MODE_NAMES = {DT_VD1: "V/D 1", DT_DATA_FR: "Data FR", DT_VD2: "DN", DT_VOICE_FR: "VW"}
CM_GROUP, CM_INDIVIDUAL = 0, 3
MR_DIRECT = 0
FRAME_TOTAL = 6         # of a transmission: communication frames run through numbers 0..6

WHITENING = bytes([0x93, 0xD7, 0x51, 0x21, 0x9C, 0x2F, 0x6C, 0xD0, 0xEF, 0x0F,
                   0xF8, 0x3D, 0xF1, 0x73, 0x20, 0x94, 0xED, 0x1E, 0x7C, 0xD8])
_WHITENING_BITS = dv_bits.bytes_to_bits(WHITENING[:13])
_CODE = dv_bits.ConvolutionalCode(taps=((0, 3, 4), (0, 1, 2, 4)))


def _pairs(columns: int) -> np.ndarray:
    """The block interleaver of FICH and data: where coded pair i goes (bit positions, both bits follow each other)."""
    return np.array([row * 2 + 40 * column for row in range(20) for column in range(columns)])


# Where the bit i of a speech block is on the air: 4 rows of 26.
_VOICE_PLACES = np.array([4 * (i % 26) + i // 26 for i in range(VCH_BITS)])


def _interleave(coded: np.ndarray, columns: int) -> np.ndarray:
    places = _pairs(columns)
    out = np.empty(len(coded), coded.dtype)
    out[places], out[places + 1] = coded[0::2], coded[1::2]
    return out


def _deinterleave(received: np.ndarray, columns: int) -> np.ndarray:
    places = _pairs(columns)
    out = np.empty(len(received), received.dtype)
    out[0::2], out[1::2] = received[places], received[places + 1]
    return out


def _protect(data: bytes, columns: int) -> np.ndarray:
    """data with CRC and tail -> interleaved coded bits: 100 * columns of them."""
    body = data + dv_bits.crc_ccitt(data)
    bits = np.concatenate((dv_bits.bytes_to_bits(body), np.zeros(4, np.uint8)))
    return _interleave(_CODE.encode(bits), columns)


def _recover(soft: np.ndarray, columns: int, length: int):
    """-> the data of `length` bytes, or None."""
    bits = _CODE.decode(_deinterleave(soft, columns))
    body = dv_bits.bits_to_bytes(bits[:8 * (length + 2)])
    data = body[:length]
    return data if dv_bits.crc_ccitt(data) == body[length:] else None


def whiten(data: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(data, WHITENING))


# --- symbols -----------------------------------------------------------------------------------------------------------

def to_symbols(bits: np.ndarray) -> np.ndarray:
    """Pairs of bits -> -3, -1, +1, +3: the first bit is the sign, the second picks the outer level."""
    first, second = bits[0::2], bits[1::2]
    return (1.0 - 2.0 * first) * (1.0 + 2.0 * second)


def soft_bits(symbols: np.ndarray) -> np.ndarray:
    """The other way round, as soft values: positive for a 1, the size saying how sure."""
    out = np.empty(2 * len(symbols))
    out[0::2] = np.clip(-symbols, -2, 2)
    out[1::2] = np.clip(np.abs(symbols) - 2.0, -2, 2)
    return out


SYNC_SYMBOLS = to_symbols(SYNC.astype(float))


# --- FICH --------------------------------------------------------------------------------------------------------------

@dataclass
class Fich:
    fi: int = FI_COMMUNICATION
    dt: int = DT_VD2
    fn: int = 0
    ft: int = FRAME_TOTAL
    cm: int = CM_GROUP
    mr: int = MR_DIRECT
    bn: int = 0
    bt: int = 0
    narrow: bool = False
    voip: bool = False
    dgid: int = 0

    def pack(self) -> bytes:
        return bytes([
            self.fi << 6 | self.cm << 2 | self.bn,
            self.bt << 6 | self.fn << 3 | self.ft,
            self.narrow << 6 | self.mr << 3 | self.voip << 2 | self.dt,
            self.dgid & 0x7F,
        ])

    @classmethod
    def unpack(cls, raw: bytes):
        return cls(fi=raw[0] >> 6, cm=raw[0] >> 2 & 3, bn=raw[0] & 3, bt=raw[1] >> 6, fn=raw[1] >> 3 & 7, ft=raw[1] & 7,
                   narrow=bool(raw[2] & 0x40), mr=raw[2] >> 3 & 3, voip=bool(raw[2] & 0x04), dt=raw[2] & 3,
                   dgid=raw[3] & 0x7F)


def fich_encode(fich: Fich) -> np.ndarray:
    """-> the 200 bits on the air."""
    raw = fich.pack()
    raw += dv_bits.crc_ccitt(raw)
    value = int.from_bytes(raw, "big")
    words = np.concatenate([dv_bits.uint_to_bits(dv_bits.golay24_encode(value >> shift & 0xFFF), 24)
                            for shift in (36, 24, 12, 0)])
    return _interleave(_CODE.encode(np.concatenate((words, np.zeros(4, np.uint8)))), 5)


def fich_decode(soft: np.ndarray):
    """200 soft bits -> Fich, or None."""
    bits = _CODE.decode(_deinterleave(np.asarray(soft, float), 5))
    value = 0
    for i in range(4):
        word = dv_bits.golay24_decode(dv_bits.bits_to_uint(bits[24 * i:24 * i + 24]))
        if word is None:
            return None
        value = value << 12 | word
    raw = value.to_bytes(6, "big")
    return Fich.unpack(raw) if dv_bits.crc_ccitt(raw[:4]) == raw[4:] else None


# --- payload -------------------------------------------------------------------------------------------------------------

def voice_encode(ambe: np.ndarray) -> np.ndarray:
    """49 bits of a speech frame -> the 104 bits on the air."""
    bits = np.concatenate((np.repeat(ambe[:27], 3), ambe[27:49], np.zeros(1, np.uint8))).astype(np.uint8)
    out = np.empty(VCH_BITS, np.uint8)
    out[_VOICE_PLACES] = bits ^ _WHITENING_BITS[:VCH_BITS]
    return out


def voice_decode(received: np.ndarray):
    """104 bits -> (49 bits, how many of the tripled bits disagreed)."""
    bits = np.asarray(received, np.uint8)[_VOICE_PLACES] ^ _WHITENING_BITS[:VCH_BITS]
    votes = bits[:81].reshape(27, 3).sum(axis=1)
    errors = int(np.count_nonzero((votes == 1) | (votes == 2)))
    return np.concatenate(((votes >= 2).astype(np.uint8), bits[81:103])), errors


def vd2_payload(data: bytes, voices: list) -> np.ndarray:
    """10 bytes of data and five speech frames (49 bits each) -> 720 bits."""
    data_bits = _protect(whiten(data), 5).reshape(BLOCKS, 40)
    return np.concatenate([np.concatenate((data_bits[i], voice_encode(voices[i]))) for i in range(BLOCKS)])


def vd2_data(soft: np.ndarray):
    """The 10 bytes of data of a V/D mode 2 payload (720 soft bits), or None."""
    coded = np.asarray(soft, float).reshape(BLOCKS, 144)[:, :40].ravel()
    data = _recover(coded, 5, 10)
    return None if data is None else whiten(data)


def vd2_voice(bits: np.ndarray) -> list:
    """The five speech frames of a payload (720 bits) -> [(49 bits, errors)]."""
    return [voice_decode(block) for block in np.asarray(bits, np.uint8).reshape(BLOCKS, 144)[:, 40:]]


def header_payload(first: bytes, second: bytes) -> np.ndarray:
    """The 2 x 20 bytes of a header or terminator frame -> 720 bits."""
    halves = [_protect(whiten(part), 9).reshape(BLOCKS, 72) for part in (first, second)]
    return np.concatenate([np.concatenate((halves[0][i], halves[1][i])) for i in range(BLOCKS)])


def header_data(soft: np.ndarray) -> list:
    """720 soft bits -> [destination+source (20 bytes) or None, downlink+uplink or None]."""
    blocks = np.asarray(soft, float).reshape(BLOCKS, 2, 72)
    out = []
    for part in range(2):
        data = _recover(blocks[:, part].ravel(), 9, 20)
        out.append(None if data is None else whiten(data))
    return out


def frame(fich: Fich, payload: np.ndarray) -> np.ndarray:
    """-> the 960 bits of a frame."""
    return np.concatenate((SYNC, fich_encode(fich), payload))


def field(value: str, length: int = CALL_LENGTH) -> bytes:
    """A callsign field: upper case ASCII, padded with spaces."""
    if len(value) > length or not (value.isascii() and value.isprintable()):
        raise ValueError(f"C4FM: {value!r} is not at most {length} printable ASCII characters")
    return value.upper().ljust(length).encode("ascii")


def text(raw: bytes) -> str:
    return "".join(chr(b) if 32 <= b < 127 else " " for b in raw).strip()


class YsfTransmitter(dv_tx.VoiceTransmitter):
    codec = dv_voice.YSF
    period_symbols = FRAME_SYMBOLS  # 100 ms
    lead_periods = 2

    def __init__(self, my: str = "", destination: str = DEFAULT_DESTINATION, downlink: str = "", uplink: str = "",
                 dgid: int = 0, narrow: bool = False):
        super().__init__(dv_tx.Modulator(dv_tx.rrc_pulse(), UNIT_HZ))
        self.set_call(my, destination, downlink, uplink, dgid, narrow)

    def set_call(self, my: str, destination: str = DEFAULT_DESTINATION, downlink: str = "", uplink: str = "",
                 dgid: int = 0, narrow: bool = False):
        """For the next start(). my: your callsign, without it start() refuses. dgid: 0..99 (0: none). narrow: half
        the deviation."""
        if not 0 <= dgid <= 99:
            raise ValueError(f"the C4FM DG-ID is 0..99, not {dgid}")
        calls = [field(v) for v in (destination.strip() or DEFAULT_DESTINATION, my.strip(), downlink.strip(), uplink.strip())]
        with self._lock:
            self.my = my.strip().upper()
            self._next = (calls, dgid, narrow)

    def check_ready(self):
        if not self.my:
            raise ValueError("no callsign set: a C4FM transmission carries your own callsign")

    def _fich(self, fi: int, fn: int = 0) -> Fich:
        return Fich(fi=fi, fn=fn, dgid=self._dgid, narrow=self._narrow)

    def _begin(self):
        self._calls, self._dgid, self._narrow = self._next
        self._modulator.hz_per_unit = NARROW_UNIT_HZ if self._narrow else UNIT_HZ
        self._number = 0
        self._send(to_symbols(self._header(FI_HEADER).astype(float)))

    def _header(self, fi: int) -> np.ndarray:
        destination, source, downlink, uplink = self._calls
        return frame(self._fich(fi), header_payload(destination + source, downlink + uplink))

    def _voice(self, pcm):
        fn = self._number % (FRAME_TOTAL + 1)
        destination, source, downlink, uplink = self._calls
        # by frame number: the four callsigns, then fields we have nothing for
        data = [destination, source, downlink, uplink][fn] if fn < 4 else b" " * CALL_LENGTH
        samples = dv_voice.SAMPLES
        voices = [self._encoder.encode(pcm[i * samples:(i + 1) * samples]) for i in range(BLOCKS)]
        self._send(to_symbols(frame(self._fich(FI_COMMUNICATION, fn), vd2_payload(data, voices)).astype(float)))
        self._number += 1

    def _finish(self):
        self._send(to_symbols(self._header(FI_TERMINATOR).astype(float)))
        self._send(np.zeros(10))  # let the symbol filter run out under the carrier
