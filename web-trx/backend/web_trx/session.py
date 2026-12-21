"""Session-backend interface + the WebSocket-facing SessionManager.

Exactly one operator, exactly one physical device per direction (tx/rx) at
a time -- see docs/PROJECT_PLAN.md section 3. Two SessionBackend
implementations are planned: SimBackend (sim_backend.py, pure Python/numpy,
no GNU Radio/libiio needed -- what this dev container can actually run) and
a later GnuRadioBackend (radio_backend.py, only runs where pluto-tx's
GNU Radio/libiio dependencies are installed) that wires up
PlutoTxFlowgraph/AdvancedRxFlowgraph/FftProbe/PlutoSafety following the
exact pattern pluto_cli/runtime.py already proves works. SessionManager
itself never imports GNU Radio and is fully testable against SimBackend.
"""
from __future__ import annotations

import abc
import asyncio
import dataclasses
import logging
import os
import time
from collections.abc import Awaitable, Callable

import numpy as np
from fastapi import WebSocket, WebSocketDisconnect

from . import ft8_series, js8_series, modes, protocol, station

logger = logging.getLogger("web_trx.session")

# Operator gone (last browser closed, network lost): every transmission ends
# at once; if nobody is back within NO_OPERATOR_GRACE_S (a page reload, a
# short network drop), RX and TX are disconnected -- the devices never keep
# running unattended. After a server start (connections may have been
# restored) the same happens if no browser connects within STARTUP_GRACE_S.
NO_OPERATOR_GRACE_S = float(os.environ.get("WEB_TRX_NO_OPERATOR_S", "10"))
STARTUP_GRACE_S = 60.0

# Browser responsiveness (docs/BROWSER_AUDIO.md): every HB_INTERVAL_S each browser gets an 'hb' event and must
# answer 'hb_ack' from its JavaScript event loop. If no connected browser answered for CLIENT_TIMEOUT_S while
# a transmission is on or armed, it ends at once -- a hung tab (TCP still open) otherwise keeps a server-driven
# transmission (FT8/JS8/POCSAG/..., the JS8 automation) going; uvicorn's own WebSocket pings only notice a dead
# network after up to 20 s. Unresponsive sockets are closed with UNRESPONSIVE_CLOSE_CODE.
HB_INTERVAL_S = float(os.environ.get("WEB_TRX_HB_INTERVAL_S", "1"))
CLIENT_TIMEOUT_S = float(os.environ.get("WEB_TRX_CLIENT_TIMEOUT_S", "5"))
LIVENESS_CHECK_S = 0.25
HB_SEND_TIMEOUT_S = 1.0
UNRESPONSIVE_CLOSE_CODE = 4000
ABORT_TIMEOUT_S = 2.0

Direction = str  # "tx" | "rx"


class SessionError(Exception):
    """A refused request (bad mode/frequency/device, wrong state, ...) --
    becomes an 'error' event to the requesting client, never a raw
    traceback. Mirrors pluto-cli's own 'error' event (see
    pluto_cli/README.md section 6)."""


@dataclasses.dataclass
class SpectrumFrame:
    row: np.ndarray  # float32 dB, low-to-high frequency
    center_hz: float
    span_hz: float
    generation: int


@dataclasses.dataclass
class AudioFrame:
    pcm16: bytes
    sample_rate_hz: int
    channels: int = 1  # 2: interleaved left/right


EventSink = Callable[[str, dict], Awaitable[None]]
SpectrumSink = Callable[[SpectrumFrame], Awaitable[None]]
AudioSink = Callable[[AudioFrame], Awaitable[None]]


