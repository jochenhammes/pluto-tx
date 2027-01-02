"""The AIOC in Web-TRX (docs/ESP32_AIOC_PLAN.md stages 2.1-2.3): FM voice from and to a handheld radio.

No adapter is involved: the serial port and the sound card are fakes, the flowgraphs are the real ones. The fake
serial port records the DTR/RTS lines -- an AIOC keys exactly on DTR=1 and RTS=0.
"""
import asyncio
import time
from typing import ClassVar

import numpy as np
import pytest

pytest.importorskip("gnuradio")
try:
    from web_trx import radio_backend
except RuntimeError as e:  # no pluto-tx checkout, see pluto_path.py
    pytest.skip(str(e), allow_module_level=True)

from gnuradio import analog, blocks, gr
from pluto_tx import aioc_ptt, audio_devices
from pluto_tx.devices import aioc as aioc_device

from web_trx import modes
from web_trx.session import AudioFrame, SessionError

ALSA = "plughw:CARD=AllInOneCable,DEV=0"
CONNECTION = f"/dev/ttyFAKE|{ALSA}"
MIC = AudioFrame(pcm16=(np.ones(4800, dtype="<i2") * 8000).tobytes(), sample_rate_hz=48000)


class FakeSerial:
    ports: ClassVar[list] = []

    def __init__(self, port=None):
        self.port = port
        self._dtr, self._rts = True, True  # pyserial's defaults
        self.is_open = self.closed = self.gone = False
        self.keyings = 0
        self._was_keying = False
        FakeSerial.ports.append(self)

    def open(self):
        self.is_open = True
        self._note()

    def close(self):
        self.closed, self.is_open = True, False

    def _note(self):
        keying = self.is_open and self._dtr and not self._rts
        self.keyings += keying and not self._was_keying
        self._was_keying = keying

    @property
    def keyed(self):
        return self.is_open and self._dtr and not self._rts

    def _set(self, name, value):
        if self.gone or self.closed:
            raise OSError(5, "Input/output error")
        setattr(self, name, value)
        self._note()

    dtr = property(lambda self: self._dtr, lambda self, v: self._set("_dtr", v))
    rts = property(lambda self: self._rts, lambda self, v: self._set("_rts", v))

    @property
    def cts(self):
        if self.gone:
            raise OSError(5, "Input/output error")
        return False


class _Capture(gr.hier_block2):
    """A sound card's capture side: a paced tone."""

    def __init__(self, rate):
        gr.hier_block2.__init__(self, "fake_capture", gr.io_signature(0, 0, 0), gr.io_signature(1, 1, gr.sizeof_float))
        self.connect(analog.sig_source_f(rate, analog.GR_SIN_WAVE, 1000, 0.5),
                     blocks.throttle(gr.sizeof_float, rate), self)


class Card:
    """The fake sound card: what was opened on it."""

    def __init__(self):
        self.inputs, self.outputs = [], []

    def open_input(self, rate, device_name="", **kwargs):
        self.inputs.append(device_name)
        return _Capture(rate)

    def open_output(self, rate, device_name="", **kwargs):
        self.outputs.append(device_name)
        return blocks.null_sink(gr.sizeof_float)


@pytest.fixture
def card(monkeypatch):
    FakeSerial.ports = []
    card = Card()
    monkeypatch.setattr(aioc_ptt.serial, "Serial", FakeSerial)
    monkeypatch.setattr(audio_devices, "open_input_device", card.open_input)
    monkeypatch.setattr(audio_devices, "open_output_device", card.open_output)
    monkeypatch.setattr(audio_devices, "probe_device", lambda kind, name="": None)
    monkeypatch.setattr(aioc_device, "LEAD_IN_S", 0.05)
    monkeypatch.setattr(aioc_device, "TAIL_OUT_S", 0.02)
    return card


BACKENDS: list = []


