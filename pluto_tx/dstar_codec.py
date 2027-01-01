"""D-STAR, digital voice mode (DV): the coding of what is on the air, and the transmitter. Without GNU Radio; the
receiver is pluto_advanced_rx/dstar_rx.py.

A transmission is a bit sync, the frame sync, the header (callsigns, convolutional code, interleaved, scrambled) and
then frames of 20 ms: 72 bits of speech (AMBE 3600x2400) and 24 bits of slow data. Every 21st frame (420 ms) carries
the data sync in place of slow data; the other 20 carry the "slow data": a short text, a copy of the header for a
receiver that joins late, and GPS positions. 4800 bit/s GMSK, a 1 is the higher frequency: what MMDVM sends with its
usual settings (on the same path that gets DMR and C4FM right) and what a recording of a repeater shows. Programs that
work on discriminator audio often call the opposite "normal"; the receiver takes both.

The framing follows the JARL specification as implemented in G4KLX's MMDVM and MMDVMHost (GPL-2.0-or-later).
"""
from dataclasses import dataclass

import numpy as np

from . import dv_bits, dv_tx, dv_voice

BIT_RATE = 4800
DEVIATION_HZ = 1200.0
FRAME_BITS = 96
VOICE_BITS = 72
SLOW_BITS = 24
SUPERFRAME = 21        # frames, the first of them with the data sync
HEADER_BYTES = 41
HEADER_BITS = 660      # coded
TEXT_LENGTH = 20
CALL_LENGTH = 8
SUFFIX_LENGTH = 4
CQ = "CQCQCQ"
DIRECT = "DIRECT"


def _bit_string(text: str) -> np.ndarray:
    return np.array([int(c) for c in text], np.uint8)


# The 15 bits of the frame sync, with the five of the bit sync before them for the receiver to look for.
FRAME_SYNC = _bit_string("111011001010000")
PREAMBLE = _bit_string("01" * 48 + "0")
DATA_SYNC = dv_bits.bytes_to_bits(bytes([0x55, 0x2D, 0x16]), lsb_first=True)
END_PATTERN = dv_bits.bytes_to_bits(bytes([0x55, 0x55, 0x55, 0x55, 0xC8, 0x7A]), lsb_first=True)
SCRAMBLE = bytes([0x70, 0x4F, 0x93])
FILLER = b"f" * 3

_CODE = dv_bits.ConvolutionalCode(taps=((0, 1, 2), (0, 2)))


def _scrambler(n: int) -> np.ndarray:
    """The header's pseudo random bits, x^7 + x^4 + 1, started with all ones."""
    register, out = [1] * 7, np.empty(n, np.uint8)
    for i in range(n):
        out[i] = register[6] ^ register[3]
        register = [int(out[i])] + register[:6]
    return out


def _interleaver() -> np.ndarray:
    """Place on the air of each coded header bit."""
    places = [j + 28 * r if r <= 12 else j + 336 + 27 * (r - 12)
              for j in range(28) for r in range(24 if j < 27 else 12)]
    return np.array(places)


_PRBS = _scrambler(HEADER_BITS)
_PLACES = _interleaver()


@dataclass
class Header:
    my: str
    ur: str = CQ
    rpt1: str = DIRECT
    rpt2: str = DIRECT
    suffix: str = ""
    flags: int = 0

    def pack(self) -> bytes:
        """41 bytes: flags, RPT2, RPT1, UR, MY, suffix, CRC."""
        raw = bytes([self.flags, 0, 0]) + b"".join(
            field(value, CALL_LENGTH) for value in (self.rpt2, self.rpt1, self.ur, self.my)
        ) + field(self.suffix, SUFFIX_LENGTH)
        return raw + dv_bits.crc_x25(raw)

    @classmethod
    def unpack(cls, raw: bytes):
        """-> Header, or None if the CRC is wrong."""
        if len(raw) != HEADER_BYTES or dv_bits.crc_x25(raw[:39]) != raw[39:]:
            return None
        text = [bytes(b & 0x7F for b in raw[a:b]).decode("ascii", errors="replace").rstrip(" \x00")
                for a, b in ((3, 11), (11, 19), (19, 27), (27, 35), (35, 39))]
        return cls(my=text[3], ur=text[2], rpt1=text[1], rpt2=text[0], suffix=text[4], flags=raw[0])


