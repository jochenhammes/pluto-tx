"""AIOC receive: the radio's finished audio, through the AIOC's USB sound card.

Not in DEVICE_REGISTRY on purpose: AdvancedRxFlowgraph would run this audio through its demodulators. It is used
with audio_passthrough.AudioPassthroughFlowgraph (Web-TRX); the receiver app can still open the AIOC as a plain
"Audio Input". The connection is the same "<serial>|<ALSA device>" string the transmit side uses; only the ALSA part
matters here -- receiving never opens the serial port.
"""
from pluto_tx import audio_devices
from pluto_tx.devices.aioc import AiocDevice as AiocTxDevice
from pluto_tx.devices.aioc import _parse_connection, card_present

from .audio import AudioDevice, _AudioToComplexSource


class AiocRxDevice(AudioDevice):
    device_type = "aioc"
    display_name = "AIOC"
    connection_kind = "aioc"
    DEFAULT_CONNECTION = AiocTxDevice.DEFAULT_CONNECTION
    audio_tuning_range_hz = None
    supported_rx_modes = frozenset({"fm"})  # the radio demodulates; FM voice is what is offered

    _watch_card = False

    def build_source(self):
        self._watch_card = card_present(self.alsa_device)
        # The ALSA part of the connection is the sound card AudioDevice reads.
        return _AudioToComplexSource(self.sample_rate_hz, self.alsa_device)

    @property
    def alsa_device(self) -> str:
        return _parse_connection(self.connection)[1]

    def lost(self):
        """Why the adapter cannot be used any more, or None."""
        if self._watch_card and not card_present(self.alsa_device):
            return f"sound card {self.alsa_device} is gone"
        return None

    @staticmethod
    def probe_with_timeout(connection, timeout_s=5.0):
        return audio_devices.probe_device("input", _parse_connection(connection)[1])

    @staticmethod
    def scan_devices_with_timeout(timeout_s=5.0):
        return AiocTxDevice.scan_devices_with_timeout(timeout_s)