@pytest.fixture(autouse=True)
async def _stop_flowgraphs():
    """A failed test must not leave a flowgraph running: the interpreter would hang at its end."""
    yield
    while BACKENDS:
        await BACKENDS.pop().shutdown()


def serial_keyed() -> bool:
    return any(p.keyed for p in FakeSerial.ports)


def keyings() -> int:
    return sum(p.keyings for p in FakeSerial.ports)


def make_backend():
    b = radio_backend.GnuRadioBackend()
    events, spectrum, audio = [], [], []

    async def emit_event(name, fields):
        events.append((name, fields))

    async def on_spectrum(frame):
        spectrum.append(frame)

    async def on_audio(frame):
        audio.append(frame)

    b.bind(emit_event, on_spectrum, on_audio)
    b._loop = asyncio.get_running_loop()
    BACKENDS.append(b)
    return b, events, spectrum, audio


async def ready_tx():
    b, events, _, _ = make_backend()
    await b.connect("tx", "aioc", CONNECTION)
    await b.select_mode("tx", "fm", modes.normalize_params("tx", "fm", {"ctcss_hz": 88.5}))
    return b, events


def names(events) -> list:
    return [name for name, _ in events]


# -- what the device can do ---------------------------------------------------------------------------------------

def test_aioc_is_offered_with_fm_only_no_tuning_and_no_power():
    b = radio_backend.GnuRadioBackend()
    assert ["aioc", "AIOC (Funkgerät)"] in b.device_types()["rx"]
    assert ["aioc", "AIOC (Funkgerät)"] in b.device_types()["tx"]
    f = b.features()
    assert f["tx_device_modes"]["aioc"] == ["fm"] and f["rx_device_modes"]["aioc"] == ["fm"]
    assert f["tx_device_caps"]["aioc"] == {"frequency_range_hz": None, "power": False, "prepare": False}
    assert f["rx_device_caps"]["aioc"] == {"frequency_range_hz": None}
    assert f["rx_sample_rates"]["aioc"] == [] and f["rx_gain"]["aioc"]["stages"] == []
    assert f["tx_device_caps"]["pluto"]["power"] and f["tx_device_caps"]["pluto"]["frequency_range_hz"][1] > 1e9


@pytest.mark.parametrize("direction", ["rx", "tx"])
async def test_data_modes_are_refused(card, direction):
    b, *_ = make_backend()
    await b.connect(direction, "aioc", CONNECTION)
    for mode in ("pocsag", "rtty", "m17"):
        with pytest.raises(SessionError):
            await b.select_mode(direction, mode, {})
    assert keyings() == 0


async def test_auto_connection_takes_the_one_aioc_found(card, monkeypatch):
    monkeypatch.setattr(aioc_device, "find_single", lambda need_serial=True: CONNECTION)
    b, *_ = make_backend()
    await b.connect("tx", "aioc", "")
    assert b.tx.connection == CONNECTION
    await b.shutdown()


async def test_auto_connection_without_an_aioc_opens_nothing(card, monkeypatch):
    monkeypatch.setattr(aioc_device, "find_single", lambda need_serial=True: None)
    b, *_ = make_backend()
    with pytest.raises(SessionError) as error:
        await b.connect("tx", "aioc", "")
    assert error.value.code == "connect_failed"
    assert FakeSerial.ports == []


def test_find_single(monkeypatch):
    class Port:
        def __init__(self, device, vid=None, pid=None, description=""):
            self.device, self.vid, self.pid, self.description = device, vid, pid, description

    ports = [Port("/dev/ttyFAKE7", 0x1209, 0x7388), Port("/dev/ttyFAKE8", 0x303A, 0x1001, "USB JTAG")]
    monkeypatch.setattr(aioc_device.serial.tools.list_ports, "comports", lambda: ports)
    monkeypatch.setattr(aioc_device.audio_devices, "list_output_devices", lambda: {ALSA: "AIOC", "plughw:CARD=PCH,DEV=0": "x"})
    assert aioc_device.find_single() == f"/dev/ttyFAKE7|{ALSA}"
    ports.append(Port("/dev/ttyFAKE9", description="All-In-One-Cable"))
    assert aioc_device.find_single() is None  # two: the operator chooses
    ports.clear()
    assert aioc_device.find_single() is None
    assert aioc_device.find_single(need_serial=False).endswith(f"|{ALSA}")  # receiving only needs the sound card


