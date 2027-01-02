"""The ESP32-S3 as a receiver on 13 cm, for Web-TRX.

The chip runs espdr's receiver firmware, and espdr.rtltcp.Bridge (the library behind `espdr-rx`) makes an rtl_tcp server
of it. `EspdrBridge` runs that server in a process of its own on a free local port, `EspdrRxDevice` is the client: the
rtl_tcp source the RTL-SDR device already uses, with the ESP32-S3's limits.

The board is narrow: 250 kS/s from the radio, of which +-100 kHz are usable; the server interpolates that to the rate
the client asks for. `usable_bandwidth_hz` says how much of the spectrum is worth showing.

Loading the firmware takes about 8 s and needs both USB ports of the board (the UART port loads into RAM, the firmware
then talks on the native one). Nothing is written to the flash.

Connection string as for transmitting (pluto_tx/devices/espdr.py): "" (find the board) or "NATIVE_PORT,BRIDGE_PORT"."""
import logging
import os
import subprocess
import sys
import threading

from espdr import board, rtltcp

from .base import GainStage
from .rtlsdr import RtlSdrDevice

log = logging.getLogger(__name__)

_TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # where espdr/ is
SAMPLE_RATE_HZ = 1_000_000          # four times the radio's rate: the server's cheapest interpolation
USABLE_BANDWIDTH_HZ = 200_000
START_GAIN = 60                    # espdr-rx's default: the chip's gain selector, 0..127
DEFAULT_GAIN = 30.0                # of the 0..49.6 that rtl_tcp has, which the server maps to the selector 30..80
NARROW_MODES = frozenset({"fm", "ssb", "lsb", "m17", "rade", "dmr", "dstar", "c4fm", "pocsag", "rtty", "psk31", "ft8", "js8",
                          "jtty"})  # not APRS: it would tune itself to 144.8 MHz


def parse_connection(connection):
    """"" -> (None, None); "NATIVE" -> (NATIVE, None); "NATIVE,BRIDGE" or ",BRIDGE" -> (NATIVE or None, BRIDGE)."""
    native, _, bridge = (connection or "").strip().partition(",")
    return native.strip() or None, bridge.strip() or None


class EspdrBridge:
    """One board receiving: its receiver firmware and the server for it (pluto_advanced_rx/espdr_server.py, a process of
    its own). start() and stop() block."""

    extra_args = ()              # the tests: ("--sim", HZ)

    def __init__(self, connection):
        self._native_hint, self._bridge_port = parse_connection(connection)
        self._lock = threading.Lock()
        self._stopped = False
        self._process = None
        self._native = None
        self.address = None          # "127.0.0.1:PORT" once started

    def start(self):
        """Loads the receiver firmware if another one runs (raises espdr.board.BoardError) and starts the server."""
        native = board.ensure(board.RX, port=self._native_hint, bridge=self._bridge_port, load="auto", log=log.info)
        command = [sys.executable, "-u", "-m", "pluto_advanced_rx.espdr_server", "--native", self._native_hint or "",
                   "--found", native or "", "--gain", str(START_GAIN), *self.extra_args]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in [_TOP, os.environ.get("PYTHONPATH")] if p))
        with self._lock:
            if self._stopped:          # disconnected while the firmware was loading
                return
            self._native = native
            self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True)
        word, _, address = self._process.stdout.readline().strip().partition(" ") if self._process else ("", "", "")
        if word != "ADDRESS" and not self._stopped:
            self.stop()
            raise board.BoardError("the ESP32 receiver server did not start (see the log)")
        self.address = address or None

    def lost(self):
        """The reason why the board is gone, or None."""
        process = self._process
        if process is None:
            return None
        if process.poll() is not None:
            return f"the receiver server ended (exit code {process.returncode})"
        if self._native and not os.path.exists(self._native):
            return f"{self._native} is gone"
        return None

    def stop(self):
        """Ends the server, which closes the board's port. Safe to call more than once and while start() runs."""
        with self._lock:
            self._stopped = True
            process, self._process = self._process, None
            self.address = None
        if process is None:
            return
        try:
            process.stdin.close()      # its sign to stop
            process.wait(6.0)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        process.stdout.close()


class EspdrRxDevice(RtlSdrDevice):
    """`connection` is the address of the EspdrBridge's rtl_tcp server."""

    device_type = "espdr"
    display_name = "ESP32-S3 (13 cm)"
    connection_kind = "serial"
    frequency_range_hz = (rtltcp.LO_MIN, rtltcp.LO_MAX)
    sample_rate_hz_choices = (SAMPLE_RATE_HZ,)
    default_sample_rate_hz = SAMPLE_RATE_HZ
    usable_bandwidth_hz = USABLE_BANDWIDTH_HZ
    supported_rx_modes = NARROW_MODES
    # The server is on this machine. Web-TRX takes the samples as fast as they come (no sound card here), and a jitter
    # buffer then only turns the stream into bursts: it runs empty at once and fills up again, for seconds.
    tcp_jitter_buffer = False
    # The chip's gain steps are not calibrated: no unit.
    gain_stages = (GainStage(name="TUNER", label="Gain", kind="continuous_db", min_value=0.0, max_value=49.6, step=0.0,
                             unit="", default_value=DEFAULT_GAIN, controls_agc=False),)
    supports_agc_mode = False
    agc_modes = ()
    default_gain_mode = None
    supports_direct_sampling = False
    direct_sampling_range_hz = None

    def __init__(self, connection, frequency_hz, sample_rate_hz, bandwidth_hz, buffer_size=None):
        super().__init__(connection, frequency_hz, sample_rate_hz, bandwidth_hz, buffer_size)
        if self._tcp is None:
            raise ValueError(f"the ESP32 receiver needs the address of its rtl_tcp server, not {connection!r}")

    def build_source(self):
        source = super().build_source()
        source.set_gain(DEFAULT_GAIN)
        return source

    def set_gain_mode(self, mode):
        pass                           # the chip has manual gain only

    @staticmethod
    def probe_with_timeout(connection, timeout_s=5.0):
        """Is there a board at all? The firmware is loaded later; opens nothing."""
        try:
            native, bridge = parse_connection(connection)
            if native and not bridge and not os.path.exists(native):
                return RuntimeError(f"{native} does not exist")
            if not board.native_ports() + board.bridge_ports():
                return RuntimeError("no ESP32-S3 board found (its USB ports are missing)")
            return None
        except Exception as e:         # noqa: BLE001
            return e

    @staticmethod
    def scan_devices_with_timeout(timeout_s=5.0):
        from pluto_tx.devices.espdr import EspdrDevice

        return EspdrDevice.scan_devices_with_timeout(timeout_s)
