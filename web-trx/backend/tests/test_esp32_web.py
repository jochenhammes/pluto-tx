"""The ESP32-S3 in Web-TRX (docs/ESP32_AIOC_PLAN.md stages 1.1 and 1.2): one board, receiving or transmitting.

No board is involved: espdr.sim.SimTx plays the transmitter, espdr.rtltcp.SimEsp the receiver, and loading a firmware
is a fake that only notes what was asked for. The server, the rtl_tcp client and the flowgraphs are the real ones.
"""
import asyncio
import time

import numpy as np
import pytest

pytest.importorskip("gnuradio")
try:
    from web_trx import radio_backend
except RuntimeError as e:  # no pluto-tx checkout, see pluto_path.py
    pytest.skip(str(e), allow_module_level=True)

esp32 = radio_backend.esp32  # only after radio_backend, which puts pluto-tx on the path

if not esp32.AVAILABLE:
    pytest.skip("the espdr package is not available", allow_module_level=True)

from espdr import board, nb, sim
from espdr import config as espdr_config
from pluto_tx.devices import espdr as espdr_tx

from web_trx import modes, radio_backend
from web_trx.session import AudioFrame, SessionError

MIC = AudioFrame(pcm16=(np.ones(4800, dtype="<i2") * 8000).tobytes(), sample_rate_hz=48000)


class Chip:
    """The board: which firmware is on it, and the simulator that answers on its port."""

    def __init__(self, native):
        self.native = native
        self.loads = []
        self.firmware = None
        self.delay = 0.0
        self.fail = None
        self.tx = []          # SimTx instances

    def ensure(self, kind, port=None, bridge=None, load="auto", native=False, image=None, log=print, need=0):
        time.sleep(self.delay)
        if self.fail:
            raise board.BoardError(self.fail)
        if self.firmware != kind:
            self.loads.append(kind)
            self.firmware = kind
        return self.native

    def open_link(self, port):
        assert port == self.native
        if self.firmware == board.TX:
            self.tx.append(sim.SimTx(speed=1.0))
            return nb.Link(self.tx[-1])
        raise AssertionError("only the receiver server opens the receiver")


@pytest.fixture
def chip(monkeypatch, tmp_path):
    native = tmp_path / "ttyACM-native"
    native.write_text("")
    chip = Chip(str(native))
    monkeypatch.setattr(board, "ensure", chip.ensure)
    monkeypatch.setattr(board, "find_native", lambda hint=None: chip.native)
    monkeypatch.setattr(board, "native_ports", lambda: [chip.native])
    monkeypatch.setattr(board, "bridge_ports", lambda: ["/dev/ttyFAKE-bridge"])
    monkeypatch.setattr(nb, "open_link", chip.open_link)
    monkeypatch.setattr(nb, "check_firmware", lambda link: None)

    def open_tx(device):
        if device._link is None:
            device._native = chip.ensure(board.TX)
            device._link = chip.open_link(device._native)

    monkeypatch.setattr(espdr_tx.EspdrDevice, "_open_link", open_tx)
    # the receiver server is a process of its own: it plays the board itself
    monkeypatch.setattr(radio_backend.esp32.EspdrBridge, "extra_args", ("--sim", "2320220000"))
    monkeypatch.setattr(espdr_config, "licence_accepted", lambda: True)
    monkeypatch.setattr(espdr_config, "board_model", lambda bridge=None: None)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return chip


BACKENDS: list = []


@pytest.fixture(autouse=True)
async def _stop_backends():
    """A failed test must not leave a flowgraph running: the interpreter would hang at its end."""
    yield
    while BACKENDS:
        await BACKENDS.pop().shutdown()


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


async def until(condition, timeout=15.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.02)


def names(events) -> list:
    return [name for name, _ in events]


def errors(events) -> list:
    return [fields.get("code") for name, fields in events if name == "error"]


def mode_params(direction, mode):
    return modes.normalize_params(direction, mode, {})


async def receiving(b, mode="ssb"):
    await b.connect("rx", "espdr", "")
    await b.select_mode("rx", mode, mode_params("rx", mode))
    await until(lambda: b.rx.tb is not None and b._espdr_switching is None)


async def transmitter(b, mode="fm"):
    await b.connect("tx", "espdr", "")
    await b.select_mode("tx", mode, mode_params("tx", mode))


async def prepared(b, on=True):
    await b.tx_prepare(on)
    await until(lambda: b._espdr_switching is None and b._espdr_ready is on)


# -- what the device can do ---------------------------------------------------------------------------------------

