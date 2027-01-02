"""The ESP32-S3 (13 cm) in Web-TRX: one board that can receive or transmit, never both (docs/ESP32_AIOC_PLAN.md part 1).

Receiving and transmitting are two firmwares, loaded into the chip's RAM in about 8 s. Loading is not tied to PTT: the
operator switches with `tx_prepare` (on: the receiver stops, the transmitter firmware is loaded; off: back to receive).
Until then the TX flowgraph is built for a stand-in that never touches the board, so mode, frequency and power can be
set as usual, and PTT is refused.

Loading runs as a task of its own: a request that took 8 s would keep the browser's heartbeat answers and its E-STOP
waiting behind it.

`Esp32Mixin` is the part of GnuRadioBackend that does this; it uses the backend's devices, locks and flowgraph builders.
"""
from __future__ import annotations

import asyncio
import logging
import os

from gnuradio import blocks, gr

from .session import SessionError

logger = logging.getLogger("web_trx.radio_backend")

AVAILABLE = False
try:  # pluto-tx registers its device only if the espdr package and what it needs (numpy, pyserial) are there
    from pluto_advanced_rx import devices as rx_devices
    from pluto_tx import devices as tx_devices

    if "espdr" in tx_devices.DEVICE_REGISTRY:
        from espdr import board
        from espdr import config as espdr_config
        from pluto_advanced_rx.devices.espdr import EspdrBridge, EspdrRxDevice, parse_connection
        from pluto_tx.devices.espdr import EspdrDevice

        rx_devices.DEVICE_REGISTRY.setdefault("espdr", EspdrRxDevice)
        AVAILABLE = True
except ImportError:  # pragma: no cover - an older pluto-tx checkout
    logger.info("the ESP32-S3 is not offered", exc_info=True)

PARKED_TYPE = "espdr_parked"
DEFAULT_FREQ_HZ = 2_320_200_000.0   # the 13 cm narrowband calling frequency
IDLE_SAMPLE_RATE = 80_000
KEY_LIMIT_MARGIN_S = 5.0            # the chip's own session limit comes this long after the time-out timer


if AVAILABLE:
    class _IdleSink(gr.hier_block2):
        def __init__(self):
            gr.hier_block2.__init__(self, "web_trx_idle_sink", gr.io_signature(1, 1, gr.sizeof_gr_complex),
                                    gr.io_signature(0, 0, 0))
            self.throttle = blocks.throttle(gr.sizeof_gr_complex, IDLE_SAMPLE_RATE)
            self.sink = blocks.null_sink(gr.sizeof_gr_complex)
            self.connect(self, self.throttle, self.sink)

    class ParkedEspdr(EspdrDevice):
        """The transmitter while the board is not prepared: no licence check, no firmware, no port."""

        def prepare_for_start(self):
            pass

        def build_sink(self):
            return _IdleSink()

        def set_frequency(self, freq_hz):
            self.frequency_hz = freq_hz

        def pre_key(self):
            raise RuntimeError("the ESP32-S3 is not prepared for transmitting")

        def post_unkey(self):
            pass


def register_parked() -> None:
    tx_devices.DEVICE_REGISTRY.setdefault(PARKED_TYPE, ParkedEspdr)


def _same_board(a: str | None, b: str | None) -> bool:
    """One board, unless both connection strings name different UART ports."""
    if a is None or b is None:
        return False
    first, second = parse_connection(a)[1], parse_connection(b)[1]
    return first is None or second is None or os.path.realpath(first) == os.path.realpath(second)


