"""Serial DTR/RTS PTT control for an AIOC (All-In-One-Cable) adapter, shared by
AiocDevice (pluto_tx/devices/aioc.py) and the standalone tx-stdin.py script -- one
implementation, so the PTT sequencing can't drift between the two callers.

HARDWARE DETAIL (confirmed by testing on real AIOC + Quansheng UV-K5 hardware): the
AIOC's legacy serial PTT scheme asserts PTT only when DTR=1 AND RTS=0 AT THE SAME
TIME -- DTR alone is not enough.

The serial connection must stay open for as long as PTT might be needed: closing the
port makes the USB CDC-ACM stack drop DTR/RTS immediately, un-keying PTT right away.
Callers open one AiocPtt per session (not one per transmission) and keep it open --
see AiocDevice.prepare_for_start()/tx-stdin.py's main() for the two call sites.

Fail-safe rules:
- The port is opened with both lines already set to "released". pyserial's default
  (DTR=1, RTS=1) followed by clearing RTS alone would key the radio for a moment.
- HUPCL is set, so the kernel drops DTR/RTS when the file descriptor goes away --
  also when the process is killed and never gets to run any code.
- After close() nothing can key any more: a key() that was already on its way (E-STOP
  while another thread was keying) is refused instead of re-keying the radio.
- max_key_s, if set, releases PTT from a timer thread of its own after that time,
  whatever the rest of the program is doing.
"""
import logging
import threading
import time

import serial

try:
    import termios
except ImportError:  # not on Windows
    termios = None

logger = logging.getLogger(__name__)


def _open_released(port: str):
    """An open serial.Serial with DTR=0 and RTS=0 from the first moment pyserial sets them."""
    ser = serial.Serial()
    ser.port = port
    ser.dtr = False
    ser.rts = False
    ser.open()
    _set_hupcl(ser)
    return ser


def _set_hupcl(ser) -> None:
    """Hang up on close (the cdc-acm default, but `stty -hupcl` could have cleared it)."""
    if termios is None:
        return
    try:
        fd = ser.fileno()
        attrs = termios.tcgetattr(fd)
        if not attrs[2] & termios.HUPCL:
            attrs[2] |= termios.HUPCL
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except (AttributeError, OSError, ValueError, termios.error):
        logger.warning("could not set HUPCL on the AIOC serial port", exc_info=True)


def release(port: str) -> None:
    """Opens the port released and closes it again: a probe that cannot key, and the way to make sure an AIOC no
    process holds any more is not keying."""
    _open_released(port).close()


class AiocPtt:
    """Wraps one open serial.Serial to the AIOC's PTT interface.

    key()/unkey() each block briefly (lead-in/tail-out settle time) -- the same
    "may block briefly" contract TxDevice.pre_key()/post_unkey() already document
    (see devices/base.py; PlutoDevice's LO-relock sleep is the existing precedent).
    force_release() is the immediate, never-raising counterpart for a
    safety-critical path (E-STOP/signal handler) that cannot wait out a tail."""

    def __init__(self, port: str, lead_in_s: float = 0.3, tail_out_s: float = 0.2, max_key_s: float = None):
        self.port = port
        self.lead_in_s = lead_in_s
        self.tail_out_s = tail_out_s
        self.max_key_s = max_key_s
        self.keyed = False
        self.released_at = float("-inf")  # time.monotonic() of the last release
        self.limit_hits = 0  # how often max_key_s had to release
        self._closed = False
        self._lock = threading.RLock()  # reentrant: a signal handler may release while key() holds it
        self._timer = None
        self._ser = _open_released(port)

    def key(self, on_keyed=None):
        """Asserts PTT, then holds it for lead_in_s before returning so the
        transmitter can settle before modulation begins. `on_keyed`, if given, runs
        right after DTR is set but before the settle sleep -- lets a caller log/act
        at the exact moment PTT actually went active, not after the whole delay."""
        with self._lock:
            if self._closed:
                raise OSError(f"AIOC PTT port {self.port} is closed")
            self.keyed = True  # before the line: a failure below counts as keyed until released
            try:
                self._ser.rts = False
                self._ser.dtr = True
            except Exception:
                self.force_release()
                raise
            self._start_limit()
        if on_keyed is not None:
            on_keyed()
        time.sleep(self.lead_in_s)

    def unkey(self):
        """Holds PTT for tail_out_s (so the last bit of already-buffered audio isn't
        clipped), then releases it. Not the safety-net path -- see force_release()."""
        time.sleep(self.tail_out_s)
        self.force_release()

    def force_release(self):
        """Immediate PTT release. Idempotent and never raises on purpose: called
        from both the normal shutdown path (via unkey()) and a signal/E-STOP
        handler, so it must be safe to run at any time, including twice in a row."""
        locked = self._lock.acquire(timeout=0.5)  # release even if another thread hangs in the port
        try:
            self._cancel_limit()
            try:
                self._ser.dtr = False
            except Exception:
                # The line cannot be set (adapter gone or stuck): closing the port makes the kernel drop it.
                logger.warning("AIOC: releasing PTT failed, closing %s", self.port, exc_info=True)
                self._closed = True
                try:
                    self._ser.close()
                except Exception:
                    logger.warning("AIOC: closing %s failed", self.port, exc_info=True)
            if self.keyed:
                self.keyed = False
                self.released_at = time.monotonic()
        finally:
            if locked:
                self._lock.release()

    def alive(self) -> bool:
        """False once the port is closed or the adapter is gone (reading a modem line fails then)."""
        if self._closed:
            return False
        try:
            self._ser.cts  # noqa: B018 -- an ioctl on the device
        except Exception:
            return False
        return True

    def close(self):
        self.force_release()
        with self._lock:
            self._closed = True
            try:
                self._ser.close()
            except Exception:
                pass

    def _start_limit(self):
        self._cancel_limit()
        if self.max_key_s:
            self._timer = threading.Timer(self.max_key_s, self._limit_hit)
            self._timer.daemon = True
            self._timer.start()

    def _cancel_limit(self):
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    def _limit_hit(self):
        if self.keyed:
            logger.warning("AIOC: PTT held longer than %g s, released", self.max_key_s)
            self.limit_hits += 1
            self.force_release()