def test_offered_for_both_directions_with_its_own_modes():
    b = radio_backend.GnuRadioBackend()
    assert ["espdr", "ESP32-S3 (13 cm)"] in b.device_types()["rx"]
    assert ["espdr", "ESP32-S3 (13 cm)"] in b.device_types()["tx"]
    features = b.features()
    assert features["tx_device_caps"]["espdr"] == {"frequency_range_hz": [2_320_000_000, 2_450_000_000], "power": True,
                                                   "prepare": True}
    assert features["tx_device_caps"]["pluto"]["prepare"] is False
    assert features["rx_sample_rates"]["espdr"] == [1_000_000]
    for mode in ("ft8", "js8", "jtty", "aprs", "digitext", "meshtastic"):
        assert mode not in features["tx_device_modes"]["espdr"]
    assert {"fm", "ssb", "lsb", "psk31", "rtty"} <= set(features["tx_device_modes"]["espdr"])
    for mode in ("wfm", "adsb", "adsl", "aprs", "meshcore"):
        assert mode not in features["rx_device_modes"]["espdr"]


def test_only_the_received_part_of_the_spectrum_is_shown():
    row = np.arange(1024, dtype=np.float32)
    cut, offset, span = radio_backend._crop_to_usable(row, 0.0, 1_024_000, 200_000)
    assert (len(cut), offset, span) == (200, 0.0, 200_000)
    assert (cut[0], cut[-1]) == (412, 611)
    # zoomed in and moved: the part that overlaps
    cut, offset, span = radio_backend._crop_to_usable(row, 80_000, 128_000, 200_000)
    assert span == pytest.approx(84_000, abs=200) and offset == pytest.approx(58_000, abs=200)
    # zoomed in far enough: untouched
    assert radio_backend._crop_to_usable(row, 0.0, 128_000, 200_000)[0] is row


# -- receiving ----------------------------------------------------------------------------------------------------

async def test_connecting_the_receiver_loads_its_firmware_without_blocking_the_request(chip):
    chip.delay = 0.5
    b, events, spectrum, audio = make_backend()
    started = time.monotonic()
    await b.connect("rx", "espdr", "")
    await b.select_mode("rx", "ssb", mode_params("rx", "ssb"))  # remembered until the board is ready
    assert time.monotonic() - started < 0.4
    assert b.rx.tb is None
    assert b.snapshot()["rx"]["freq_hz"] == esp32.DEFAULT_FREQ_HZ
    await until(lambda: b.rx.tb is not None and b._espdr_switching is None)
    b.start_background_tasks()
    await until(lambda: spectrum and audio)
    assert chip.loads == [board.RX]
    assert spectrum[-1].span_hz == pytest.approx(200_000, abs=2_000)
    assert spectrum[-1].center_hz == pytest.approx(b.rx.freq_hz, abs=2_000)
    # the simulated signal, 20 kHz above the tuned frequency, is where it belongs in the cut row
    row = spectrum[-1].row
    peak_hz = (np.argmax(row) - len(row) / 2) * spectrum[-1].span_hz / len(row)
    assert peak_hz == pytest.approx(20_000, abs=1_500)
    assert ("espdr", {"prepared": False, "switching": "rx"}) in events


async def test_after_disconnect_nothing_keeps_running(chip):
    b, _events, _spectrum, _audio = make_backend()
    await receiving(b)
    server, port = b._espdr_rx._process, int(b._espdr_rx.address.rsplit(":", 1)[1])
    await b.disconnect("rx")
    assert b._espdr_rx is None and server.returncode == 0
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", port)


async def test_disconnecting_while_the_firmware_loads_starts_no_server(chip):
    chip.delay = 0.4
    b, events, _spectrum, _audio = make_backend()
    await b.connect("rx", "espdr", "")
    await asyncio.sleep(0.1)
    await b.disconnect("rx")
    await asyncio.sleep(0.8)
    assert b._espdr_rx is None and b.rx.tb is None and b._espdr_switching is None
    assert "disconnected" not in names(events)  # the session announces the operator's own disconnect


async def test_a_failed_load_says_why_and_disconnects(chip):
    chip.fail = "no USB-UART bridge found"
    b, events, _spectrum, _audio = make_backend()
    await b.connect("rx", "espdr", "")
    await until(lambda: "disconnected" in names(events))
    assert errors(events) == ["espdr_load_failed"]
    assert b.rx.connection is None and b._espdr_rx is None


async def test_tuning_outside_the_board_is_refused(chip):
    b, _events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)
    for direction, freq in (("rx", 432.5e6), ("tx", 2.5e9)):
        with pytest.raises(SessionError) as e:
            await b.tune(direction, freq)
        assert e.value.code == "freq_out_of_range"
    await b.tune("tx", 2.4e9)


