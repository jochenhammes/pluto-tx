"""Server side of a rig: a SessionBackend that forwards everything to a worker process (worker.py)."""
from __future__ import annotations

import asyncio
import itertools
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from multiprocessing.connection import Connection
from pathlib import Path

from .. import station
from ..session import AudioFrame, SessionBackend, SessionError, SpectrumFrame

logger = logging.getLogger("web_trx.rig")

START_TIMEOUT_S = 60.0
SHUTDOWN_TIMEOUT_S = 20.0
MAX_RESTARTS = 3            # within RESTART_WINDOW_S; then the rig stays down
RESTART_WINDOW_S = 120.0

_EMPTY_DIRECTION = {"device_type": None, "connection": None, "mode": None, "mode_params": {},
                    "freq_hz": 432_500_000.0, "gains": {}, "keyed": False}


def _empty_snapshot() -> dict:
    return {"tx": {**_EMPTY_DIRECTION, "ft8_armed": False, "js8_armed": False, "power": None, "settings": {}},
            "rx": {**_EMPTY_DIRECTION, "rate_locked": None}}


class RigBackend(SessionBackend):
    def __init__(self, backend: str, name: str = "rx1", env: dict | None = None):
        """`backend`: "sim" or "gnuradio". `env`: environment variables that differ in the worker (settings path)."""
        self.backend_kind = backend
        self.name = name
        self._env = env or {}
        self.station = station.from_environment()
        self._snapshot = _empty_snapshot()
        self._restoring: set[str] = set()
        self._hello: dict = {}
        self._process: subprocess.Popen | None = None
        self._conn: Connection | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._inbox: asyncio.Queue | None = None
        self._consumer: asyncio.Task | None = None
        self._starting: asyncio.Task | None = None
        self._ready: asyncio.Event | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._send_lock = threading.Lock()
        self._closing = False
        self._restarts: list[float] = []

    # -- process --

    def start_background_tasks(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._ready = asyncio.Event()
        self._starting = self._loop.create_task(self._start())

    async def _start(self) -> None:
        parent, child = socket.socketpair()
        env = {**os.environ, **self._env}
        # The worker must find this very package, also when it is run from a source tree without being installed.
        env["PYTHONPATH"] = os.pathsep.join(
            [str(Path(__file__).resolve().parents[2])] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        self._process = subprocess.Popen(  # noqa: ASYNC220 -- returns at once
            [sys.executable, "-m", "web_trx.rig.worker", str(child.fileno())],
                                         pass_fds=(child.fileno(),), env=env)
        child.close()
        self._conn = Connection(parent.detach())
        self._inbox = asyncio.Queue()
        self._consumer = asyncio.create_task(self._consume(self._inbox))
        threading.Thread(target=self._read, args=(self._conn, self._inbox), name=f"rig-{self.name}", daemon=True).start()
        self._send(("init", {"backend": self.backend_kind}))

    async def wait_ready(self) -> None:
        if self._ready is None:
            raise SessionError("rig not started", code="rig_down")
        try:
            await asyncio.wait_for(self._ready.wait(), START_TIMEOUT_S)
        except TimeoutError:
            raise SessionError("the radio process did not start", code="rig_down") from None
        if self._conn is None:
            raise SessionError("the radio process is not running", code="rig_down")

    def _read(self, conn: Connection, inbox: asyncio.Queue) -> None:
        while True:
            try:
                message = conn.recv()
            except (EOFError, OSError):
                message = ("eof",)
            try:
                self._loop.call_soon_threadsafe(inbox.put_nowait, message)
            except RuntimeError:  # the event loop is closed
                return
            if message[0] == "eof":
                return

    def _send(self, message: tuple) -> None:
        conn = self._conn
        if conn is None:
            return
        try:
            with self._send_lock:
                conn.send(message)
        except (OSError, ValueError):
            logger.warning("rig %s: could not send %s", self.name, message[0])

    async def _consume(self, inbox: asyncio.Queue) -> None:
        """Messages of the worker, strictly in order: an event emitted during a call arrives before its result."""
        while True:
            message = await inbox.get()
            kind = message[0]
            try:
                if kind == "event":
                    self._apply_state(message[3])
                    if message[1] is not None:
                        await self._emit_event(message[1], message[2])
                elif kind == "spectrum":
                    await self._on_spectrum(SpectrumFrame(row=message[1], center_hz=message[2], span_hz=message[3],
                                                          generation=message[4]))
                elif kind == "audio":
                    await self._on_audio(AudioFrame(pcm16=message[1], sample_rate_hz=message[2], channels=message[3]))
                elif kind == "ret":
                    future = self._pending.pop(message[1], None)
                    if future is not None and not future.done():
                        self._resolve(future, message[2], message[3])
                elif kind == "ready":
                    self._hello = message[1]
                    self._apply_state(message[2])
                    self._ready.set()
                elif kind == "bye":
                    self._closing = True
                elif kind == "eof":
                    await self._lost()
                    return
            except Exception:  # one bad message must not end the rig
                logger.exception("rig %s: handling %s failed", self.name, kind)

    @staticmethod
    def _resolve(future: asyncio.Future, ok: bool, value) -> None:
        if ok:
            future.set_result(value)
        elif value[0] == "session":
            future.set_exception(SessionError(value[1], code=value[2], **value[3]))
        else:
            future.set_exception(RuntimeError(value[1]))

    def _apply_state(self, state: dict) -> None:
        self._snapshot = state["snapshot"]
        self._restoring = set(state["restoring"])
        self.station = state["station"]

    async def _lost(self) -> None:
        """The worker ended. Expected during shutdown; otherwise the transmitter gets its safe state from a new one."""
        conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(SessionError("the radio process ended", code="rig_down"))
        self._pending.clear()
        if self._closing:
            return
        code = await asyncio.to_thread(self._process.wait)
        tx = self._snapshot["tx"]
        was_keyed = bool(tx.get("keyed"))
        logger.error("rig %s: the radio process ended unexpectedly (exit code %s, keyed=%s)", self.name, code, was_keyed)
        device_type, connection = tx.get("device_type"), tx.get("connection")
        self._snapshot = _empty_snapshot()
        if was_keyed:
            await self._emit_event("unkeyed", {"mode": tx.get("mode")})
        await self._emit_event("error", {"message": "the radio process ended unexpectedly and is restarted",
                                         "code": "rig_crashed"})
        for direction in ("rx", "tx"):
            await self._emit_event("disconnected", {"direction": direction, "reason": "rig_crashed"})
        now = time.monotonic()
        self._restarts = [t for t in self._restarts if now - t < RESTART_WINDOW_S] + [now]
        if len(self._restarts) > MAX_RESTARTS:
            logger.error("rig %s: ended %d times, not restarted again", self.name, len(self._restarts))
            return
        self._ready.clear()
        await self._start()
        if was_keyed and device_type:
            asyncio.create_task(self._make_safe_after_crash(device_type, connection))

    async def _make_safe_after_crash(self, device_type: str, connection: str | None) -> None:
        try:
            await self._call("make_safe", device_type, connection or "")
        except Exception:
            logger.exception("rig %s: could not put %s into its safe state after the crash", self.name, device_type)

    async def _call(self, method: str, *args):
        await self.wait_ready()
        call_id = next(self._ids)
        future = self._loop.create_future()
        self._pending[call_id] = future
        self._send(("call", call_id, method, args))
        return await future

    def _cast(self, method: str, *args) -> None:
        if self._ready is not None and self._ready.is_set():
            self._send(("cast", method, args))

    # -- SessionBackend --

    async def hello_state(self) -> dict:
        return await self._call("hello_state")

    def device_types(self) -> dict:
        return self._hello.get("device_types", {"rx": [], "tx": []})

    def features(self) -> dict:
        return self._hello.get("features", {})

    def snapshot(self) -> dict:
        s = self._snapshot
        return {"tx": dict(s["tx"]), "rx": dict(s["rx"])}

    def restoring(self) -> set[str]:
        return set(self._restoring)

    def set_station(self, value: dict) -> None:
        self.station = dict(value)
        self._cast("set_station", value)

    def operator_activity(self) -> None:
        self._cast("operator_activity")

    def operator_gone(self) -> None:
        self._cast("operator_gone")

    async def scan(self, direction, device_type):
        return await self._call("scan", direction, device_type)

    async def connect(self, direction, device_type, connection):
        await self._call("connect", direction, device_type, connection)

    async def disconnect(self, direction):
        await self._call("disconnect", direction)

    async def select_mode(self, direction, mode, params):
        await self._call("select_mode", direction, mode, params)

    async def tune(self, direction, freq_hz):
        await self._call("tune", direction, freq_hz)

    async def set_view_center(self, center_hz):
        return tuple(await self._call("set_view_center", center_hz))

    async def set_gain(self, direction, name, value):
        await self._call("set_gain", direction, name, value)

    async def tx_prepare(self, on):
        await self._call("tx_prepare", on)

    async def ptt(self, on, reason="ptt_off"):
        await self._call("ptt", on, reason)

    async def estop(self):
        """Never raises (SessionBackend contract). A worker that does not answer is killed: its flowgraphs end with it,
        and the restarted one forces the safe state."""
        try:
            await asyncio.wait_for(self._call("estop"), 5)
        except Exception:
            logger.exception("rig %s: E-STOP not confirmed -- killing the radio process", self.name)
            if self._process is not None:
                self._process.kill()

    async def submit_tx_audio(self, frame):
        self._cast("submit_tx_audio", frame)

    async def jtty_preview(self, text, tone_hz):
        return await self._call("jtty_preview", text, tone_hz)

    async def jtty_clear(self):
        await self._call("jtty_clear")

    async def dmr_clear(self):
        await self._call("dmr_clear")

    async def adsl_clear(self):
        await self._call("adsl_clear")

    async def adsb_clear(self):
        await self._call("adsb_clear")

    async def aprs_clear(self):
        await self._call("aprs_clear")

    async def aprs_auto_ack(self, enabled):
        await self._call("aprs_auto_ack", enabled)

    async def meshcore_clear(self):
        await self._call("meshcore_clear")

    async def meshcore_options(self, params):
        await self._call("meshcore_options", params)

    async def meshcore_channel_set(self, name, secret):
        await self._call("meshcore_channel_set", name, secret)

    async def meshcore_channel_delete(self, name):
        await self._call("meshcore_channel_delete", name)

    async def js8_automation_request(self, action, params):
        await self._call("js8_automation_request", action, params)

    async def shutdown(self) -> None:
        if self._process is None or self._closing:
            return
        self._closing = True
        self._send(("shutdown",))
        try:
            await asyncio.wait_for(asyncio.to_thread(self._process.wait), SHUTDOWN_TIMEOUT_S)
        except TimeoutError:
            logger.error("rig %s did not stop, killing it", self.name)
            self._process.kill()
        if self._consumer is not None:
            self._consumer.cancel()
