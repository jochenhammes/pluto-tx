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
import functools
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable

import numpy as np
from fastapi import WebSocket, WebSocketDisconnect

from . import ft8_series, js8_series, modes, profiles, protocol, rtc, station
from .client import Client
from .recorder import Recorder
from .store import StateStore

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
# WebRTC microphone audio is still on its way when PTT is released (jitter buffer, network).
PTT_TAIL_S = float(os.environ.get("WEB_TRX_PTT_TAIL_S", "0.3"))
# receiver modes whose frequency the transmitter never follows
NO_COUPLING_RX_MODES = ("adsb", "adsl", "wfm", "meshcore")

Direction = str  # "tx" | "rx"


class SessionError(Exception):
    """A refused request (bad mode/frequency/device, wrong state, ...) --
    becomes an 'error' event to the requesting client, never a raw
    traceback. Mirrors pluto-cli's own 'error' event (see
    pluto_cli/README.md section 6). `code` (with `params`) lets the browser
    show the message in its own language; `message` is the fallback."""

    def __init__(self, message: str, code: str | None = None, **params):
        super().__init__(message)
        self.code = code
        self.params = params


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

    async def hello_state(self) -> dict:
        """Everything a newly connected browser needs from this backend."""
        return {
            "device_types": self.device_types(), "features": self.features(), "station": self.station,
            "adsl": self.adsl_snapshot(), "adsb": self.adsb_snapshot(), "aprs": self.aprs_snapshot(),
            "jtty": self.jtty_snapshot(), "meshcore": self.meshcore_snapshot(), "dmr": self.dmr_snapshot(), "dv": self.dv_snapshot(),
            **self.snapshot(),
        }

    async def make_safe(self, device_type: str, connection: str) -> None:
        """Puts a transmit device into its safe state without a flowgraph of this backend holding it (after the
        process that held it ended while keyed). Backends without hardware have nothing to do."""

    async def set_view_center(self, center_hz: float | None) -> tuple[float | None, float]:
        """Shows the receive spectrum around center_hz without retuning the receiver (None: around its frequency again).
        -> (the middle now shown or None, how far it can be from the frequency)"""
        return None, 0.0

    async def dmr_clear(self) -> None:
        raise SessionError("DMR is not available")

    def dmr_snapshot(self) -> dict:
        """DMR calls, names, texts and positions received so far, for a client joining later."""
        return {}

    async def dv_clear(self) -> None:
        raise SessionError("D-STAR and C4FM are not available")

    def dv_snapshot(self) -> dict:
        """D-STAR and C4FM calls received so far and the mode detected on the channel, for a client joining later."""
        return {}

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

    async def tx_prepare(self, on: bool) -> None:
        """For a board that can only receive or transmit (ESP32-S3): load the transmitter firmware, or go back."""
        raise SessionError("this device needs no preparation", code="invalid_request")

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


def _same_kind_of_frequency(rx: dict, tx: dict) -> bool:
    """A transmitter only follows a receiver of its own kind: the frequency noted for a radio tuned by hand (AIOC)
    says nothing about where an SDR is tuned, and the other way round."""
    return bool(rx.get("radio_freq")) == bool(tx.get("radio_freq"))


