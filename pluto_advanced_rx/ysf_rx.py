"""C4FM (System Fusion) receiver (pluto_tx/ysf_codec.py has the format): callsigns from header, terminator and the
data of the communication frames, speech of the digital narrow mode (V/D mode 2). The other modes are recognised and
named, their speech is not decoded. No GNU Radio; the speech needs libplutodv.so, everything else works without it.
"""
import numpy as np

from pluto_tx import dv_tx, dv_voice
from pluto_tx import ysf_codec as ysf

from . import dv_rx
from .dv_rx import SPS, correlate, levels

_SYNC = ysf.SYNC_SYMBOLS
_SYNC_SPAN = (len(_SYNC) - 1) * SPS + 1
_FRAME = ysf.FRAME_SYMBOLS * SPS
_MARGIN = 10          # samples searched around where the next sync word is expected
_MAX_MISSES = 5       # frames (500 ms) without sync word and FICH end a call
_MIN_GAIN, _MAX_GAIN = 250.0, 1400.0  # Hz per symbol unit: 450 narrow, 900 wide


class YsfReceiver(dv_rx.DvReceiver):
    MODE = "ysf"

    def __init__(self):
        self._decoder = dv_voice.Decoder(dv_voice.YSF) if dv_voice.VOICE_AVAILABLE else None
        super().__init__(6000.0, dv_tx.rrc_pulse())

    def reset(self):
        super().reset()
        self._call = None
        self._searched = 0

    def _process(self):
        while True:
            if self._call is None:
                if not self._search():
                    return
            elif not self._next_frame():
                return

    def _frame_symbols(self, at: int, gain: float, offset: float) -> np.ndarray:
        return (self.samples[at:at + _FRAME:SPS] - offset) / gain

    def _search(self) -> bool:
        """A sync word followed by a FICH that checks out."""
        corr = np.abs(correlate(self.samples, _SYNC))
        for i in np.flatnonzero(corr > 0.85):
            i = int(i)
            if i < self._searched:
                continue
            if i + SPS > len(corr):
                break
            i += int(np.argmax(corr[i:i + SPS]))
            gain, offset = levels(self.samples[i:i + _SYNC_SPAN:SPS], _SYNC)
            if not _MIN_GAIN < abs(gain) < _MAX_GAIN:
                self._searched = i + SPS
                continue
            fich_end = i + (ysf.PAYLOAD_AT // 2) * SPS
            if fich_end > len(self.samples):
                break
            symbols = (self.samples[i + (ysf.FICH_AT // 2) * SPS:fich_end:SPS] - offset) / gain
            if ysf.fich_decode(ysf.soft_bits(symbols)) is None:
                self._searched = i + SPS
                continue
            self.drop(i - _MARGIN)
            self._searched = 0
            self._begin(gain, offset)
            return True
        keep_from = max(len(self.samples) - (ysf.PAYLOAD_AT // 2) * SPS - SPS, 0)
        self._searched = max(self._searched - keep_from, 0)
        self.drop(keep_from)
        return False

    def _begin(self, gain: float, offset: float):
        self._call = {"gain": gain, "offset": offset, "misses": 0, "source": "", "destination": "", "downlink": "",
                      "uplink": "", "cm": ysf.CM_GROUP, "dt": ysf.DT_VD2, "dgid": 0, "announced": False}
        if self._decoder:
            self._decoder.reset()
        self.speech.clear()
        self._update_status()

    def _end(self, used: int):
        self._announce(force=True)
        self._call = None
        self.status = []
        self.drop(used)
        self._searched = 0

    def _next_frame(self) -> bool:
        """The frame starting _MARGIN samples into the buffer."""
        call = self._call
        if _MARGIN + _FRAME + _MARGIN > len(self.samples):
            return False
        at = _MARGIN
        sign = 1.0 if call["gain"] >= 0 else -1.0
        window = correlate(self.samples[:_SYNC_SPAN + 2 * _MARGIN], _SYNC) * sign
        best = int(np.argmax(window))
        found = window[best] > 0.75
        if not found:
            if 2 * _FRAME > len(self.samples):  # a frame may start anywhere within the next one
                return False
            moved = self._sync_elsewhere(sign)
            if moved is not None:
                best, found = moved, True
        if found:
            at = best
            gain, call["offset"] = levels(self.samples[at:at + _SYNC_SPAN:SPS], _SYNC)
            if _MIN_GAIN < abs(gain) < _MAX_GAIN:
                call["gain"] = gain
        symbols = self._frame_symbols(at, call["gain"], call["offset"])
        soft = ysf.soft_bits(symbols)
        fich = ysf.fich_decode(soft[ysf.FICH_AT:ysf.PAYLOAD_AT])
        if fich is None and not found:
            call["misses"] += 1
            if call["misses"] >= _MAX_MISSES:
                self._end(at)
                return True
        else:
            call["misses"] = 0
        if fich is not None:
            call.update(cm=fich.cm, dt=fich.dt, dgid=fich.dgid)
        # Without a FICH the frame is taken for what the ones before were: only a communication frame is likely.
        fi = ysf.FI_COMMUNICATION if fich is None else fich.fi
        payload = soft[ysf.PAYLOAD_AT:]
        if fi in (ysf.FI_HEADER, ysf.FI_TERMINATOR):
            first, second = ysf.header_data(payload)
            if first:
                call["destination"], call["source"] = ysf.text(first[:10]), ysf.text(first[10:])
            if second:
                call["downlink"], call["uplink"] = ysf.text(second[:10]), ysf.text(second[10:])
            self._announce()
        elif fi == ysf.FI_COMMUNICATION and call["dt"] == ysf.DT_VD2 and call["misses"] == 0:
            data = ysf.vd2_data(payload)
            if data is not None and fich is not None and fich.fn < 4:
                call[("destination", "source", "downlink", "uplink")[fich.fn]] = ysf.text(data)
                if fich.fn == 1:
                    self._announce()
            if self._decoder:
                for ambe, _errors in ysf.vd2_voice((payload > 0).astype(np.uint8)):
                    self.speech.add(self._decoder.decode(ambe)[0])
        elif fich is not None and fi == ysf.FI_COMMUNICATION and call["dt"] != ysf.DT_VD2:
            self._announce(force=True)  # no callsign will be read from these frames
        self._update_status()
        if fi == ysf.FI_TERMINATOR:
            self._end(at + _FRAME)
        else:
            self.drop(at + _FRAME - _MARGIN)
        return True

    def _sync_elsewhere(self, sign: float):
        """The sync word, with a FICH that checks out, anywhere in the next frame's length: samples were lost, e.g. by
        an overrun of the receiver's buffer. -> where it starts, or None."""
        corr = correlate(self.samples[:_FRAME + _SYNC_SPAN - 1], _SYNC) * sign
        for i in np.flatnonzero(corr > 0.85):
            i = int(i) + int(np.argmax(corr[i:i + SPS]))
            gain, offset = levels(self.samples[i:i + _SYNC_SPAN:SPS], _SYNC)
            fich_end = i + (ysf.PAYLOAD_AT // 2) * SPS
            if not _MIN_GAIN < abs(gain) < _MAX_GAIN:
                continue
            symbols = (self.samples[i + (ysf.FICH_AT // 2) * SPS:fich_end:SPS] - offset) / gain
            if ysf.fich_decode(ysf.soft_bits(symbols)) is not None:
                return i
        return None

    def _route(self):
        """-> (to, via). In a call by radio ID the destination field holds numbers, not a name."""
        call = self._call
        to = call["destination"] if call["cm"] == ysf.CM_GROUP else ""
        if to:
            to = to.strip("*") or "ALL"  # some send stars for everybody
        via = call["downlink"] if call["downlink"] != call["source"] else ""
        return to, via

    def _announce(self, force: bool = False):
        """One log entry per call, as soon as the sender is known (force: or it will not be)."""
        call = self._call
        if call["announced"] or not (call["source"] or force):
            return
        call["announced"] = True
        to, via = self._route()
        info = f"C4FM {call['source'] or '?'}" + (f" → {to}" if to else "") + (f" via {via}" if via else "")
        if call["dgid"]:
            info += f" (DG-ID {call['dgid']})"
        more = {"source": call["source"]} if call["source"] else {}
        self.emit(info, "" if call["dt"] == ysf.DT_VD2 else f"{ysf.MODE_NAMES[call['dt']]}: speech not decoded", **more)

    def _update_status(self):
        call = self._call
        to, via = self._route()
        entry = {"mode": self.MODE, "offset_hz": int(round(call["offset"])), "kind": ysf.MODE_NAMES[call["dt"]]}
        if call["source"]:
            entry.update({"from": call["source"], "to": to, "via": via})
        if call["dgid"]:
            entry["dgid"] = call["dgid"]
        self.status = [entry]
