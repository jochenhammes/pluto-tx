"""D-STAR DV receiver (pluto_tx/dstar_codec.py has the format): header, late entry by the data sync, speech, slow
data text, copy of the header and GPS positions. No GNU Radio; the speech needs libplutodv.so, everything else works
without it.
"""
import re

import numpy as np

from pluto_tx import dstar_codec as dstar
from pluto_tx import dv_bits, dv_tx, dv_voice

from . import dv_rx
from .dv_rx import SPS, correlate, levels

_START = np.concatenate((dstar.to_symbols(dstar.PREAMBLE[-5:]), dstar.to_symbols(dstar.FRAME_SYNC)))
_DATA = dstar.to_symbols(dstar.DATA_SYNC)
_END = dstar.to_symbols(dstar.END_PATTERN)
_FRAME = dstar.FRAME_BITS * SPS
_SUPERFRAME = dstar.SUPERFRAME * _FRAME
_SYNC_AT = dstar.VOICE_BITS * SPS  # the slow data within a frame
_MARGIN = 6                        # samples searched around where a sync word is expected
_AHEAD = _SYNC_AT + _FRAME + len(_DATA) * SPS  # what a frame needs: room to find the data sync anywhere in it
# Noise is told from a signal by how unequal the sizes of the symbols are (their variance over the square of their
# mean): a signal gives about 0.2, a poor recording up to 0.35, noise 0.43, whatever the level. Averaged over these many frames:
_NOISE_FRAMES = 12                 # 240 ms
_NOISE_END = 0.38                  # more than this over all of them, for longer than a superframe, ends a call: after a gap
                                   # in the samples the call has to live until the next data sync
_NOISE_MUTE = 0.42                 # more than this over the last three: no speech from it

# The position of a D-PRS or NMEA GGA/RMC line, degrees and minutes with their hemisphere.
_POSITION = re.compile(r"(\d{2})(\d{2}\.\d+),?([NS]).{1,3}?(\d{3})(\d{2}\.\d+),?([EW])")


def position(line: str):
    m = _POSITION.search(line)
    if not m:
        return None
    lat = int(m[1]) + float(m[2]) / 60
    lon = int(m[4]) + float(m[5]) / 60
    return (-lat if m[3] == "S" else lat, -lon if m[6] == "W" else lon)