class SessionManager:
    """Owns the radios (one "rig" per receiver, the first one also has the transmitter) and every connected browser.

    All browsers get the same events. Only one of them at a time has the transmitter (UX concept section 12): the
    first to use it, until it leaves or another one takes over; E-STOP works from every browser.
    """

    REQUESTS = (
        "scan", "connect", "disconnect", "select_mode", "tune", "set_gain",
        "ptt_on", "ptt_off", "estop", "tx_prepare", "set_station", "js8_auto", "adsl_clear", "adsb_clear", "aprs_clear", "aprs_auto_ack", "meshcore_clear", "meshcore_options", "meshcore_channel_set",
        "meshcore_channel_delete", "jtty_clear", "jtty_preview", "dmr_clear", "dv_clear", "hb_ack",
        "tx_take", "couple", "rx_add", "rx_remove", "memory_save", "memory_delete", "record", "clip_delete",
        "set_level", "view", "view_center", "rtc_offer", "rtc_close", "ping",
    )
    TX_ALWAYS = ("ptt_on", "tx_prepare", "js8_auto", "aprs_auto_ack", "couple")
    # JS8 automation actions that only read: every page asks for them on load, which must not claim the transmitter.
    JS8_READ_ACTIONS = ("status", "inbox")
    TX_BY_DIRECTION = ("connect", "disconnect", "select_mode", "tune", "set_gain")
    # Microphone modes: over WebRTC the audio arrives later than the PTT release, so the transmitter stays on a little.
    MIC_MODES = ("fm", "ssb", "lsb", "m17", "rade", "dmr", "dstar", "c4fm")

    def __init__(self, backend: SessionBackend, tx_log=None, *, rig_factory=None, store: StateStore | None = None,
                 recorder: Recorder | None = None):
        self.backend = backend
        self.rigs: dict[int, SessionBackend] = {1: backend}
        self.rig_factory = rig_factory
        self.store = store or StateStore()
        self.recorder = recorder or Recorder(None)
        self.recorder._on_clip = self._clip_written
        self._clients: dict = {}   # websocket -> Client
        self.tx_log = tx_log  # TxLog | None, see txlog.py
        self._tx_owner: Client | None = None
        self._mic_client: Client | None = None    # whose WebRTC microphone is on the air
        self._tail_task: asyncio.Task | None = None
        self._coupling_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._row_rate: dict[int, tuple[float, int, float]] = {}  # rx -> (window start, rows, rows per second)
        self._last_call: dict[int, str] = {}      # rx -> callsign last heard (recording)
        self._level_open: dict[int, bool] = {}
        self._no_operator_task: asyncio.Task | None = None
        self._hb_seq = 0
        self._liveness_task: asyncio.Task | None = None
        self._aborting = False
        self._bind(1, backend)

    def _bind(self, number: int, rig: SessionBackend) -> None:
        rig.bind(functools.partial(self._rig_event, number), functools.partial(self._on_spectrum, rx=number),
                 functools.partial(self._on_audio, rx=number))

    def start(self) -> None:
        """Called once the event loop runs (server startup)."""
        self._schedule_no_operator(STARTUP_GRACE_S, stop_tx_now=False)
        self._liveness_task = asyncio.create_task(self._liveness_loop())
        for number in self.store.receivers:
            if number != 1:
                self._spawn(self._add_receiver(number))

    async def stop(self) -> None:
        task, self._liveness_task = self._liveness_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.recorder.close()

    async def shutdown_rigs(self) -> None:
        for number, rig in list(self.rigs.items()):
            try:
                await rig.shutdown()
            except Exception:
                logger.exception("shutting down rig %d failed", number)

    def _spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._spawned)
        return task

    def _spawned(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("background task failed", exc_info=task.exception())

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
                    self._broadcast({"event": "hb", "seq": self._hb_seq, "t": time.time()})
                self.recorder.tick()
                await self._check_liveness(time.monotonic())
            except asyncio.CancelledError:
                return
            except Exception:  # the watchdog itself must keep running
                logger.exception("browser liveness check failed")

    def _tx_active(self) -> bool:
        tx = self.backend.snapshot().get("tx") or {}
        return bool(tx.get("keyed") or tx.get("ft8_armed") or tx.get("js8_armed"))

    async def _check_liveness(self, now: float) -> None:
        stale = [c for c in self._clients.values() if c.dead or now - c.last_ack > CLIENT_TIMEOUT_S]
        owner_lost = self._tx_owner is not None and self._tx_owner in stale
        responsive = any(c not in stale for c in self._clients.values())
        if stale:
            for client in stale:
                self._spawn(self._drop(client, UNRESPONSIVE_CLOSE_CODE, "browser unresponsive"))
            logger.warning("%d browser(s) did not answer for %.0f s -- closed", len(stale), CLIENT_TIMEOUT_S)
        if (not responsive or owner_lost) and not self._aborting and self._tx_active():
            await self._end_transmission_unresponsive()

    async def _drop(self, client: Client, code: int, reason: str) -> None:
        self._forget(client)
        try:
            await asyncio.wait_for(client.ws.close(code=code, reason=reason), HB_SEND_TIMEOUT_S)
        except Exception:  # a hung socket may not even close cleanly
            logger.debug("closing an unresponsive browser failed", exc_info=True)
        await self._release(client)

    def _forget(self, client: Client) -> None:
        self._clients.pop(client.ws, None)
        client.dead = True

    async def _release(self, client: Client) -> None:
        """What a browser that is gone leaves behind."""
        await client.stop()
        if client.rtc is not None:
            peer, client.rtc = client.rtc, None
            await peer.close()
        if self._mic_client is client:
            self._mic_client = None
        if self._tx_owner is client:
            self._tx_owner = None
            self._tell_owner()

    async def _end_transmission_unresponsive(self) -> None:
        self._aborting = True
        try:
            logger.warning("browser unresponsive for %.0f s -- ending the transmission", CLIENT_TIMEOUT_S)
            try:
                self.backend.operator_gone()  # JS8 automation off at once
            except Exception:
                logger.exception("switching the JS8 automation off failed")
            try:
                await asyncio.wait_for(self._unkey("client_unresponsive"), ABORT_TIMEOUT_S)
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
            if stop_tx_now and self._tx_active():
                logger.warning("no browser connected -- ending the transmission")
                await self._unkey("no_operator")
            await asyncio.sleep(grace_s)
        except asyncio.CancelledError:
            return
        except Exception:  # never leave the TX up because of an error here
            logger.exception("ending the transmission failed, forcing E-STOP")
            await self.backend.estop()
        if self._clients:
            return
        self._no_operator_task = None
        for number, rig in list(self.rigs.items()):
            snap = rig.snapshot()
            for direction in ("tx", "rx") if number == 1 else ("rx",):
                if snap[direction].get("connection") is None:
                    continue
                logger.warning("no browser for %.0f s -- disconnecting %s %d", grace_s, direction, number)
                try:
                    await rig.disconnect(direction)
                    await self._emit_event("disconnected", _tag(number, {"direction": direction, "reason": "no_operator"}))
                except Exception:
                    logger.exception("disconnecting %s failed", direction)
                    if direction == "tx":
                        await rig.estop()

    @property
    def backend_name(self) -> str:
        return getattr(self.backend, "backend_label", type(self.backend).__name__)

    # -- one browser ---------------------------------------------------------------------------------------
    async def handle_connection(self, ws: WebSocket) -> None:
        await ws.accept()
        client = Client(ws)
        if self._no_operator_task is not None:  # operator back in time: keep the devices
            self._no_operator_task.cancel()
            self._no_operator_task = None
        try:
            hello = await self._hello(client)
            # No await between queueing the hello and joining the broadcast: nothing overtakes it.
            client.last_ack = time.monotonic()
            client.send_json(hello)
            self._clients[ws] = client
            client.start()
            while not client.dead:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                text = message.get("text")
                data = message.get("bytes")
                if text is not None:
                    await self._handle_text(text, client)
                elif data is not None:
                    await self._handle_binary(data, client)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            was_owner = self._tx_owner is client or self._mic_client is client
            self._forget(client)
            if was_owner and self._clients and self._tx_active():
                try:
                    await self._unkey("owner_gone")
                except Exception:
                    logger.exception("ending the transmission failed, forcing E-STOP")
                    await self.backend.estop()
            await self._release(client)
            if not self._clients:
                try:
                    self.backend.operator_gone()  # JS8 automation off at once, before any grace period
                except Exception:
                    logger.exception("switching the JS8 automation off failed")
                self._schedule_no_operator(NO_OPERATOR_GRACE_S, stop_tx_now=True)

    async def _hello(self, client: Client) -> dict:
        state = await self.backend.hello_state()
        others = {}
        for number, rig in self.rigs.items():
            if number != 1:
                others[str(number)] = await rig.hello_state()
        client.told_other = self._tx_owner is not None
        return {
            "event": "hello", "backend": self.backend_name, **state,
            "mode_options": modes.client_options(),
            # FT8 slot clock in the browser: offset between its clock and ours.
            "server_time": time.time(),
            "client_id": client.id, "webrtc": rtc.AVAILABLE, "levels": list(profiles.LEVELS),
            "receivers": others, "coupling": dict(self.store.coupling), "memories": list(self.store.memories),
            "record": {str(n): m for n, m in self.recorder.mode.items()}, "recording_available": self.recorder.available,
            "clips": self.recorder.list(), "tx_other": client.told_other,
        }

    # -- requests ------------------------------------------------------------------------------------------
    async def _handle_text(self, text: str, client: Client | None = None) -> None:
        try:
            payload = json.loads(text)
            if not isinstance(payload, dict):
                raise TypeError("not an object")
        except (ValueError, TypeError):
            await self._emit_event("error", {"message": "malformed JSON request"})
            return
        request = payload.get("request")
        if request not in self.REQUESTS:
            await self._emit_event("error", {"message": f"unknown request '{request}'"})
            return
        params = {k: v for k, v in payload.items() if k != "request"}
        if request == "hb_ack":  # automatic answer: proves the page is alive, NOT operator activity
            if client is not None:
                client.last_ack = time.monotonic()
            return
        try:
            if request in ("ping", "set_level", "view", "rtc_offer", "rtc_close"):  # about this connection only
                await self._dispatch_client(request, params, client)
                return
            self.backend.operator_activity()
            if client is not None and not self._may_send(request, params, client):
                return
            await self._dispatch(request, params, client)
        except SessionError as e:
            await self._emit_error(str(e), request, params, e.code, e.params)
        except (KeyError, TypeError, ValueError) as e:
            logger.warning("invalid request %r: %s", request, e)
            await self._emit_error(f"invalid request: {e}", request, params, "invalid_request")
        except Exception as e:
            logger.exception("unhandled error handling request %r", request)
            await self._emit_error(f"internal error: {e}", request, params, "internal")

    async def _emit_error(self, message: str, request: str, params: dict, code: str | None = None,
                          code_params: dict | None = None) -> None:
        fields = {"message": message, "request": request, "direction": params.get("direction")}
        if code:
            fields["code"] = code
            if code_params:
                fields["params"] = code_params
        if params.get("rx") not in (None, 1):
            fields["rx"] = params["rx"]
        await self._emit_event("error", fields)

    def _may_send(self, request: str, params: dict, client: Client) -> bool:
        """The transmitter belongs to one browser at a time: the first to use it claims it."""
        uses_tx = request in self.TX_ALWAYS or (request in self.TX_BY_DIRECTION and params.get("direction") == "tx")
        if request == "ptt_off":
            return self._tx_owner in (None, client)   # stopping someone else's transmission is what E-STOP is for
        if not uses_tx or (request == "js8_auto" and params.get("action") in self.JS8_READ_ACTIONS):
            return True
        if self._tx_owner not in (None, client):
            raise SessionError("another browser has the transmitter", code="tx_owned_elsewhere")
        if self._tx_owner is None:
            self._tx_owner = client
            self._tell_owner()
        return True

    def _tell_owner(self) -> None:
        for client in self._clients.values():
            other = self._tx_owner is not None and self._tx_owner is not client
            if other != client.told_other:
                client.told_other = other
                client.send_json({"event": "tx_owner", "other": other})

    async def _dispatch_client(self, request: str, params: dict, client: Client | None) -> None:
        if client is None:
            return
        if request == "ping":
            client.send_json({"event": "pong", "t": params.get("t")})
        elif request == "set_level":
            if params.get("level") not in profiles.LEVELS:
                raise SessionError(f"level must be one of {list(profiles.LEVELS)}", code="invalid_request")
            client.level = params["level"]
            client.send_json({"event": "level", "level": client.level})
        elif request == "view":
            client.view_spectrum = {int(n) for n in params.get("spectrum", [])}
            client.view_audio = {int(n) for n in params.get("audio", [])}
        elif request == "rtc_close":
            if client.rtc is not None:
                peer, client.rtc = client.rtc, None
                await peer.close()
        elif request == "rtc_offer":
            if not rtc.AVAILABLE:
                raise SessionError("WebRTC is not available on this server", code="no_webrtc")
            if client.rtc is not None:
                await client.rtc.close()
            peer = client.rtc = rtc.Peer(lambda: client.profile, functools.partial(self._on_mic, client))
            # While the peer answers, _release() may take it away: the browser was given up on (liveness check).
            try:
                sdp = await peer.answer(str(params["sdp"]))
            except Exception:
                wanted = client.rtc is peer
                if wanted:
                    client.rtc = None
                await peer.close()
                if wanted:
                    raise
                logger.debug("audio offer of a browser that is gone", exc_info=True)
                return
            if client.rtc is not peer:
                await peer.close()  # answer() may have opened something after _release() had closed it
                return
            client.send_json({"event": "rtc_answer", "sdp": sdp})

    def _rig(self, params: dict) -> tuple[int, SessionBackend]:
        number = int(params.get("rx") or 1)
        if params.get("direction") == "tx":
            number = 1
        if number not in self.rigs:
            raise SessionError(f"receiver {number} does not exist", code="no_receiver", rx=number)
        return number, self.rigs[number]

    async def _dispatch(self, request: str, params: dict, client: Client | None = None) -> None:
        number, b = self._rig(params) if request not in ("rx_add", "rx_remove", "record", "clip_delete") else (1, self.backend)
        if request == "scan":
            devices = await b.scan(params["direction"], params["device_type"])
            await self._emit_event("scanned", _tag(number, {"direction": params["direction"], "devices": devices}))
        elif request == "connect":
            connection = params.get("connection") or ""
            await self._check_device_free(number, params["direction"], params["device_type"], connection)
            await b.connect(params["direction"], params["device_type"], connection)
            await self._emit_event("connected", _tag(number, {"direction": params["direction"]}))
        elif request == "disconnect":
            await b.disconnect(params["direction"])
            await self._emit_event("disconnected", _tag(number, {"direction": params["direction"]}))
        elif request == "select_mode":
            try:
                mode_params = modes.normalize_params(params["direction"], params["mode"], params.get("params") or {})
            except ValueError as e:
                raise SessionError(str(e), code="invalid_params") from e
            await b.select_mode(params["direction"], params["mode"], mode_params)
            await self._emit_mode(params["direction"], params["mode"], mode_params, number)
        elif request == "tune":
            freq_hz = float(params["freq_hz"])
            await b.tune(params["direction"], freq_hz)
            if params["direction"] == "tx":
                self._note_tx_offset(freq_hz)
            await self._emit_event("tuned", _tag(number, {"direction": params["direction"], "freq_hz": params["freq_hz"]}))
        elif request == "view_center":  # the waterfall dragged sideways: the receiver stays on its frequency
            center = params.get("center_hz")
            center, reach = await b.set_view_center(None if center is None else float(center))
            await self._emit_event("view_center", _tag(number, {"center_hz": center, "reach_hz": reach}))
        elif request == "set_gain":
            value = params["value"]  # a number, or a string for choices like the RX AGC mode
            await b.set_gain(params["direction"], params["name"], value if isinstance(value, str) else float(value))
        elif request == "tx_prepare":
            await self.backend.tx_prepare(params.get("on") is True)
        elif request == "ptt_on":
            await self._key(client)
        elif request == "ptt_off":
            await self._release_ptt(client)
        elif request == "estop":
            self._cancel_tail()
            self._mic_client = None
            await b.estop()
        elif request == "tx_take":
            if client is not None and self._tx_owner is not client:
                if self._tx_active():
                    raise SessionError("the transmitter is busy -- stop the transmission first", code="tx_busy")
                self._tx_owner = client
                self._tell_owner()
        elif request == "couple":
            await self._set_coupling(params)
        elif request == "rx_add":
            await self._add_receiver(int(params.get("rx") or 2))
        elif request == "rx_remove":
            await self._remove_receiver(int(params.get("rx") or 2))
        elif request == "memory_save":
            try:
                self.store.save_memory(params.get("memory"))
            except (ValueError, TypeError) as e:
                raise SessionError(str(e), code="invalid_memory") from e
            await self._emit_event("memories", {"memories": list(self.store.memories)})
        elif request == "memory_delete":
            self.store.delete_memory(str(params.get("id")))
            await self._emit_event("memories", {"memories": list(self.store.memories)})
        elif request == "record":
            await self._set_record(int(params.get("rx") or 1), str(params.get("mode")))
        elif request == "clip_delete":
            self.recorder.delete(str(params.get("file")))
            await self._emit_event("clips", {"clips": self.recorder.list()})
        elif request == "dmr_clear":
            await b.dmr_clear()
            await self._emit_event("dmr_cleared", _tag(number, {}))
        elif request == "dv_clear":
            await b.dv_clear()
            await self._emit_event("dv_cleared", _tag(number, {}))
        elif request == "adsl_clear":
            await b.adsl_clear()
            await self._emit_event("adsl_cleared", _tag(number, {}))
        elif request == "meshcore_clear":
            await b.meshcore_clear()
            await self._emit_event("meshcore_cleared", _tag(number, {}))
        elif request == "meshcore_options":
            await b.meshcore_options({k: v for k, v in params.items() if k != "rx"})
        elif request == "meshcore_channel_set":
            await b.meshcore_channel_set(str(params.get("name", "")), str(params.get("secret", "")))
        elif request == "meshcore_channel_delete":
            await b.meshcore_channel_delete(str(params.get("name", "")))
        elif request == "jtty_clear":
            await b.jtty_clear()
            await self._emit_event("jtty_cleared", _tag(number, {}))
        elif request == "jtty_preview":
            await self._emit_event("jtty_preview", await b.jtty_preview(str(params.get("text", ""))[:modes.JTTY_MAX_TEXT_LEN + 1], float(params.get("tone_hz", modes.JTTY_TONE_DEFAULT_HZ))))
        elif request == "aprs_clear":
            await b.aprs_clear()
            await self._emit_event("aprs_cleared", _tag(number, {}))
        elif request == "aprs_auto_ack":
            await b.aprs_auto_ack(params.get("enabled") is True)
        elif request == "adsb_clear":
            await b.adsb_clear()
            await self._emit_event("adsb_cleared", _tag(number, {}))
        elif request == "js8_auto":
            await b.js8_automation_request(str(params.get("action", "")), params)
        elif request == "set_station":
            try:
                value = station.normalize(params.get("call", ""), params.get("locator", ""))
            except ValueError as e:
                raise SessionError(str(e), code="invalid_station") from e
            for rig in self.rigs.values():
                rig.set_station(value)
            await self._emit_event("station", value)
            tx = self.backend.snapshot()["tx"]
            if tx.get("mode") in ("ft8", "js8"):  # the message text depends on the station data
                await self._emit_mode("tx", tx["mode"], tx.get("mode_params") or {})

    async def _emit_mode(self, direction: str, mode: str, mode_params: dict, number: int = 1) -> None:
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
        await self._emit_event("mode", _tag(number, fields))

    # -- transmitter ----------------------------------------------------------------------------------------
    async def _key(self, client: Client | None) -> None:
        self._cancel_tail()
        self._mic_client = client if client is not None and client.rtc is not None else None
        try:
            await self.backend.ptt(True)
        except Exception:
            self._mic_client = None
            raise

    async def _release_ptt(self, client: Client | None) -> None:
        tx = self.backend.snapshot()["tx"]
        if self._mic_client is not None and self._mic_client is client and tx.get("keyed") and tx.get("mode") in self.MIC_MODES:
            if self._tail_task is None:
                self._tail_task = self._spawn(self._tail(PTT_TAIL_S))
            return
        await self._unkey("ptt_off")

    async def _tail(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        self._tail_task = None
        self._mic_client = None
        await self.backend.ptt(False)

    def _cancel_tail(self) -> None:
        if self._tail_task is not None:
            self._tail_task.cancel()
            self._tail_task = None

    async def _unkey(self, reason: str) -> None:
        self._cancel_tail()
        self._mic_client = None
        await self.backend.ptt(False, reason=reason)

    async def _on_mic(self, client: Client, pcm16: bytes, sample_rate_hz: int) -> None:
        if client is self._mic_client:
            await self.backend.submit_tx_audio(AudioFrame(pcm16=pcm16, sample_rate_hz=sample_rate_hz))

    async def _handle_binary(self, data: bytes, client: Client | None = None) -> None:
        if not data or protocol.peek_frame_type(data) != protocol.BinaryFrameType.TX_AUDIO:
            return
        if client is not None and self._tx_owner not in (None, client):
            return
        sample_rate_hz, pcm16 = protocol.decode_tx_audio(data)
        await self.backend.submit_tx_audio(AudioFrame(pcm16=pcm16, sample_rate_hz=sample_rate_hz))

    # -- coupling -------------------------------------------------------------------------------------------
    async def _set_coupling(self, params: dict) -> None:
        coupling = self.store.coupling
        number = int(params.get("rx", coupling["rx"]) or 1)
        if number not in self.rigs:
            raise SessionError(f"receiver {number} does not exist", code="no_receiver", rx=number)
        offset = float(params.get("offset_hz", coupling["offset_hz"]))
        if not -1e9 <= offset <= 1e9:
            raise SessionError("offset out of range", code="invalid_params")
        coupling.update(configured=True, coupled=bool(params.get("coupled", coupling["coupled"])), rx=number,
                        offset_hz=offset)
        self.store.save()
        await self._emit_event("coupling", dict(coupling))
        await self._apply_coupling()

    def _note_tx_offset(self, tx_freq_hz: float) -> None:
        """The operator tuned the transmitter while it follows a receiver: that is a new offset."""
        coupling = self.store.coupling
        rig = self.rigs.get(coupling["rx"])
        if not coupling["coupled"] or rig is None:
            return
        rx = rig.snapshot()["rx"]
        if rx.get("mode") in NO_COUPLING_RX_MODES or not _same_kind_of_frequency(rx, self.backend.snapshot()["tx"]):
            return
        offset = tx_freq_hz - rx["freq_hz"]
        if abs(offset - coupling["offset_hz"]) >= 1.0:
            coupling["offset_hz"] = offset
            self.store.save()
            self._broadcast({"event": "coupling", **coupling})

    async def _apply_coupling(self) -> None:
        async with self._coupling_lock:
            coupling = self.store.coupling
            rig = self.rigs.get(coupling["rx"])
            if not coupling["coupled"] or rig is None:
                return
            rx = rig.snapshot()["rx"]
            # never follow into a receive-only frequency (ADS-B 1090 MHz, broadcast FM, MeshCore's fixed presets)
            if rx.get("mode") in NO_COUPLING_RX_MODES:
                return
            tx = self.backend.snapshot()["tx"]
            if not _same_kind_of_frequency(rx, tx):
                return
            if tx.get("keyed") or tx.get("ft8_armed") or tx.get("js8_armed") or tx.get("mode") == "meshcore":
                return
            target = rx["freq_hz"] + coupling["offset_hz"]
            if target <= 0 or abs(tx.get("freq_hz", 0.0) - target) < 0.5:
                return
            limits = tx.get("range_hz")  # a narrow transmitter (ESP32-S3) stays where it is instead of refusing
            if limits and not limits[0] <= target <= limits[1]:
                return
            try:
                await self.backend.tune("tx", target)
            except SessionError as e:
                await self._emit_error(str(e), "couple", {"direction": "tx"}, e.code, e.params)
                return
            await self._emit_event("tuned", {"direction": "tx", "freq_hz": target})

    # -- receivers ------------------------------------------------------------------------------------------
    async def _add_receiver(self, number: int) -> None:
        if number not in (2,):
            raise SessionError("only one more receiver (2) is possible", code="no_receiver", rx=number)
        if number in self.rigs:
            return
        if self.rig_factory is None:
            raise SessionError("this server has only one receiver", code="no_receiver", rx=number)
        rig = self.rig_factory(number)
        self._bind(number, rig)
        start = getattr(rig, "start_background_tasks", None)
        if start is not None:
            start()
        state = await rig.hello_state()
        rig.set_station(self.backend.station)
        self.rigs[number] = rig
        self.store.receivers = sorted(self.rigs)
        self.store.save()
        await self._emit_event("receiver_added", {"rx": number, "state": state})

    async def _remove_receiver(self, number: int) -> None:
        if number == 1 or number not in self.rigs:
            raise SessionError(f"receiver {number} cannot be removed", code="no_receiver", rx=number)
        self.recorder.set_mode(number, "off")
        rig = self.rigs.pop(number)
        try:
            await rig.disconnect("rx")
        finally:
            await rig.shutdown()
        self.store.receivers = sorted(self.rigs)
        if self.store.coupling["rx"] == number:
            self.store.coupling.update(rx=1, coupled=False)
            await self._emit_event("coupling", dict(self.store.coupling))
        self.store.save()
        await self._emit_event("receiver_removed", {"rx": number})

    async def _check_device_free(self, number: int, direction: str, device_type: str, connection: str) -> None:
        """One device, one user: refuses a receiver device another receiver holds, and for the second receiver also
        the transmitter's device -- except a Pluto, which receives and transmits at the same time. The first receiver
        and the transmitter share devices as the one transceiver they form (as Web-TRX always did)."""
        def holds(other: dict) -> bool:
            return (other.get("connection") is not None and other.get("device_type") == device_type
                    and (not connection or not other["connection"] or other["connection"] == connection))

        busy = None
        if direction == "rx":
            busy = next((n for n, rig in self.rigs.items() if n != number and holds(rig.snapshot()["rx"])), None)
            if busy is None and number != 1 and device_type != "pluto" and holds(self.backend.snapshot()["tx"]):
                busy = 1
        elif device_type != "pluto":
            busy = next((n for n, rig in self.rigs.items() if n != 1 and holds(rig.snapshot()["rx"])), None)
        if busy is not None:
            raise SessionError(f"this device is already in use (receiver {busy})", code="device_busy", rx=busy)

    # -- recording ------------------------------------------------------------------------------------------
    async def _set_record(self, number: int, mode: str) -> None:
        if not self.recorder.available:
            raise SessionError("recording is not available on this server", code="no_recording")
        if number not in self.rigs:
            raise SessionError(f"receiver {number} does not exist", code="no_receiver", rx=number)
        try:
            self.recorder.set_mode(number, mode)
        except ValueError as e:
            raise SessionError(str(e), code="invalid_params") from e
        await self._emit_event("record", {"rx": number, "mode": mode})

    def _clip_written(self, entry: dict) -> None:
        self._broadcast({"event": "clips", "clips": self.recorder.list()})

    # -- from the rigs --------------------------------------------------------------------------------------
    async def _rig_event(self, number: int, name: str, fields: dict) -> None:
        if number != 1:
            if name.startswith(("js8_auto", "tx_")) or fields.get("direction") == "tx":
                return
            fields = {**fields, "rx": number}
        if name == "m17_fields" and fields.get("src"):
            self._last_call[number] = str(fields["src"])
        elif name == "dmr_status":
            caller = next((s["from"] for s in fields.get("slots", []) if s.get("from") is not None), None)
            if caller is not None:
                self._last_call[number] = str(caller)
        elif name == "dv_status":
            caller = next((c["from"] for c in fields.get("calls", []) if c.get("from")), None)
            if caller is not None:
                self._last_call[number] = str(caller)
        await self._emit_event(name, fields)

    async def _emit_event(self, name: str, fields: dict) -> None:
        if self.tx_log is not None:
            self._record_tx_log(name, fields)
        self._broadcast({"event": name, **fields})
        coupling = self.store.coupling
        if coupling["coupled"] and name in ("tuned", "connected", "mode"):
            tx_side = fields.get("direction") == "tx"
            # the followed receiver moved or changed mode; or the transmitter became able to follow again (it was
            # connected, or left MeshCore's fixed preset)
            if (not tx_side and int(fields.get("rx") or 1) == coupling["rx"]) or (tx_side and name != "tuned"):
                self._spawn(self._apply_coupling())  # not awaited: this runs inside a rig's own message handling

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

    async def _on_spectrum(self, frame: SpectrumFrame, rx: int = 1) -> None:
        now = time.monotonic()
        start, rows, rate = self._row_rate.get(rx, (now, 0, 30.0))
        rows += 1
        if now - start >= 1.0:
            start, rows, rate = now, 0, rows / (now - start)
        self._row_rate[rx] = (start, rows, rate)
        encoded: dict[int, bytes] = {}
        for client in self._clients.values():
            if not client.wants_row(rx, rate):
                continue
            bins = client.profile.spectrum_bins
            if bins not in encoded:
                encoded[bins] = protocol.encode_spectrum_row(frame.row, frame.center_hz, frame.span_hz,
                                                             frame.generation, rx=rx, bins=bins)
            client.send_spectrum(rx, encoded[bins])

    async def _on_audio(self, frame: AudioFrame, rx: int = 1) -> None:
        if self.recorder.mode.get(rx, "off") != "off":
            snap = self.rigs[rx].snapshot()["rx"]
            self.recorder.feed(rx, frame.pcm16, frame.sample_rate_hz, frame.channels,
                               {"freq_hz": snap.get("freq_hz"), "mode": snap.get("mode"), "call": self._last_call.get(rx)})
        encoded: dict[str, bytes] = {}
        for client in self._clients.values():
            if rx not in client.view_audio:
                continue
            if client.rtc is not None and client.rtc.connected:
                client.rtc.feed(rx, frame.pcm16, frame.sample_rate_hz, frame.channels)
                continue
            if client.level not in encoded:
                pcm16, rate, channels = profiles.reduce_pcm(frame.pcm16, frame.sample_rate_hz, frame.channels,
                                                            client.profile)
                encoded[client.level] = protocol.encode_rx_audio(pcm16, rate, channels, rx=rx)
            client.send_audio(encoded[client.level])

    def _broadcast(self, payload: dict) -> None:
        for client in self._clients.values():
            client.send_json(payload)


def _tag(number: int, fields: dict) -> dict:
    """Events of a second receiver say which one they are about; the first one's look as they always did."""
    return fields if number == 1 else {**fields, "rx": number}