class Esp32Mixin:
    """Needs: rx, tx, keyed, _rx_lock, _tx_lock, _emit_event, _select_rx_mode, _teardown_rx, _close_tx, _open_tx,
    disconnect."""

    def _espdr_init(self) -> None:
        self._espdr_rx = None               # EspdrBridge while the board receives
        self._espdr_ready = False           # True while the transmitter firmware is on the board and the TX side uses it
        self._espdr_switching: str | None = None   # "rx" | "tx" while firmware is being loaded
        self._espdr_lock = asyncio.Lock()
        self._espdr_tasks: set[asyncio.Task] = set()
        self._espdr_rx_epoch = 0            # bumped to abandon a receiver that is being started
        self._espdr_tx_epoch = 0            # likewise for a transmitter being prepared (E-STOP, disconnect)

    # -- what is connected
    def _espdr_rx_selected(self) -> bool:
        return self.rx.device_type == "espdr" and self.rx.connection is not None

    def _espdr_tx_selected(self) -> bool:
        return self.tx.device_type == "espdr" and self.tx.connection is not None

    def _espdr_shared(self) -> bool:
        return self._espdr_rx_selected() and self._espdr_tx_selected() and _same_board(self.rx.connection, self.tx.connection)

    def _espdr_rx_address(self) -> str | None:
        return self._espdr_rx.address if self._espdr_rx is not None else None

    def _espdr_rx_paused(self) -> bool:
        """The receiver is connected, but the board is (going to be) the transmitter."""
        return self._espdr_shared() and (self._espdr_ready or self._espdr_switching == "tx")

    def _espdr_snapshot(self) -> dict | None:
        if not self._espdr_tx_selected():
            return None
        return {"prepared": self._espdr_ready, "switching": self._espdr_switching}

    async def _espdr_emit(self) -> None:
        await self._emit_event("espdr", {"prepared": self._espdr_ready, "switching": self._espdr_switching})

    def _espdr_spawn(self, coro) -> None:
        async def run():
            try:
                await coro
            except Exception:
                logger.exception("switching the ESP32-S3 failed")
                self._espdr_switching = None
                await self._espdr_emit()

        task = asyncio.get_running_loop().create_task(run())
        self._espdr_tasks.add(task)
        task.add_done_callback(self._espdr_tasks.discard)

    # -- receiving
    async def _espdr_start_rx(self) -> None:
        async with self._espdr_lock:
            await self._espdr_start_rx_locked()

    async def _espdr_start_rx_locked(self) -> None:
        if not self._espdr_rx_selected() or self._espdr_rx is not None or (self._espdr_shared() and self._espdr_ready):
            return
        epoch = self._espdr_rx_epoch
        bridge = EspdrBridge(self.rx.connection)
        self._espdr_switching = "rx"
        await self._espdr_emit()
        try:
            await asyncio.to_thread(bridge.start)
        except Exception as e:  # noqa: BLE001 - espdr.board.BoardError says what to do
            await asyncio.to_thread(bridge.stop)
            self._espdr_switching = None
            await self._espdr_emit()
            if epoch == self._espdr_rx_epoch:
                await self._espdr_failed("rx", e)
                await self.disconnect("rx")
                await self._emit_event("disconnected", {"direction": "rx"})
            return
        if epoch != self._espdr_rx_epoch:  # disconnected while the firmware was loading
            await asyncio.to_thread(bridge.stop)
            self._espdr_switching = None
            await self._espdr_emit()
            return
        self._espdr_rx = bridge
        if self.rx.mode:
            try:
                await self._select_rx_mode(self.rx.mode, self.rx.mode_params)
                await self._emit_event("mode", {"direction": "rx", "mode": self.rx.mode, "params": self.rx.mode_params})
            except SessionError as e:
                await self._emit_event("error", {"message": str(e), "direction": "rx", "code": e.code})
        self._espdr_switching = None
        await self._espdr_emit()

    async def _espdr_stop_rx(self) -> None:
        """The receiver flowgraph is gone already: end its server and free the board."""
        bridge, self._espdr_rx = self._espdr_rx, None
        if bridge is not None:
            await asyncio.to_thread(bridge.stop)

    async def _espdr_failed(self, direction: str, error: Exception) -> None:
        logger.error("ESP32-S3: loading the firmware for %s failed: %s", direction, error)
        await self._emit_event("error", {"message": f"{direction}: ESP32-S3: {error}", "direction": direction,
                                         "code": "espdr_load_failed", "params": {"detail": str(error)}})

    # -- transmitting
    async def tx_prepare(self, on: bool) -> None:
        """Loads the transmitter firmware (the receiver on the same board stops), or gives the board back. Returns at
        once; 'espdr' events report the progress."""
        if not self._espdr_tx_selected():
            raise SessionError("tx: the ESP32-S3 is not connected", code="not_connected", direction="tx")
        if self.keyed:
            raise SessionError("tx: not while transmitting", code="keyed")
        if self._espdr_switching is not None:
            raise SessionError("tx: the ESP32-S3 is loading its firmware", code="espdr_busy")
        if on == self._espdr_ready:
            await self._espdr_emit()
            return
        if on and not espdr_config.licence_accepted():
            raise SessionError("tx: the notice of the ESP32 transmitter has not been confirmed on this server; run "
                               "'python3 -m espdr.cli_tx -f 2345 --test-tone 1000 --dry-run --accept-licence' there once "
                               "(it sends nothing)", code="espdr_licence")
        self._espdr_switching = "tx" if on else "rx"  # at once: PTT is refused from here on
        self._espdr_spawn(self._espdr_prepare(self._espdr_tx_epoch) if on else self._espdr_release())

    async def _espdr_prepare(self, epoch: int) -> None:
        """`epoch`: _espdr_tx_epoch when the operator asked; an E-STOP or a disconnect since then ends it."""
        async with self._espdr_lock:
            self._espdr_switching = "tx"
            await self._espdr_emit()
            if self._espdr_shared():
                self._espdr_rx_epoch += 1
                async with self._rx_lock:
                    await self._teardown_rx()
                await self._espdr_stop_rx()
                await self._emit_event("rx_paused", {"paused": True})
            error = None
            try:
                native, bridge = parse_connection(self.tx.connection)
                await asyncio.to_thread(board.ensure, board.TX, port=native, bridge=bridge, load="auto",
                                        log=logger.info, need=board.CTL_BUILD_TX_IQ)
                if epoch == self._espdr_tx_epoch and self._espdr_tx_selected():
                    async with self._tx_lock:
                        secondary = await self._close_tx()
                        self._espdr_ready = True
                        try:
                            await self._open_tx(False, secondary)
                        except Exception:
                            self._espdr_ready = False
                            await self._open_tx(False, secondary)  # the stand-in again
                            raise
            except Exception as e:  # noqa: BLE001 - reported below; the receiver comes back either way
                error = e
            if error is not None:
                await self._espdr_failed("tx", error)
            if not self._espdr_ready:
                await self._espdr_receive_locked()
            self._espdr_switching = None
            await self._espdr_emit()

    async def _espdr_release(self) -> None:
        async with self._espdr_lock:
            self._espdr_switching = "rx"
            await self._espdr_emit()
            async with self._tx_lock:
                secondary = await self._close_tx()
                self._espdr_ready = False
                await self._open_tx(False, secondary)
            await self._espdr_receive_locked()
            self._espdr_switching = None
            await self._espdr_emit()

    async def _espdr_receive_locked(self) -> None:
        """The board is free of the transmitter: let the receiver have it, if it is the receiver's too."""
        if self._espdr_rx_selected():
            await self._espdr_start_rx_locked()
            await self._emit_event("rx_paused", {"paused": False})

    async def _espdr_after_estop(self) -> None:
        async with self._espdr_lock:
            if not self._espdr_ready:
                await self._espdr_receive_locked()
                self._espdr_switching = None
                await self._espdr_emit()

    def _espdr_estop(self) -> None:
        """Called by E-STOP, which has closed the TX flowgraph itself. Never waits."""
        self._espdr_tx_epoch += 1
        if self._espdr_ready or self._espdr_switching == "tx":
            self._espdr_ready = False
            self._espdr_spawn(self._espdr_after_estop())

    # -- connections
    async def _espdr_disconnected(self, direction: str) -> None:
        """Called after a direction that used the board let go of its flowgraph."""
        if direction == "rx":
            self._espdr_rx_epoch += 1
            await self._espdr_stop_rx()
            if self._espdr_switching == "rx":
                self._espdr_switching = None
                await self._espdr_emit()
            return
        self._espdr_tx_epoch += 1
        if self._espdr_ready:
            self._espdr_ready = False
            await self._espdr_emit()
            if self._espdr_rx_selected():
                self._espdr_spawn(self._espdr_after_estop())

    async def _check_espdr(self) -> None:
        """A board that was unplugged: say so and let go of it."""
        gone = []
        if self._espdr_rx is not None:
            reason = self._espdr_rx.lost()
            if reason is not None:
                gone.append(("rx", reason))
        if self._espdr_ready and self.tx.tb is not None:
            native = getattr(self.tx.tb.device, "_native", None)
            if native and not os.path.exists(native):
                gone.append(("tx", f"{native} is gone"))
        for direction, reason in gone:
            logger.error("%s: ESP32-S3 lost: %s", direction, reason)
            await self._emit_event("error", {"message": f"{direction}: ESP32-S3 disconnected ({reason})",
                                             "code": "adapter_lost", "direction": direction})
            if direction == "tx":
                self.keyed = False
            await self.disconnect(direction)
            await self._emit_event("disconnected", {"direction": direction, "reason": "device_lost"})

    async def _espdr_shutdown(self) -> None:
        self._espdr_rx_epoch += 1
        self._espdr_tx_epoch += 1
        for task in list(self._espdr_tasks):
            task.cancel()
        await self._espdr_stop_rx()
        self._espdr_ready = False
        self._espdr_switching = None
