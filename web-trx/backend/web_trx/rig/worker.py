"""Worker process of one rig: `python -m web_trx.rig.worker <fd>`, started by rig/proxy.py.

Messages over the pipe (pickled tuples; both ends are our own code):
  server -> worker: ("init", config), ("call", id, method, args), ("cast", method, args), ("shutdown",)
  worker -> server: ("ready", hello_state, state), ("ret", id, ok, value), ("event", name, fields, state),
                    ("spectrum", row, center_hz, span_hz, generation), ("audio", pcm16, rate, channels), ("bye",)
`state` is the backend's snapshot, so the server side can answer snapshot() without a round trip.

The worker never leaves a transmitter on by itself: when the pipe closes (server gone) or SIGTERM arrives (systemd
stops the whole control group), it runs the backend's shutdown() before it exits.
"""
from __future__ import annotations

import asyncio
import collections
import inspect
import logging
import os
import signal
import sys
import threading
from multiprocessing.connection import Connection

logger = logging.getLogger("web_trx.rig.worker")

SPECTRUM_BACKLOG = 20   # rows kept while the server is slow; older ones are dropped
AUDIO_BACKLOG = 100     # chunks (2 s)
CALLS = ("scan", "connect", "disconnect", "select_mode", "tune", "set_gain", "ptt", "estop", "shutdown",
         "adsl_clear", "adsb_clear", "aprs_clear", "aprs_auto_ack", "meshcore_clear", "meshcore_options",
         "meshcore_channel_set", "meshcore_channel_delete", "jtty_clear", "jtty_preview", "dmr_clear", "set_view_center", "js8_automation_request",
         "hello_state", "make_safe", "tx_prepare")
CASTS = ("set_station", "operator_activity", "operator_gone", "submit_tx_audio")


class Sender:
    """Writes to the pipe from its own thread: a server that reads slowly must not stall the event loop or a GNU Radio
    thread. Control messages are never dropped and keep their order; spectrum rows and audio are bounded."""

    def __init__(self, conn: Connection):
        self._conn = conn
        self._control: collections.deque = collections.deque()
        self._audio: collections.deque = collections.deque(maxlen=AUDIO_BACKLOG)
        self._spectrum: collections.deque = collections.deque(maxlen=SPECTRUM_BACKLOG)
        self._wake = threading.Condition()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="rig-sender", daemon=True)
        self._thread.start()

    def control(self, message: tuple) -> None:
        with self._wake:
            self._control.append(message)
            self._wake.notify()

    def audio(self, message: tuple) -> None:
        with self._wake:
            self._audio.append(message)
            self._wake.notify()

    def spectrum(self, message: tuple) -> None:
        with self._wake:
            self._spectrum.append(message)
            self._wake.notify()

    def _run(self) -> None:
        while True:
            with self._wake:
                while not (self._control or self._audio or self._spectrum or self._closed):
                    self._wake.wait()
                if self._control:
                    message = self._control.popleft()
                elif self._audio:
                    message = self._audio.popleft()
                elif self._spectrum:
                    message = self._spectrum.popleft()
                else:
                    return
            try:
                self._conn.send(message)
            except (OSError, ValueError, BrokenPipeError):
                return
            except Exception:  # an unpicklable value must not end the sender
                logger.exception("could not send %s to the server", message[0])

    def close(self) -> None:
        with self._wake:
            self._closed = True
            self._wake.notify()
        self._thread.join(timeout=5)


def build_backend(kind: str):
    if kind == "sim":
        from ..sim_backend import SimBackend

        return SimBackend()
    if kind == "gnuradio":
        from ..radio_backend import GnuRadioBackend

        return GnuRadioBackend()
    raise ValueError(f"unknown rig backend '{kind}'")


class Worker:
    def __init__(self, conn: Connection):
        self.conn = conn
        self.sender = Sender(conn)
        self.backend = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.done: asyncio.Future | None = None
        self.tasks: set[asyncio.Task] = set()

    def state(self) -> dict:
        restoring = getattr(self.backend, "restoring", None)
        return {"snapshot": self.backend.snapshot(), "restoring": sorted(restoring()) if restoring else [],
                "station": dict(self.backend.station)}

    async def emit(self, name: str, fields: dict) -> None:
        self.sender.control(("event", name, fields, self.state()))

    async def on_spectrum(self, frame) -> None:
        self.sender.spectrum(("spectrum", frame.row, frame.center_hz, frame.span_hz, frame.generation))

    async def on_audio(self, frame) -> None:
        self.sender.audio(("audio", frame.pcm16, frame.sample_rate_hz, frame.channels))

    async def run(self, kind: str) -> None:
        self.loop = asyncio.get_running_loop()
        self.done = self.loop.create_future()
        self.backend = build_backend(kind)
        self.backend.bind(self.emit, self.on_spectrum, self.on_audio)
        start = getattr(self.backend, "start_background_tasks", None)
        if start is not None:
            start()
        for signum in (signal.SIGTERM, signal.SIGHUP):
            self.loop.add_signal_handler(signum, self.stop, signum.name)
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches the whole process group; the server decides
        self.sender.control(("ready", await self.backend.hello_state(), self.state()))
        threading.Thread(target=self._read, name="rig-reader", daemon=True).start()
        reason = await self.done
        logger.info("rig stopping (%s)", reason)
        for task in list(self.tasks):
            task.cancel()
        try:
            await asyncio.wait_for(self.backend.shutdown(), 15)
        except Exception:
            logger.exception("backend shutdown failed")
        self.sender.control(("bye",))
        self.sender.close()

    def stop(self, reason: str) -> None:
        if not self.done.done():
            self.done.set_result(reason)

    def _read(self) -> None:
        while True:
            try:
                message = self.conn.recv()
            except (EOFError, OSError):
                self.loop.call_soon_threadsafe(self.stop, "server gone")
                return
            self.loop.call_soon_threadsafe(self.handle, message)

    def handle(self, message: tuple) -> None:
        kind = message[0]
        if kind == "shutdown":
            self.stop("server shutdown")
        elif kind == "call":
            self._spawn(self.call(*message[1:]))
        elif kind == "cast":
            method, args = message[1], message[2]
            if method not in CASTS:
                return
            try:
                result = getattr(self.backend, method)(*args)
            except Exception:
                logger.exception("%s failed", method)
                return
            if inspect.isawaitable(result):
                self._spawn(result)

    def _spawn(self, coroutine) -> None:
        task = self.loop.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self._spawned)

    def _spawned(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("rig task failed", exc_info=task.exception())

    async def call(self, call_id: int, method: str, args: tuple) -> None:
        """One request. Calls run concurrently, so an E-STOP is never queued behind a slow connect."""
        from ..session import SessionError

        try:
            if method not in CALLS:
                raise ValueError(f"unknown rig call '{method}'")
            value = await getattr(self.backend, method)(*args)
            ok = True
        except SessionError as e:
            ok, value = False, ("session", str(e), e.code, e.params)
        except Exception as e:
            logger.exception("rig call %s failed", method)
            ok, value = False, ("internal", str(e), None, {})
        self.sender.control(("event", None, {}, self.state()))  # the snapshot first: the caller reads it right away
        self.sender.control(("ret", call_id, ok, value))


def main(argv: list[str]) -> int:
    logging.basicConfig(level=os.environ.get("WEB_TRX_LOG_LEVEL", "WARNING"),
                        format="%(levelname)s:     %(name)s: %(message)s", stream=sys.stderr)
    conn = Connection(int(argv[1]))
    kind = conn.recv()
    assert kind[0] == "init"
    asyncio.run(Worker(conn).run(kind[1]["backend"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