class SessionBackend(abc.ABC):
    """One radio session. `bind()` is called exactly once, before any other
    method, wiring the three sinks the backend uses to push events/data
    up to connected clients -- the backend never talks to a WebSocket
    directly, so it stays testable (and, for SimBackend, importable) with
    zero web/asyncio-server dependencies beyond these plain callables."""

    def bind(self, emit_event: EventSink, on_spectrum: SpectrumSink, on_audio: AudioSink) -> None:
        self._emit_event = emit_event
        self._on_spectrum = on_spectrum
        self._on_audio = on_audio

    def device_types(self) -> dict[str, list[list[str]]]:
        """{direction: [[device_type, label], ...]} -- what the frontend's
        device dropdowns offer. Sent with the 'hello' event."""
        return {"rx": [], "tx": []}

    # The operator's station data (web_trx/station.py). Every backend sets the
    # start value (station.from_environment()) in __init__; GnuRadioBackend
    # also persists it.
    station: dict

    def set_station(self, value: dict) -> None:
        """value is already validated by station.normalize()."""
        self.station = dict(value)

    # JS8 automation (pluto-tx J9, web_trx/js8_automation.py) -- optional; backends that have it override these.
    async def js8_automation_request(self, action: str, params: dict) -> None:
        raise SessionError("JS8 automation is not available")

    async def adsl_clear(self) -> None:
        raise SessionError("ADS-L is not available")

    def adsl_snapshot(self) -> dict:
        """ADS-L aircraft heard so far, for a client joining later (sent with 'hello')."""
        return {}

    async def meshcore_clear(self) -> None:
        raise SessionError("MeshCore is not available")

    async def meshcore_options(self, params: dict) -> None:
        raise SessionError("MeshCore is not available")

    async def meshcore_channel_set(self, name: str, secret: str) -> None:
        raise SessionError("MeshCore is not available")

    async def meshcore_channel_delete(self, name: str) -> None:
        raise SessionError("MeshCore is not available")

    def meshcore_snapshot(self) -> dict:
        """Nodes and packets heard so far and the channel names, for a client joining later. Never a channel key."""
        return {}

    async def jtty_clear(self) -> None:
        raise SessionError("JTTY is not available")

    async def jtty_preview(self, text: str, tone_hz: float) -> dict:
        raise SessionError("JTTY is not available")

    def jtty_snapshot(self) -> dict:
        """JTTY messages heard so far, for a client joining later (sent with 'hello')."""
        return {}

    async def aprs_clear(self) -> None:
        raise SessionError("APRS is not available")

    async def aprs_auto_ack(self, enabled: bool) -> None:
        raise SessionError("APRS is not available")

    def aprs_snapshot(self) -> dict:
        """APRS stations and packets heard so far, for a client joining later (sent with 'hello')."""
        return {}

    async def adsb_clear(self) -> None:
        raise SessionError("ADS-B is not available")

    def adsb_snapshot(self) -> dict:
        """ADS-B aircraft heard so far, for a client joining later (sent with 'hello')."""
        return {}

    def operator_activity(self) -> None:
        """Any request from a browser: the operator is there (JS8 idle watchdog)."""

    def operator_gone(self) -> None:
        """No browser connected any more: automation switches itself off at once."""

    def features(self) -> dict:
        """Optional capabilities for the frontend, sent with 'hello'. E.g.
        {"fft_zoom_max": 64}: the backend zooms the spectrum itself
        (set_gain rx fft_zoom), so the frontend must not crop rows."""
        return {}

    @abc.abstractmethod
    async def scan(self, direction: Direction, device_type: str) -> dict[str, str]:
        """Returns {connection_string: human_label}."""

    @abc.abstractmethod
    async def connect(self, direction: Direction, device_type: str, connection: str) -> None:
        ...

    @abc.abstractmethod
    async def disconnect(self, direction: Direction) -> None:
        ...

    @abc.abstractmethod
    async def select_mode(self, direction: Direction, mode: str, params: dict) -> None:
        ...

    @abc.abstractmethod
    async def tune(self, direction: Direction, freq_hz: float) -> None:
        ...

    @abc.abstractmethod
    async def set_gain(self, direction: Direction, name: str, value: float) -> None:
        ...

    @abc.abstractmethod
    async def ptt(self, on: bool, reason: str = "ptt_off") -> None:
        """FT8/JS8: on arms a transmit series (ft8_series.py / js8_series.py), off
        cancels an armed one -- `reason` goes into its *_cancelled event."""

    @abc.abstractmethod
    async def estop(self) -> None:
        """Immediate, idempotent, must never raise -- mirrors PlutoSafety's
        force_safe_state() (pluto_tx/safety.py)."""

    @abc.abstractmethod
    async def submit_tx_audio(self, frame: AudioFrame) -> None:
        """Microphone audio from the browser, consumed while PTT is on and
        the active TX mode is audio-based. Silently dropped otherwise."""

    @abc.abstractmethod
    def snapshot(self) -> dict:
        """Current session state for a newly-connected client's 'hello'
        event (device/mode/frequency/keyed per direction)."""

    @abc.abstractmethod
    async def shutdown(self) -> None:
        """Safe teardown, idempotent -- called on server shutdown."""