async def test_13_cm_has_a_frequency_of_its_own(chip):
    b, _events, _spectrum, _audio = make_backend()
    await b.tune("rx", 433_100_000.0)
    await receiving(b)
    assert b.rx.freq_hz == esp32.DEFAULT_FREQ_HZ
    await b.tune("rx", 2_400_100_000.0)
    await b.disconnect("rx")
    assert b._swap_frequency("rx", "sdr", radio_backend.rx_devices.DEVICE_REGISTRY["pluto"])
    assert b.rx.freq_hz == 433_100_000.0
    assert b._swap_frequency("rx", "13cm", radio_backend.rx_devices.DEVICE_REGISTRY["espdr"])
    assert b.rx.freq_hz == 2_400_100_000.0


# -- transmitting -------------------------------------------------------------------------------------------------

async def test_the_transmitter_does_not_touch_the_board_until_prepared(chip):
    b, _events, _spectrum, _audio = make_backend()
    await transmitter(b)
    assert chip.loads == [] and chip.tx == []
    assert b.snapshot()["tx"]["prepare"] == {"prepared": False, "switching": None}
    with pytest.raises(SessionError) as e:
        await b.ptt(True)
    assert e.value.code == "espdr_not_prepared"
    assert not b.keyed and chip.loads == []


async def test_prepare_send_and_return_with_one_board(chip):
    b, events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)
    receiver = b._espdr_rx._process
    await prepared(b)
    assert chip.loads == [board.RX, board.TX]
    assert b.rx.tb is None and receiver.poll() is not None
    assert b.snapshot()["rx"]["paused"] is True
    assert ("rx_paused", {"paused": True}) in events

    for _ in range(2):  # any number of transmissions, no loading in between
        await b.ptt(True)
        assert b.keyed
        await b.submit_tx_audio(MIC)
        await asyncio.sleep(0.4)
        await b.ptt(False)
        assert not b.keyed
    assert chip.loads == [board.RX, board.TX]
    played = [record for s in chip.tx for record in s.played]
    assert played and all(s.state == "idle" for s in chip.tx)  # sent, and every session ended

    await prepared(b, False)
    await until(lambda: b.rx.tb is not None)
    assert chip.loads == [board.RX, board.TX, board.RX]
    assert b.snapshot()["rx"]["paused"] is False and b._espdr_rx.address
    with pytest.raises(SessionError):
        await b.ptt(True)


async def test_ptt_is_refused_while_the_firmware_loads(chip):
    b, _events, _spectrum, _audio = make_backend()
    await transmitter(b)
    chip.delay = 0.5
    await b.tx_prepare(True)
    assert b.snapshot()["tx"]["prepare"]["switching"] == "tx"
    with pytest.raises(SessionError) as e:
        await b.ptt(True)
    assert e.value.code == "espdr_not_prepared"
    with pytest.raises(SessionError) as e:
        await b.tx_prepare(False)
    assert e.value.code == "espdr_busy"
    await until(lambda: b._espdr_ready and b._espdr_switching is None)


async def test_a_failed_transmitter_load_keeps_it_locked_and_brings_the_receiver_back(chip):
    b, events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)

    def fail_tx(kind, **kwargs):
        if kind == board.TX:
            raise board.BoardError("no USB-UART bridge found")
        return chip.ensure(kind)

    board.ensure = fail_tx  # restored by the monkeypatch of the fixture
    await b.tx_prepare(True)
    await until(lambda: b._espdr_switching is None and b.rx.tb is not None)
    assert errors(events) == ["espdr_load_failed"] and not b._espdr_ready
    with pytest.raises(SessionError):
        await b.ptt(True)


async def test_without_the_licence_notice_nothing_is_loaded(chip, monkeypatch):
    monkeypatch.setattr(espdr_config, "licence_accepted", lambda: False)
    b, _events, _spectrum, _audio = make_backend()
    await transmitter(b)
    with pytest.raises(SessionError) as e:
        await b.tx_prepare(True)
    assert e.value.code == "espdr_licence"
    assert chip.loads == []


async def test_estop_ends_the_transmission_and_returns_to_receive(chip):
    b, events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)
    await prepared(b)
    await b.ptt(True)
    await b.submit_tx_audio(MIC)
    await asyncio.sleep(0.3)
    await b.estop()
    assert not b.keyed and not b._espdr_ready
    assert all(s.state == "idle" for s in chip.tx)
    await until(lambda: b.rx.tb is not None and b._espdr_switching is None)
    assert chip.loads[-1] == board.RX
    assert "estop" in names(events)


async def test_estop_while_the_transmitter_loads(chip):
    b, _events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)
    chip.delay = 0.4
    await b.tx_prepare(True)
    await asyncio.sleep(0.1)
    await b.estop()
    await until(lambda: b._espdr_switching is None and b.rx.tb is not None)
    assert not b._espdr_ready