def field(value: str, length: int) -> bytes:
    """A callsign field: upper case ASCII, padded with spaces."""
    if len(value) > length or not (value.isascii() and value.isprintable()):
        raise ValueError(f"D-STAR: {value!r} is not at most {length} printable ASCII characters")
    return value.upper().ljust(length).encode("ascii")


def header_encode(header: bytes) -> np.ndarray:
    """41 bytes -> the 660 bits on the air."""
    bits = np.concatenate((dv_bits.bytes_to_bits(header, lsb_first=True), np.zeros(2, np.uint8)))
    out = np.empty(HEADER_BITS, np.uint8)
    out[_PLACES] = _CODE.encode(bits)
    return out ^ _PRBS


def header_decode(soft: np.ndarray):
    """660 soft bits, positive for a 1 -> Header, or None."""
    soft = np.asarray(soft, float) * np.where(_PRBS, -1.0, 1.0)
    bits = _CODE.decode(soft[_PLACES])
    return Header.unpack(dv_bits.bits_to_bytes(bits[:8 * HEADER_BYTES], lsb_first=True))


def scramble(three: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(three, SCRAMBLE))


def text_blocks(text: str) -> list:
    """The 20 characters of the slow data text as four blocks of 6 bytes."""
    data = text.encode("ascii").ljust(TEXT_LENGTH)
    return [bytes([0x40 | n]) + data[5 * n:5 * n + 5] for n in range(4)]


def header_blocks(header: bytes) -> list:
    """A copy of the header for receivers that missed it: nine blocks of up to five bytes."""
    return [bytes([0x50 | len(header[i:i + 5])]) + header[i:i + 5].ljust(5, b"f") for i in range(0, len(header), 5)]


def check_text(text: str) -> str:
    if len(text) > TEXT_LENGTH or not (text.isascii() and text.isprintable()):
        raise ValueError(f"the D-STAR text is at most {TEXT_LENGTH} printable ASCII characters")
    return text


def superframe_slow_data(header: bytes, text: str, number: int) -> list:
    """The 20 pieces of 3 bytes of superframe `number`, scrambled: the text in every other one, else the header."""
    blocks = text_blocks(text) if text and number % 2 == 0 else header_blocks(header)
    data = b"".join(blocks).ljust(60, b"f")
    return [scramble(data[i:i + 3]) for i in range(0, 60, 3)]


def to_symbols(bits: np.ndarray) -> np.ndarray:
    return 2.0 * bits - 1.0


class DstarTransmitter(dv_tx.VoiceTransmitter):
    codec = dv_voice.DSTAR
    period_symbols = FRAME_BITS  # 20 ms

    def __init__(self, my: str = "", ur: str = CQ, rpt1: str = DIRECT, rpt2: str = DIRECT, suffix: str = "",
                 text: str = ""):
        super().__init__(dv_tx.Modulator(dv_tx.gaussian_pulse(), DEVIATION_HZ))
        self.set_call(my, ur, rpt1, rpt2, suffix, text)

    def set_call(self, my: str, ur: str = CQ, rpt1: str = DIRECT, rpt2: str = DIRECT, suffix: str = "",
                 text: str = ""):
        """For the next start(). my: your callsign, without it start() refuses."""
        header = Header(my=my.strip(), ur=ur or CQ, rpt1=rpt1 or DIRECT, rpt2=rpt2 or DIRECT, suffix=suffix)
        packed = header.pack()  # raises on a bad field
        text = check_text(text)
        with self._lock:
            self.my = header.my
            self._next = (packed, text)

    def _check_ready(self):
        if not self.my:
            raise ValueError("no callsign set: a D-STAR transmission carries your own callsign")

    def _begin(self):
        self._header, self._text = self._next
        self._frame = 0
        self._slow = []
        self._send(to_symbols(np.concatenate((PREAMBLE, FRAME_SYNC, header_encode(self._header)))))

    def _voice(self, pcm):
        number = self._frame % SUPERFRAME
        if number == 0:
            slow = DATA_SYNC
            self._slow = superframe_slow_data(self._header, self._text, self._frame // SUPERFRAME)
        else:
            slow = dv_bits.bytes_to_bits(self._slow[number - 1], lsb_first=True)
        self._send(to_symbols(np.concatenate((self._encoder.encode(pcm), slow))))
        self._frame += 1

    def _finish(self):
        self._send(to_symbols(END_PATTERN))
        self._send(np.zeros(4))  # let the symbol filter run out under the carrier
