"""One HackRF as receiver and transmitter: only one of the two can have it open.

While receiving, the TX flowgraph is built for a stand-in that never touches the hardware, so modes, parameters and
power can be set as usual. The backend swaps in the real device for a transmission and gives it back to the receiver
afterwards.
"""

from __future__ import annotations

from gnuradio import blocks, gr
from pluto_tx import devices as tx_devices
from pluto_tx.devices.hackrf import HackRFDevice

PARKED_TYPE = "hackrf_parked"
IDLE_SAMPLE_RATE = 48_000  # nothing listens: keep the idle chain cheap instead of running it at the radio's rate


class _IdleSink(gr.hier_block2):
    def __init__(self):
        gr.hier_block2.__init__(self, "web_trx_idle_sink", gr.io_signature(1, 1, gr.sizeof_gr_complex),
                                gr.io_signature(0, 0, 0))
        self.throttle = blocks.throttle(gr.sizeof_gr_complex, IDLE_SAMPLE_RATE)
        self.sink = blocks.null_sink(gr.sizeof_gr_complex)
        self.connect(self, self.throttle, self.sink)


class ParkedHackRF(HackRFDevice):
    def build_sink(self):
        return _IdleSink()  # self._sink stays None: force_safe_state() and friends have nothing to do

    def set_frequency(self, freq_hz):
        self.frequency_hz = freq_hz

    def set_power(self, stage_name, value):
        pass

    def post_unkey(self):
        pass


def register() -> None:
    tx_devices.DEVICE_REGISTRY.setdefault(PARKED_TYPE, ParkedHackRF)


def same_hackrf(rx_type: str, rx_connection: str | None, tx_type: str, tx_connection: str | None) -> bool:
    """An empty serial means "the only one attached", which may well be the other side's."""
    if not (rx_type == "hackrf" == tx_type) or rx_connection is None or tx_connection is None:
        return False
    return not rx_connection or not tx_connection or rx_connection == tx_connection