class DstarReceiver(dv_rx.DvReceiver):
    MODE = "dstar"

    def __init__(self):
        self._decoder = dv_voice.Decoder(dv_voice.DSTAR) if dv_voice.VOICE_AVAILABLE else None
        super().__init__(5000.0, dv_tx.gaussian_pulse())

    def reset(self):
        super().reset()
        self._call = None
        self._searched = 0

    # --- search -------------------------------------------------------------------------------------------------
    def _process(self):
        while True:
            if self._call is None:
                if not self._search():
                    return
            elif not self._next_frame():
                return

    def _search(self) -> bool:
        """Look for the start of a transmission (frame sync) or for one under way (two data syncs, a superframe
        apart). -> True: a call has started."""
        start = np.abs(correlate(self.samples, _START))
        data = np.abs(correlate(self.samples, _DATA))
        hits = sorted([(int(i), "start") for i in np.flatnonzero(start > 0.8) if i >= self._searched]
                      + [(int(i), "data") for i in np.flatnonzero(data > 0.85) if i >= self._searched])
        for i, kind in hits:
            if i < self._searched:
                continue
            corr, template = (start, _START) if kind == "start" else (data, _DATA)
            if i + SPS > len(corr):
                break  # the peak may still be coming
            i += int(np.argmax(corr[i:i + SPS]))
            span = (len(template) - 1) * SPS + 1
            gain, offset = levels(self.samples[i:i + span:SPS], template)
            if abs(gain) < 300:  # Hz: D-STAR deviates by 1200, less is something else
                self._searched = i + SPS
                continue
            if kind == "start":
                first = i + len(_START) * SPS
                last = first + (dstar.HEADER_BITS - 1) * SPS
                if last >= len(self.samples):
                    return self._wait(i)
                soft = (self.samples[first:last + 1:SPS] - offset) / gain  # positive: a 1
                header = dstar.header_decode(np.clip(soft, -2, 2))
                if header is None:
                    self._searched = i + SPS
                    continue
                self._begin(first + dstar.HEADER_BITS * SPS, gain, offset)
                self._use_header(header)
                return True
            again = i + _SUPERFRAME
            if again + span + 2 * _MARGIN > len(self.samples):
                return self._wait(i)
            window = correlate(self.samples[again - _MARGIN:again + _MARGIN + span], _DATA)
            if not len(window) or window[int(np.argmax(np.abs(window)))] * corr_sign(gain) < 0.8:
                self._searched = i + SPS
                continue
            if i < _SYNC_AT:
                self._searched = i + SPS
                continue
            # Join at the first of the two; its superframe is only read, not played.
            self._begin(i - _SYNC_AT, gain, offset)
            self._call["muted"] = dstar.SUPERFRAME
            return True
        # keep what a sync word found next time still needs
        done = max(len(self.samples) - len(_START) * SPS - SPS, 0)
        keep_from = max(done - _SYNC_AT, 0)
        self._searched = done - keep_from
        self.drop(keep_from)
        return False

    def _wait(self, i: int) -> bool:
        keep_from = max(i - _SYNC_AT, 0)
        self._searched = i - keep_from
        self.drop(keep_from)
        return False

    # --- the call ------------------------------------------------------------------------------------------------
    def _begin(self, first_frame: int, gain: float, offset: float):
        self.drop(first_frame - _MARGIN)
        self._searched = 0
        self._call = {"gain": gain, "offset": offset, "frame": 0, "misses": 0, "noise": [], "noisy": 0, "muted": 0,
                      "header": None, "text": "", "heard": {}, "sure": {}, "pair": None, "copy": b"", "gps": "",
                      "place": None, "reported": None}
        if self._decoder:
            self._decoder.reset()
        self.speech.clear()
        self._update_status()

    def _end(self, used: int):
        if not self._call["text"] and len(self._call["heard"]) == 4:
            self._show_text(self._call["heard"])  # too short a call to hear it twice
        self._call = None
        self.status = []
        self.drop(used)
        self._searched = 0

    def _next_frame(self) -> bool:
        call = self._call
        at = _MARGIN  # the frame starts here, _MARGIN samples before are kept for the timing
        if at + len(_END) * SPS + _MARGIN > len(self.samples):
            return False
        sign = corr_sign(call["gain"])
        end = correlate(self.samples[at - 2:at + 2 + (len(_END) - 1) * SPS + 1], _END)
        if len(end) and (end * sign).max() > 0.85:
            self._end(at + len(_END) * SPS)
            return True
        if _AHEAD > len(self.samples):
            return False
        number = call["frame"] % dstar.SUPERFRAME
        moved = self._sync_elsewhere(number)
        if moved is not None:
            at, number = moved, 0
            call["frame"], call["misses"], call["noise"], call["noisy"] = 0, 0, [], 0
            call["gain"], call["offset"] = levels(self.samples[at + _SYNC_AT:at + _SYNC_AT + len(_DATA) * SPS:SPS], _DATA)
        if number == 0:
            first = at + _SYNC_AT - _MARGIN
            window = correlate(self.samples[first:first + (len(_DATA) - 1) * SPS + 1 + 2 * _MARGIN], _DATA) * sign
            best = int(np.argmax(window))
            if window[best] > 0.7:
                at += best - _MARGIN
                first = at + _SYNC_AT
                call["gain"], call["offset"] = levels(self.samples[first:first + len(_DATA) * SPS:SPS], _DATA)
                call["misses"] = 0
            else:
                call["misses"] += 1
                if call["misses"] >= 2:
                    self._end(at)
                    return True
        values = self.samples[at:at + _FRAME:SPS]
        low, high = np.percentile(values, (10, 90))
        if high - low > abs(call["gain"]):  # both levels are there: follow the middle between them
            call["offset"] += 0.5 * (float(low + high) / 2 - call["offset"])
        symbols = (values - call["offset"]) / call["gain"]
        bits = (symbols > 0).astype(np.uint8)
        size = np.abs(symbols)
        quality = float(np.var(size) / np.mean(size) ** 2) if np.mean(size) > 0.2 else 1.0
        call["noise"] = (call["noise"] + [quality])[-_NOISE_FRAMES:]
        noise = float(np.mean(call["noise"][-3:])) > _NOISE_MUTE
        bad = len(call["noise"]) == _NOISE_FRAMES and float(np.mean(call["noise"])) > _NOISE_END
        call["noisy"] = call["noisy"] + 1 if bad else 0
        if call["noisy"] > dstar.SUPERFRAME:
            self._end(at + _FRAME)
            return True
        if call["muted"]:
            call["muted"] -= 1
        elif self._decoder and not noise:
            self.speech.add(self._decoder.decode(bits[:dstar.VOICE_BITS])[0])
        if number:
            self._slow_data(number, dstar.scramble(dv_bits.bits_to_bytes(bits[dstar.VOICE_BITS:], lsb_first=True)))
        else:
            call["pair"], call["copy"] = None, b""
        call["frame"] += 1
        self._update_status()
        self.drop(at + _FRAME - _MARGIN)
        return True

    def _sync_elsewhere(self, number: int):
        """A data sync where none belongs means that samples were lost, e.g. by an overrun of the receiver's buffer.
        -> where its frame starts, or None."""
        window = correlate(self.samples[_SYNC_AT:_SYNC_AT + _FRAME + (len(_DATA) - 1) * SPS], _DATA)
        window = window * corr_sign(self._call["gain"])
        best = int(np.argmax(window))
        # Speech bits must not pass for it: only a sync word without a single wrong bit.
        if window[best] <= 0.92 or (number == 0 and abs(best - _MARGIN) <= _MARGIN):
            return None
        best += int(np.argmax(window[best:best + SPS]))
        gain = levels(self.samples[best + _SYNC_AT:best + _SYNC_AT + len(_DATA) * SPS:SPS], _DATA)[0]
        return best if 0.5 < gain / self._call["gain"] < 2.0 else None

    # --- slow data -------------------------------------------------------------------------------------------------
    def _slow_data(self, number: int, three: bytes):
        """Frames 1/2, 3/4, ... of a superframe make blocks of 6 bytes."""
        call = self._call
        if number % 2:
            call["pair"] = three
            return
        if call["pair"] is None:
            return
        block, call["pair"] = call["pair"] + three, None
        kind, n = block[0] & 0xF0, block[0] & 0x0F
        if kind == 0x40 and n < 4:
            # Slow data has no check: each of the four parts has to come the same way twice before it is shown.
            part = bytes(b & 0x7F for b in block[1:6])
            if call["heard"].get(n) == part:
                call["sure"][n] = part
            call["heard"][n] = part
            if len(call["sure"]) == 4:
                self._show_text(call["sure"])
        elif kind == 0x50 and 1 <= n <= 5:
            call["copy"] += block[1:1 + n]
            if len(call["copy"]) == dstar.HEADER_BYTES:
                header = dstar.Header.unpack(call["copy"])
                call["copy"] = b""
                if header and call["header"] is None:
                    self._use_header(header)
        elif kind == 0x30 and 1 <= n <= 5:
            call["gps"] += bytes(b & 0x7F for b in block[1:1 + n]).decode("ascii", errors="replace")
            lines = re.split(r"[\r\n]+", call["gps"])
            call["gps"] = lines[-1][-200:]
            for line in lines[:-1]:
                place = position(line)
                if place:
                    call["place"] = (round(place[0], 5), round(place[1], 5))
            self._report_position()

    def _show_text(self, parts: dict):
        text = b"".join(parts[i] for i in range(4)).decode("ascii", errors="replace")
        text = "".join(c if c.isprintable() else " " for c in text).rstrip()
        if text and text != self._call["text"]:
            self._call["text"] = text
            self.emit(f"D-STAR {self._who()}", text)
            self._update_status()

    def _report_position(self):
        """Once the sender is known, and again only when it has moved."""
        call = self._call
        if call["header"] is not None and call["place"] != call["reported"]:
            call["reported"] = call["place"]
            self.emit(f"D-STAR {self._who()} position", "", lat=call["place"][0], lon=call["place"][1])

    def _who(self) -> str:
        header = self._call["header"]
        if header is None:
            return "?"
        return header.my + (f"/{header.suffix}" if header.suffix else "")

    def _use_header(self, header):
        self._call["header"] = header
        route = "" if header.rpt1 in ("", dstar.DIRECT) else f" via {header.rpt1} / {header.rpt2}"
        self.emit(f"D-STAR {self._who()} → {header.ur}{route}", source=header.my,
                  offset_hz=int(round(self._call["offset"])))
        self._report_position()
        self._update_status()

    def _update_status(self):
        call = self._call
        entry = {"mode": self.MODE, "offset_hz": int(round(call["offset"])), "text": call["text"]}
        header = call["header"]
        if header:
            entry.update({"from": self._who(), "to": header.ur, "rpt1": header.rpt1, "rpt2": header.rpt2})
        self.status = [entry]


def corr_sign(gain: float) -> float:
    return 1.0 if gain >= 0 else -1.0