class SessionManager:
    """Owns the single SessionBackend instance and every connected
    WebSocket. Multiple browser tabs from the same operator MAY connect
    concurrently (all receive the same broadcast events/spectrum/audio,
    and any of them can issue requests) -- 'never more than one user' is a
    deployment assumption (single shared login, see docs/PROJECT_PLAN.md),
    not a second lock enforced here."""

    REQUESTS = (
        "scan", "connect", "disconnect", "select_mode", "tune", "set_gain",
        "ptt_on", "ptt_off", "estop", "set_station", "js8_auto", "adsl_clear", "adsb_clear", "aprs_clear", "aprs_auto_ack", "meshcore_clear", "meshcore_options", "meshcore_channel_set",
        "meshcore_channel_delete", "jtty_clear", "jtty_preview", "hb_ack",
    )

    def __init__(self, backend: SessionBackend, tx_log=None):
        self.backend = backend
        self.backend.bind(self._emit_event, self._on_spectrum, self._on_audio)
        self._clients: set[WebSocket] = set()
        self.tx_log = tx_log  # TxLog | None, see txlog.py
        self._no_operator_task: asyncio.Task | None = None
        self._last_ack: dict[WebSocket, float] = {}   # browser -> monotonic time of its last hb_ack
        self._hb_seq = 0
        self._liveness_task: asyncio.Task | None = None
        self._aborting = False

    def start(self) -> None:
        """Called once the event loop runs (server startup)."""
        self._schedule_no_operator(STARTUP_GRACE_S, stop_tx_now=False)
        self._liveness_task = asyncio.create_task(self._liveness_loop())

    async def stop(self) -> None:
        task, self._liveness_task = self._liveness_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    # -- browser responsiveness ------------------------------------------------------------------------------
    async def _liveness_loop(self) -> None:
        last_hb = time.monotonic()
        while True:
            try:
                await asyncio.sleep(LIVENESS_CHECK_S)
                now = time.monotonic()
                if now - last_hb >= HB_INTERVAL_S:
                    last_hb = now
                    self._hb_seq += 1
                    await self._send_heartbeats(self._hb_seq)
                await self._check_liveness(time.monotonic())
            except asyncio.CancelledError:
                return
            except Exception:  # the watchdog itself must keep running
                logger.exception("browser liveness check failed")

    async def _send_heartbeats(self, seq: int) -> None:
        payload = {"event": "hb", "seq": seq, "t": time.time()}

        async def send(ws: WebSocket) -> None:
            try:  # a hung browser with full TCP buffers must not hold up the others
                await asyncio.wait_for(ws.send_json(payload), HB_SEND_TIMEOUT_S)
            except Exception:  # judged by its (missing) hb_ack, not by this send
                logger.debug("heartbeat to a browser not sent", exc_info=True)
        await asyncio.gather(*(send(ws) for ws in list(self._clients)))

    def _tx_active(self) -> bool:
        tx = self.backend.snapshot().get("tx") or {}
        return bool(tx.get("keyed") or tx.get("ft8_armed") or tx.get("js8_armed"))

    async def _check_liveness(self, now: float) -> None:
        stale = [ws for ws in list(self._clients) if now - self._last_ack.get(ws, now) > CLIENT_TIMEOUT_S]
        responsive = any(ws not in stale for ws in self._clients)
        if stale:
            for ws in stale:
                self._clients.discard(ws)
                self._last_ack.pop(ws, None)
                asyncio.create_task(self._close_unresponsive(ws))
            logger.warning("%d browser(s) did not answer for %.0f s -- closed", len(stale), CLIENT_TIMEOUT_S)
        if not responsive and not self._aborting and self._tx_active():
            await self._end_transmission_unresponsive()

    async def _close_unresponsive(self, ws: WebSocket) -> None:
        try:
            await asyncio.wait_for(ws.close(code=UNRESPONSIVE_CLOSE_CODE, reason="browser unresponsive"),
                                   HB_SEND_TIMEOUT_S)
        except Exception:  # a hung socket may not even close cleanly
            logger.debug("closing an unresponsive browser failed", exc_info=True)

    async def _end_transmission_unresponsive(self) -> None:
        self._aborting = True
        try:
            logger.warning("browser unresponsive for %.0f s -- ending the transmission", CLIENT_TIMEOUT_S)
            try:
                self.backend.operator_gone()  # JS8 automation off at once
            except Exception:
                logger.exception("switching the JS8 automation off failed")
            try:
                await asyncio.wait_for(self.backend.ptt(False, reason="client_unresponsive"), ABORT_TIMEOUT_S)
            except Exception:  # never leave the TX up: a stuck unkey becomes an E-STOP
                logger.exception("ending the transmission failed, forcing E-STOP")
                await self.backend.estop()
            await self._emit_event("tx_aborted", {"reason": "client_unresponsive", "timeout_s": CLIENT_TIMEOUT_S})
        finally:
            self._aborting = False

    def _schedule_no_operator(self, grace_s: float, stop_tx_now: bool) -> None:
        if self._no_operator_task is not None:
            self._no_operator_task.cancel()
        self._no_operator_task = asyncio.create_task(self._operator_gone(grace_s, stop_tx_now))

    async def _operator_gone(self, grace_s: float, stop_tx_now: bool) -> None:
        try:
            tx = self.backend.snapshot()["tx"]
            if stop_tx_now and (tx.get("keyed") or tx.get("ft8_armed") or tx.get("js8_armed")):
                logger.warning("no browser connected -- ending the transmission")
                await self.backend.ptt(False, reason="no_operator")
            await asyncio.sleep(grace_s)
        except asyncio.CancelledError:
            return
        except Exception:  # never leave the TX up because of an error here
            logger.exception("ending the transmission failed, forcing E-STOP")
            await self.backend.estop()
        if self._clients:
            return
        self._no_operator_task = None
        snap = self.backend.snapshot()
        for direction in ("tx", "rx"):
            if snap[direction].get("connection") is None:
                continue
            logger.warning("no browser for %.0f s -- disconnecting %s", grace_s, direction)
            try:
                await self.backend.disconnect(direction)
                await self._emit_event("disconnected", {"direction": direction, "reason": "no_operator"})
            except Exception:
                logger.exception("disconnecting %s failed", direction)
                if direction == "tx":
                    await self.backend.estop()

    @property
    def backend_name(self) -> str:
        return type(self.backend).__name__

    async def handle_connection(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)
        self._last_ack[ws] = time.monotonic()
        if self._no_operator_task is not None:  # operator back in time: keep the devices
            self._no_operator_task.cancel()
            self._no_operator_task = None
        try:
            await ws.send_json({
                "event": "hello", "backend": self.backend_name,
                "device_types": self.backend.device_types(), "features": self.backend.features(),
                "mode_options": modes.client_options(), "station": self.backend.station,
                # FT8 slot clock in the browser: offset between its clock and ours.
                "server_time": time.time(),
                "adsl": self.backend.adsl_snapshot(),
                "adsb": self.backend.adsb_snapshot(),
                "aprs": self.backend.aprs_snapshot(),
                "jtty": self.backend.jtty_snapshot(),
                "meshcore": self.backend.meshcore_snapshot(),
                **self.backend.snapshot(),
            })
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                text = message.get("text")
                data = message.get("bytes")
                if text is not None:
                    await self._handle_text(text, ws)
                elif data is not None:
                    await self._handle_binary(data)
        except WebSocketDisconnect:
            pass
        finally:
            self._clients.discard(ws)
            self._last_ack.pop(ws, None)
            if not self._clients:
                try:
                    self.backend.operator_gone()  # JS8 automation off at once, before any grace period
                except Exception:
                    logger.exception("switching the JS8 automation off failed")
                self._schedule_no_operator(NO_OPERATOR_GRACE_S, stop_tx_now=True)

    async def _handle_text(self, text: str, ws: WebSocket | None = None) -> None:
        import json

        try:
            payload = json.loads(text)
        except ValueError:
            await self._emit_event("error", {"message": "malformed JSON request"})
            return
        request = payload.get("request")
        if request not in self.REQUESTS:
            await self._emit_event("error", {"message": f"unknown request '{request}'"})
            return
        params = {k: v for k, v in payload.items() if k != "request"}
        if request == "hb_ack":  # automatic answer: proves the page is alive, NOT operator activity
            if ws is not None and ws in self._clients:
                self._last_ack[ws] = time.monotonic()
            return
        try:
            self.backend.operator_activity()
            await self._dispatch(request, params)
        except SessionError as e:
            await self._emit_event("error", {"message": str(e), "request": request,
                                             "direction": params.get("direction")})
        except Exception as e:
            logger.exception("unhandled error handling request %r", request)
            await self._emit_event("error", {"message": f"internal error: {e}", "request": request,
                                             "direction": params.get("direction")})

    async def _dispatch(self, request: str, params: dict) -> None:
        b = self.backend
        if request == "scan":
            devices = await b.scan(params["direction"], params["device_type"])
            await self._emit_event("scanned", {"direction": params["direction"], "devices": devices})
        elif request == "connect":
            await b.connect(params["direction"], params["device_type"], params.get("connection") or "")
            await self._emit_event("connected", {"direction": params["direction"]})
        elif request == "disconnect":
            await b.disconnect(params["direction"])
            await self._emit_event("disconnected", {"direction": params["direction"]})
        elif request == "select_mode":
            try:
                mode_params = modes.normalize_params(params["direction"], params["mode"], params.get("params") or {})
            except ValueError as e:
                raise SessionError(str(e)) from e
            await b.select_mode(params["direction"], params["mode"], mode_params)
            await self._emit_mode(params["direction"], params["mode"], mode_params)
        elif request == "tune":
            await b.tune(params["direction"], float(params["freq_hz"]))
            await self._emit_event("tuned", {"direction": params["direction"], "freq_hz": params["freq_hz"]})
        elif request == "set_gain":
            value = params["value"]  # a number, or a string for choices like the RX AGC mode
            await b.set_gain(params["direction"], params["name"], value if isinstance(value, str) else float(value))
        elif request == "ptt_on":
            await b.ptt(True)
        elif request == "ptt_off":
            await b.ptt(False)
        elif request == "estop":
            await b.estop()
        elif request == "adsl_clear":
            await b.adsl_clear()
            await self._emit_event("adsl_cleared", {})
        elif request == "meshcore_clear":
            await b.meshcore_clear()
            await self._emit_event("meshcore_cleared", {})
        elif request == "meshcore_options":
            await b.meshcore_options(params)
        elif request == "meshcore_channel_set":
            await b.meshcore_channel_set(str(params.get("name", "")), str(params.get("secret", "")))
        elif request == "meshcore_channel_delete":
            await b.meshcore_channel_delete(str(params.get("name", "")))
        elif request == "jtty_clear":
            await b.jtty_clear()
            await self._emit_event("jtty_cleared", {})
        elif request == "jtty_preview":
            await self._emit_event("jtty_preview", await b.jtty_preview(str(params.get("text", ""))[:modes.JTTY_MAX_TEXT_LEN + 1], float(params.get("tone_hz", modes.JTTY_TONE_DEFAULT_HZ))))
        elif request == "aprs_clear":
            await b.aprs_clear()
            await self._emit_event("aprs_cleared", {})
        elif request == "aprs_auto_ack":
            await b.aprs_auto_ack(params.get("enabled") is True)
        elif request == "adsb_clear":
            await b.adsb_clear()
            await self._emit_event("adsb_cleared", {})
        elif request == "js8_auto":
            await b.js8_automation_request(str(params.get("action", "")), params)
        elif request == "set_station":
            try:
                value = station.normalize(params.get("call", ""), params.get("locator", ""))
            except ValueError as e:
                raise SessionError(str(e)) from e
            b.set_station(value)
            await self._emit_event("station", value)
            tx = b.snapshot()["tx"]
            if tx.get("mode") in ("ft8", "js8"):  # the message text depends on the station data
                await self._emit_mode("tx", tx["mode"], tx.get("mode_params") or {})

    async def _emit_mode(self, direction: str, mode: str, mode_params: dict) -> None:
        fields = {"direction": direction, "mode": mode, "params": mode_params}
        if direction == "tx" and mode == "ft8":
            # Preview of what will actually be sent (pluto-tx' compose()).
            try:
                fields["text"] = ft8_series.compose_text(self.backend.station, mode_params)
            except (RuntimeError, ImportError, ValueError):
                logger.exception("composing the FT8 message failed")
                fields["text"] = ""
        if direction == "tx" and mode == "js8":
            # Preview: what receivers will show, and how many frames (pluto-tx' js8_message).
            try:
                frames, fields["text"] = js8_series.build_message(self.backend.station, mode_params)
                fields["frames"] = len(frames)
                fields["duration_s"] = js8_series.transmission_time_s(len(frames), mode_params["submode"])
                fields["problem"] = ""
            except ValueError as e:
                fields.update(text="", frames=0, duration_s=0.0, problem=str(e))
            except (RuntimeError, ImportError):
                logger.exception("building the JS8 message failed")
                fields.update(text="", frames=0, duration_s=0.0, problem="JS8 codec not available")
        await self._emit_event("mode", fields)

    async def _handle_binary(self, data: bytes) -> None:
        if not data or protocol.peek_frame_type(data) != protocol.BinaryFrameType.TX_AUDIO:
            return
        sample_rate_hz, pcm16 = protocol.decode_tx_audio(data)
        await self.backend.submit_tx_audio(AudioFrame(pcm16=pcm16, sample_rate_hz=sample_rate_hz))

    async def _emit_event(self, name: str, fields: dict) -> None:
        if self.tx_log is not None:
            self._record_tx_log(name, fields)
        await self._broadcast_json({"event": name, **fields})

    def _record_tx_log(self, event_name: str, fields: dict) -> None:
        """keyed -> open a record (using the backend's own tx snapshot for
        mode/freq/device/params, not the event's fields -- keeps this
        working for ANY SessionBackend, not just fields SimBackend happens
        to put on its own 'keyed' event). unkeyed/estop -> close it;
        closing twice (e.g. estop after an already-unkeyed state) is a
        harmless no-op, see TxLog.record_unkeyed()."""
        if event_name == "keyed":
            tx = self.backend.snapshot()["tx"]
            params = dict(tx.get("mode_params") or {})
            if "text" in fields:  # FT8/JS8: the message actually sent, built from station data + params
                params["text"] = fields["text"]
            if "frame" in fields:  # JS8: one record per frame
                params["frame"], params["of"] = fields["frame"], fields.get("of")
            self.tx_log.record_keyed(
                mode=tx.get("mode"), freq_hz=tx.get("freq_hz"),
                device_type=tx.get("device_type"), connection=tx.get("connection"),
                params=params,
            )
        elif event_name in ("unkeyed", "estop"):
            self.tx_log.record_unkeyed()

    async def _on_spectrum(self, frame: SpectrumFrame) -> None:
        payload = protocol.encode_spectrum_row(frame.row, frame.center_hz, frame.span_hz, frame.generation)
        await self._broadcast_bytes(payload)

    async def _on_audio(self, frame: AudioFrame) -> None:
        payload = protocol.encode_rx_audio(frame.pcm16, frame.sample_rate_hz, frame.channels)
        await self._broadcast_bytes(payload)

    async def _broadcast_json(self, payload: dict) -> None:
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001 -- a dead client must not break the others
                self._clients.discard(ws)

    async def _broadcast_bytes(self, payload: bytes) -> None:
        for ws in list(self._clients):
            try:
                await ws.send_bytes(payload)
            except Exception:  # noqa: BLE001
                self._clients.discard(ws)
