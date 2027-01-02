"""Bit level coding shared by D-STAR (dstar_codec.py) and C4FM (ysf_codec.py): convolutional code with Viterbi
decoder, the two CRC16 variants and the Golay (24,12) code. The algorithms are those of G4KLX's MMDVM and MMDVMHost
(GPL-2.0-or-later), written out here in Python. Bits are numpy arrays of 0 and 1.
"""
import numpy as np


def bytes_to_bits(data: bytes, lsb_first: bool = False) -> np.ndarray:
    return np.unpackbits(np.frombuffer(bytes(data), np.uint8), bitorder="little" if lsb_first else "big")


def bits_to_bytes(bits: np.ndarray, lsb_first: bool = False) -> bytes:
    return np.packbits(np.asarray(bits, np.uint8), bitorder="little" if lsb_first else "big").tobytes()


def uint_to_bits(value: int, width: int) -> np.ndarray:
    """The most significant bit first."""
    return np.array([value >> (width - 1 - i) & 1 for i in range(width)], np.uint8)


def bits_to_uint(bits) -> int:
    value = 0
    for bit in bits:
        value = value << 1 | int(bit)
    return value


class ConvolutionalCode:
    """Rate 1/2. taps: for the two output bits, which of the input bit (delay 0) and the K-1 before it are added."""

    def __init__(self, taps):
        self.memory = max(max(t) for t in taps)
        self.states = 1 << self.memory
        # state: bit d-1 holds the input bit of d steps ago
        masks = [sum(1 << delay for delay in t) for t in taps]
        register = np.array([[state << 1 | bit for bit in (0, 1)] for state in range(self.states)])
        self._out = np.stack([np.vectorize(lambda r: bin(r & mask).count("1") & 1)(register) for mask in masks], axis=2)
        # where each state comes from: two predecessors, the input bit is the state's lowest bit
        s = np.arange(self.states)
        self._input = s & 1
        self._from = np.stack([s >> 1, (s >> 1) | (self.states >> 1)], axis=1)
        self._expected = self._out[self._from, self._input[:, None]] * 2.0 - 1.0  # states x 2 predecessors x 2 bits

    def encode(self, bits: np.ndarray) -> np.ndarray:
        """Every input bit gives two; add self.memory zeros to the input to end in state 0."""
        state = 0
        out = np.empty(2 * len(bits), np.uint8)
        for i, bit in enumerate(bits):
            out[2 * i:2 * i + 2] = self._out[state, int(bit)]
            state = (state << 1 | int(bit)) & (self.states - 1)
        return out

    def decode(self, soft: np.ndarray) -> np.ndarray:
        """soft: two values per input bit, positive for a 1, the size saying how sure. The input ended in state 0.
        -> all input bits, the zeros at the end included."""
        pairs = np.asarray(soft, float).reshape(-1, 2)
        metric = np.full(self.states, -1e18)
        metric[0] = 0.0
        choices = np.empty((len(pairs), self.states), np.uint8)
        states = np.arange(self.states)
        for i, pair in enumerate(pairs):
            total = metric[self._from] + self._expected @ pair
            choices[i] = total[:, 1] > total[:, 0]
            metric = total[states, choices[i]]
        bits = np.empty(len(pairs), np.uint8)
        state = 0
        for i in range(len(pairs) - 1, -1, -1):
            bits[i] = self._input[state]
            state = int(self._from[state, choices[i][state]])
        return bits


def crc_x25(data: bytes) -> bytes:
    """CRC16 of the D-STAR header (CCITT, reflected, inverted), in the order it is sent."""
    crc = 0xFFFF
    for byte in bytes(data):
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x8408 if crc & 1 else 0)
    return (~crc & 0xFFFF).to_bytes(2, "little")


def crc_ccitt(data: bytes) -> bytes:
    """CRC16 of C4FM's blocks (CCITT, most significant bit first, start 0, inverted), in the order it is sent."""
    crc = 0
    for byte in bytes(data):
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1 ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return (~crc & 0xFFFF).to_bytes(2, "big")


def _golay_remainder(value: int) -> int:
    """Remainder of the (23,12) code's division: value is 23 bits, data in the upper 12."""
    for bit in range(22, 10, -1):
        if value >> bit & 1:
            value ^= 0xC75 << (bit - 11)
    return value


def golay24_encode(data: int) -> int:
    """12 bits of data -> 24 bits: the data, 11 bits of check, one of parity."""
    word = data << 11 | _golay_remainder(data << 11)
    return word << 1 | bin(word).count("1") & 1


def _golay_errors() -> list:
    """The error pattern of every syndrome: the code is perfect, up to three wrong bits of 23."""
    table = [0] * 2048
    singles = [1 << i for i in range(23)]
    for a in range(23):
        table[_golay_remainder(singles[a])] = singles[a]
        for b in range(a + 1, 23):
            table[_golay_remainder(singles[a] | singles[b])] = singles[a] | singles[b]
            for c in range(b + 1, 23):
                error = singles[a] | singles[b] | singles[c]
                table[_golay_remainder(error)] = error
    return table


_GOLAY_ERRORS = _golay_errors()


def golay24_decode(word: int):
    """24 bits -> the 12 bits of data, or None if more is wrong than the code corrects."""
    received, parity = word >> 1, word & 1
    error = _GOLAY_ERRORS[_golay_remainder(received)]
    corrected = received ^ error
    if bin(error).count("1") == 3 and bin(corrected).count("1") & 1 != parity:
        return None
    return corrected >> 11
