"""The ESP32-S3 as a receiver on 13 cm, for Web-TRX.

The chip runs espdr's receiver firmware, and espdr.rtltcp.Bridge (the library behind `espdr-rx`) makes an rtl_tcp server
of it. `EspdrBridge` runs that server inside this process on a free local port, `EspdrRxDevice` is the client: the
rtl_tcp source the RTL-SDR device already uses, with the ESP32-S3's limits.

The board is narrow: 250 kS/s from the radio, of which +-100 kHz are usable; the server interpolates that to the rate
the client asks for. `usable_bandwidth_hz` says how much of the spectrum is worth showing.

Loading the firmware takes about 8 s and needs both USB ports of the board (the UART port loads into RAM, the firmware
then talks on the native one). Nothing is written to the flash.

Connection string as for transmitting (pluto_tx/devices/espdr.py): "" (find the board) or "NATIVE_PORT,BRIDGE_PORT"."""
import logging
import os
import socket
import threading

from espdr import board, nb, rtltcp

from .base import GainStage
from .rtlsdr import RtlSdrDevice

log = logging.getLogger(__name__)

SAMPLE_RATE_HZ = 1_024_000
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
    """One board receiving: its receiver firmware and the rtl_tcp server for it. start() and stop() block."""

    def __init__(self, connection):
        self._native_hint, self._bridge_port = parse_connection(connection)
        self._lock = threading.Lock()
        self._stopped = False
        self._server = None
        self._thread = None
        self._link = None
        self._native = None
        self.address = None          # "127.0.0.1:PORT" once started

    def start(self):
        """Loads the receiver firmware if another one runs (raises espdr.board.BoardError) and starts the server."""
        native = board.ensure(board.RX, port=self._native_hint, bridge=self._bridge_port, load="auto", log=log.info)
        with self._lock:
            if self._stopped:          # disconnected while the firmware was loading
                return
            self._native = native
            self._server = rtltcp.Bridge(self._open_link, ("127.0.0.1", 0), ppm=0.0, gain=START_GAIN)
            self.address = f"127.0.0.1:{self._server.address[1]}"
            self._thread = threading.Thread(target=self._server.run, name="espdr-rx", daemon=True)
            self._thread.start()

    def _open_link(self):
        link = nb.open_link(board.find_native(self._native_hint) or self._native)   # the name can change if the board resets
        nb.check_firmware(link)
        self._link = link
        return link

    def lost(self):
        """The reason why the board is gone, or None."""
        thread = self._thread
        if thread is None:
            return None
        if not thread.is_alive():
            return "the receiver server ended"
        if not os.path.exists(self._native):
            return f"{self._native} is gone"
        return None

    def stop(self):
        """Ends the server and closes the board's port. Safe to call more than once and while start() runs."""
        with self._lock:
            self._stopped = True
            server, thread, self._server, self._thread = self._server, self._thread, None, None
            self.address = None
        if server is None:
            return
        server.quit = True
        session = server.session
        if session is not None:
            session.close()
        try:
            server.srv.shutdown(socket.SHUT_RDWR)   # close() alone leaves it listening while the server waits in accept()
        except OSError:
            pass
        server.srv.close()
        thread.join(5.0)
        link, self._link = self._link, None
        if link is not None:
            try:
                link.ser.close()
            except Exception:          # noqa: BLE001 - the board may be unplugged
                pass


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