# -- the noted frequency ------------------------------------------------------------------------------------------

async def test_the_radio_frequency_is_a_note_of_its_own(card):
    b, events, *_ = make_backend()
    b.tx.freq_hz = 2_400_100_000.0  # where an SDR was tuned
    await b.connect("tx", "aioc", CONNECTION)
    assert b.tx.freq_hz == 145_500_000.0 and b.snapshot()["tx"]["radio_freq"]
    assert ("tuned", {"direction": "tx", "freq_hz": 145_500_000.0}) in events
    await b.select_mode("tx", "fm", {})
    await b.tune("tx", 438_950_000.0)
    assert b.snapshot()["tx"]["freq_hz"] == 438_950_000.0
    await b.disconnect("tx")
    registry = radio_backend.tx_devices.DEVICE_REGISTRY
    assert b._swap_frequency("tx", "sdr", registry["pluto"])  # back to an SDR
    assert b.tx.freq_hz == 2_400_100_000.0
    assert b._swap_frequency("tx", "radio", registry["aioc"])
    assert b.tx.freq_hz == 438_950_000.0


async def test_the_note_survives_a_restart(card, monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_TRX_SETTINGS_PATH", str(tmp_path / "settings.json"))
    b, *_ = make_backend()
    b.tx.freq_hz = 432_600_000.0
    await b.connect("tx", "aioc", CONNECTION)
    await b.tune("tx", 145_600_000.0)
    again = radio_backend.GnuRadioBackend()
    assert (again.tx.freq_hz, again.tx.radio_freq, again.tx.stash["sdr"]) == (145_600_000.0, True, 432_600_000.0)
    await b.shutdown()


# -- transmit ------------------------------------------------------------------------------------------------------

async def test_connecting_does_not_key(card):
    b, _ = await ready_tx()
    assert keyings() == 0
    assert card.outputs == [ALSA]
    assert card.inputs == []  # no sound card is held for a server microphone
    await b.shutdown()


async def test_fm_ptt_keys_the_serial_line_only_while_held(card):
    b, events = await ready_tx()
    snapshot = b.snapshot()["tx"]
    assert snapshot["mode_params"] == {} and snapshot["power"] is None  # CTCSS is the radio's business
    assert ("tx_power", {"available": False}) in events
    await b.ptt(True)
    assert b.keyed and serial_keyed()
    await b.submit_tx_audio(MIC)
    await b.ptt(False)
    assert not b.keyed and not serial_keyed() and keyings() == 1
    assert names(events)[-1] == "unkeyed"
    await b.shutdown()


async def test_power_cannot_be_set(card):
    b, _ = await ready_tx()
    with pytest.raises(SessionError, match="no power control"):
        await b.set_gain("tx", "power", -10.0)
    await b.shutdown()


async def test_estop_releases_and_nothing_can_key_afterwards(card):
    b, events = await ready_tx()
    await b.ptt(True)
    device = b.tx.tb.device
    await b.estop()
    assert not serial_keyed() and not b.keyed
    with pytest.raises(OSError):
        device.pre_key()
    with pytest.raises(SessionError):
        await b.ptt(True)
    assert not serial_keyed() and names(events)[-2:] == ["estop", "unkeyed"]


@pytest.mark.parametrize("after_s", [0.0, 0.01, 0.1])
async def test_estop_while_keying(card, monkeypatch, after_s):
    monkeypatch.setattr(aioc_device, "LEAD_IN_S", 0.3)
    b, _ = await ready_tx()
    keying = asyncio.create_task(b.ptt(True))
    await asyncio.sleep(after_s)
    await b.estop()
    assert not serial_keyed()
    await asyncio.gather(keying, return_exceptions=True)
    assert not serial_keyed() and not b.keyed


async def test_missing_microphone_audio_releases(card, monkeypatch):
    monkeypatch.setattr(radio_backend, "MIC_SILENCE_UNKEY_S", 0.3)
    b, _ = await ready_tx()
    await b.ptt(True)
    await asyncio.sleep(0.9)
    assert not b.keyed and not serial_keyed()
    await b.shutdown()


async def test_time_out_timer_releases(card, monkeypatch):
    b, events = await ready_tx()
    b._tx_timeout_s = 0.3
    await b.ptt(True)
    for _ in range(12):
        await b.submit_tx_audio(MIC)
        await asyncio.sleep(0.1)
    assert not b.keyed and not serial_keyed()
    assert any("time-out timer" in f.get("message", "") for n, f in events if n == "error")
    await b.shutdown()


async def test_the_adapter_has_a_time_limit_of_its_own(card, monkeypatch):
    """It releases even when the event loop, which runs the time-out timer, hangs."""
    monkeypatch.setattr(radio_backend, "AIOC_KEY_LIMIT_MARGIN_S", 0.2)
    monkeypatch.setenv("WEB_TRX_TX_TIMEOUT_S", "0.1")
    b, _ = await ready_tx()
    await b.ptt(True)
    assert serial_keyed()
    time.sleep(0.6)  # noqa: ASYNC251 -- blocks the event loop on purpose
    assert not serial_keyed()
    await b.shutdown()


async def test_a_failure_while_keying_releases(card):
    b, _ = await ready_tx()

    pre_key = b.tx.tb.device.pre_key

    def broken():
        pre_key()  # PTT is down now
        raise RuntimeError("boom")

    b.tx.tb.device.pre_key = broken
    with pytest.raises(RuntimeError):
        await b.ptt(True)
    assert not serial_keyed() and not b.keyed
    await b.shutdown()


@pytest.mark.parametrize("end", ["shutdown", "disconnect"])
async def test_ending_releases_and_closes_the_port(card, end):
    b, _ = await ready_tx()
    await b.ptt(True)
    await (b.shutdown() if end == "shutdown" else b.disconnect("tx"))
    assert not serial_keyed() and all(p.closed for p in FakeSerial.ports)


async def test_unplugging_releases_and_disconnects(card):
    b, events = await ready_tx()
    await b.ptt(True)
    await b._check_adapters()
    assert b.keyed  # nothing wrong yet
    for port in FakeSerial.ports:
        port.gone = True
    await b._check_adapters()
    assert not b.keyed and b.tx.connection is None and b.tx.tb is None
    assert all(p.closed for p in FakeSerial.ports)
    assert [n for n in names(events) if n in ("error", "unkeyed", "disconnected")] == ["error", "unkeyed", "disconnected"]
    assert events[-1][1] == {"direction": "tx", "reason": "device_lost"}


async def test_losing_only_the_sound_card_releases_too(card, monkeypatch):
    present = [True]
    monkeypatch.setattr(aioc_device, "card_present", lambda alsa: present[0])
    b, _ = await ready_tx()
    await b.ptt(True)
    present[0] = False
    await b._check_adapters()
    assert not serial_keyed() and b.tx.connection is None


async def test_make_safe_only_opens_the_port_released(card):
    b, *_ = make_backend()
    await b.make_safe("aioc", CONNECTION)
    assert keyings() == 0 and [(p.port, p.closed) for p in FakeSerial.ports] == [("/dev/ttyFAKE", True)]
    assert card.outputs == []


# -- receive -------------------------------------------------------------------------------------------------------

async def test_receive_passes_the_radios_audio_through(card):
    b, events, spectrum, audio = make_backend()
    b.start_background_tasks()
    await b.connect("rx", "aioc", CONNECTION)
    await b.select_mode("rx", "fm", modes.normalize_params("rx", "fm", {}))
    await asyncio.sleep(0.8)
    assert card.inputs == [ALSA] and FakeSerial.ports == []  # receiving never opens the serial port
    assert audio and audio[-1].sample_rate_hz == 16000 and spectrum == []
    assert "rx_fft_zoom" not in names(events)
    heard = np.frombuffer(b"".join(f.pcm16 for f in audio[2:]), dtype="<i2")
    assert 0.4 < np.abs(heard).max() / 32767 < 0.6  # the capture's level, unchanged
    levels = [f["level_db"] for n, f in events if n == "rx_level"]
    assert levels and -12 < levels[-1] < -6  # a sine of amplitude 0.5
    for name, value in (("fft_size", 1024), ("fft_zoom", 4), ("squelch_db", -40.0)):
        await b.set_gain("rx", name, value)
    assert await b.set_view_center(145_000_000.0) == (None, 0.0)
    await b.tune("rx", 438_500_000.0)
    assert b.rx.freq_hz == 438_500_000.0
    await b.shutdown()


async def test_squelch_works_on_the_audio_level(card):
    b, _, _, audio = make_backend()
    b.start_background_tasks()
    await b.connect("rx", "aioc", CONNECTION)
    await b.select_mode("rx", "fm", {})
    await b.set_gain("rx", "squelch_db", 0.0)
    await asyncio.sleep(1.0)
    del audio[:]
    await asyncio.sleep(0.4)
    assert audio == []
    await b.shutdown()


async def test_receive_is_muted_while_transmitting(card, monkeypatch):
    monkeypatch.setattr(radio_backend, "AIOC_RX_HANG_S", 0.1)
    b, _, _, audio = make_backend()
    b.start_background_tasks()
    await b.connect("rx", "aioc", CONNECTION)
    await b.select_mode("rx", "fm", {})
    await b.connect("tx", "aioc", CONNECTION)
    await b.select_mode("tx", "fm", {})
    await asyncio.sleep(0.4)
    assert audio
    await b.ptt(True)
    await asyncio.sleep(0.1)
    del audio[:]
    for _ in range(4):
        await b.submit_tx_audio(MIC)
        await asyncio.sleep(0.1)
    assert audio == []
    await b.ptt(False)
    await asyncio.sleep(0.6)
    assert audio
    await b.shutdown()


async def test_unplugging_ends_receive(card, monkeypatch):
    from pluto_advanced_rx.devices import aioc as aioc_rx

    present = [True]
    monkeypatch.setattr(aioc_rx, "card_present", lambda alsa: present[0])
    b, events, *_ = make_backend()
    await b.connect("rx", "aioc", CONNECTION)
    await b.select_mode("rx", "fm", {})
    present[0] = False
    await b._check_adapters()
    assert b.rx.connection is None and b.rx.tb is None
    assert events[-1] == ("disconnected", {"direction": "rx", "reason": "device_lost"})


@pytest.mark.parametrize("direction", ["rx", "tx"])
async def test_connecting_the_connected_adapter_again_works(card, monkeypatch, direction):
    # The probe opens the sound card, which ALSA refuses while this direction's own flowgraph holds it.
    b, _events, _spectrum, _audio = make_backend()
    await b.connect(direction, "aioc", CONNECTION)
    await b.select_mode(direction, "fm", modes.normalize_params(direction, "fm", {}))

    def probe(kind, name=""):
        return RuntimeError("Device or resource busy") if getattr(b, direction).tb is not None else None

    monkeypatch.setattr(audio_devices, "probe_device", probe)
    await b.connect(direction, "aioc", CONNECTION)
    assert getattr(b, direction).connection == CONNECTION
    assert keyings() == 0