async def test_the_chip_gets_a_time_limit_of_its_own(chip):
    b, _events, _spectrum, _audio = make_backend()
    await transmitter(b)
    await prepared(b)
    await b.ptt(True)
    await b.submit_tx_audio(MIC)
    await asyncio.sleep(0.2)
    await b.ptt(False)
    assert chip.tx[-1].params["limit"] == int(b._tx_timeout_s + esp32.KEY_LIMIT_MARGIN_S)


async def test_disconnecting_the_transmitter_gives_the_board_back(chip):
    b, _events, _spectrum, _audio = make_backend()
    await receiving(b)
    await transmitter(b)
    await prepared(b)
    await b.disconnect("tx")
    await until(lambda: b.rx.tb is not None and b._espdr_switching is None)
    assert not b._espdr_ready and chip.loads[-1] == board.RX


async def test_a_transmitter_alone_needs_no_receiver(chip):
    b, events, _spectrum, _audio = make_backend()
    await transmitter(b)
    await prepared(b)
    await b.ptt(True)
    await asyncio.sleep(0.2)
    await b.ptt(False)
    await prepared(b, False)
    assert chip.loads == [board.TX]
    assert "rx_paused" not in names(events)


# -- the simulator (for developing the browser without a board) ---------------------------------------------------

async def test_the_simulator_prepares_like_the_real_one(monkeypatch):
    from web_trx.sim_backend import SimBackend

    monkeypatch.setenv("WEB_TRX_SIM_ESPDR", "1")
    monkeypatch.setenv("WEB_TRX_SIM_ESPDR_LOAD_S", "0.05")
    b = SimBackend()
    events = []

    async def emit_event(name, fields):
        events.append((name, fields))

    b.bind(emit_event, None, None)
    assert ["espdr", "ESP32-S3 (13 cm)"] in b.device_types()["tx"]
    await b.connect("rx", "espdr", "")
    await b.connect("tx", "espdr", "")
    await b.select_mode("tx", "fm", {})
    with pytest.raises(SessionError) as e:
        await b.ptt(True)
    assert e.value.code == "espdr_not_prepared"
    await b.tx_prepare(True)
    await until(lambda: b._espdr_ready)
    assert b.snapshot()["rx"]["paused"] and b.snapshot()["tx"]["prepare"] == {"prepared": True, "switching": None}
    await b.ptt(True)
    await b.estop()
    await until(lambda: b._espdr_switching is None)
    assert not b._espdr_ready and not b.keyed and "paused" not in b.snapshot()["rx"]
    await b.shutdown()


def test_the_radio_process_knows_every_call_the_server_makes_to_it():
    import inspect
    import re

    from web_trx.rig import proxy, worker

    called = set(re.findall(r'_call\("(\w+)"', inspect.getsource(proxy)))
    assert "tx_prepare" in called and called <= set(worker.CALLS)


async def test_the_receiver_server_goes_when_its_parent_does(chip):
    from pluto_advanced_rx.devices.espdr import EspdrBridge

    bridge = EspdrBridge("")
    bridge.start()
    process = bridge._process
    assert bridge.lost() is None and bridge.address
    process.stdin.close()  # what a crash of the parent does to the pipe
    await until(lambda: process.poll() is not None)
    assert "ended" in bridge.lost()
    bridge.stop()


async def test_the_audio_comes_steadily(chip):
    """The samples arrive in real time; they must go on to the browser like that, not in bursts of seconds."""
    b, _events, _spectrum, _audio = make_backend()
    stamps = []

    async def on_audio(frame):
        stamps.append((time.monotonic(), len(frame.pcm16) // 2))

    b._on_audio = on_audio
    await receiving(b)
    await until(lambda: stamps)
    await asyncio.sleep(1.0)
    stamps.clear()
    await asyncio.sleep(3.0)
    gaps = np.diff([t for t, _ in stamps])
    assert gaps.max() < 0.3, gaps.max()  # (the simulated chip itself is a bit slower than a real one: no rate check)


def test_the_microphone_towards_the_board_runs_ahead():
    """The chip takes its samples at its own pace and buffers only a little: without a lead it ran dry on the air."""
    import types
    tb = types.SimpleNamespace(device=types.SimpleNamespace(device_type="espdr", is_audio_only=lambda: False))
    source = radio_backend.GnuRadioBackend._browser_mic(types.SimpleNamespace(_mic_buffer=radio_backend.JitterBuffer(48_000)), tb)
    assert source._block == int(48_000 * radio_backend.MIC_SOUND_CARD_BLOCK_S)
    assert source._produced == -int(48_000 * radio_backend.MIC_SOUND_CARD_LEAD_S)
