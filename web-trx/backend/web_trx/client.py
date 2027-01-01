"""One connected browser: its outbound queue, data level and what it currently shows.

Everything is sent by one task per browser, so a slow connection only delays that browser. Priority under congestion
(UX concept section 11): control messages (events), then audio, then waterfall rows; old audio and rows are dropped
instead of queueing up.
"""
from __future__ import annotations

import asyncio
import collections
import itertools
import logging
import time

from . import profiles

logger = logging.getLogger("web_trx.client")

AUDIO_BACKLOG = 50          # fallback audio chunks kept for a slow browser (1 s)
SPECTRUM_BACKLOG = 3        # waterfall rows per receiver
CONTROL_BACKLOG = 4000      # events; beyond this the browser is gone for all practical purposes

_ids = itertools.count(1)


class Client:
    def __init__(self, ws):
        self.id = next(_ids)
        self.ws = ws
        self.level = profiles.DEFAULT_LEVEL
        self.view_spectrum = {1, 2}
        self.view_audio = {1, 2}
        self.last_ack = time.monotonic()
        self.told_other = False    # last "tx_owner" state sent: another browser holds the transmitter
        self.rtc = None            # rtc.Peer
        self.dead = False
        self._control: collections.deque = collections.deque()
        self._audio: collections.deque = collections.deque(maxlen=AUDIO_BACKLOG)
        self._spectrum: dict[int, collections.deque] = {}
        self._row_credit: dict[int, float] = {}
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self.dead = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    @property
    def profile(self) -> profiles.Level:
        return profiles.LEVELS[self.level]

    def send_json(self, payload: dict) -> None:
        if len(self._control) >= CONTROL_BACKLOG:
            self.dead = True
            return
        self._control.append(payload)
        self._wake.set()

    def send_audio(self, frame: bytes) -> None:
        self._audio.append(frame)
        self._wake.set()

    def send_spectrum(self, rx: int, frame: bytes) -> None:
        self._spectrum.setdefault(rx, collections.deque(maxlen=SPECTRUM_BACKLOG)).append(frame)
        self._wake.set()

    def wants_row(self, rx: int, source_rows_s: float) -> bool:
        """Thins the waterfall to the level's row rate."""
        level = self.profile
        if level.spectrum_bins == 0 or rx not in self.view_spectrum:
            return False
        credit = self._row_credit.get(rx, 1.0) + min(1.0, level.spectrum_rows_s / max(source_rows_s, 1.0))
        if credit >= 1.0:
            self._row_credit[rx] = min(credit - 1.0, 1.0)
            return True
        self._row_credit[rx] = credit
        return False

    def _next(self):
        if self._control:
            return self._control.popleft()
        if self._audio:
            return self._audio.popleft()
        for queue in self._spectrum.values():
            if queue:
                return queue.popleft()
        return None

    async def _run(self) -> None:
        while not self.dead:
            await self._wake.wait()
            self._wake.clear()
            while (item := self._next()) is not None:
                try:
                    if isinstance(item, dict):
                        await self.ws.send_json(item)
                    else:
                        await self.ws.send_bytes(item)
                except Exception:  # noqa: BLE001 -- a dead browser must not break anything
                    self.dead = True
                    return
