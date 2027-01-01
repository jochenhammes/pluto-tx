"""WFM (broadcast FM, stereo) in Web-TRX: mode parameters, the stereo audio frame, the simulator, and the real flowgraph on
a fake device replaying the signal chain of `pluto-cli tx wfm`."""
import asyncio

import numpy as np
import pytest

from web_trx import modes, protocol
from web_trx.session import AudioFrame, SessionError
from web_trx.sim_backend import SimBackend

pytest.importorskip("gnuradio")
try:
    from web_trx import radio_backend
except RuntimeError as e:  # no pluto-tx checkout, see pluto_path.py
    pytest.skip(str(e), allow_module_level=True)

from .test_radio_backend import _adsl_backend, _repo_module, _settle

RATE = 2_500_000
LO_OFFSET_HZ = 250_000.0


def test_mode_parameters():
    assert modes.normalize_params("rx", "wfm", {}) == {"stereo": True, "deemphasis_us": 50}
    assert modes.normalize_params("rx", "wfm", {"stereo": False, "deemphasis_us": 75}) == {"stereo": False, "deemphasis_us": 75}
    assert modes.normalize_params("rx", "wfm", {"deemphasis_us": 0})["deemphasis_us"] == 0
    for bad in ({"deemphasis_us": 60}, {"stereo": "yes"}, {"width": 1}):
        with pytest.raises(ValueError):
            modes.normalize_params("rx", "wfm", bad)


def test_deemphasis_choices_agree_with_the_decoder():
    from pluto_advanced_rx import wfm
    assert set(modes.WFM_DEEMPHASIS_CHOICES_US) == set(wfm.DEEMPHASIS_CHOICES_US)
    assert modes.client_options()["wfm"]["deemphasis_default_us"] == 50


def test_stereo_audio_has_its_own_frame_type():
    pcm = np.arange(8, dtype="<i2").tobytes()
    mono = protocol.encode_rx_audio(pcm, 16000)
    stereo = protocol.encode_rx_audio(pcm, 48000, channels=2)
    assert mono[0] == protocol.BinaryFrameType.RX_AUDIO == 0x02
    assert stereo[0] == protocol.BinaryFrameType.RX_AUDIO_STEREO == 0x04
    assert protocol.decode_rx_audio(stereo) == {"rx": 1, "sample_rate_hz": 48000, "channels": 2, "pcm16": pcm}
    assert protocol.decode_rx_audio(protocol.encode_rx_audio(pcm, 16000, rx=2))["rx"] == 2


async def test_the_simulator_plays_two_pitches_in_stereo():
    b = SimBackend()
    frames = []

    async def emit(*_):
        pass

    async def ignore(_frame):
        pass

    async def collect(frame: AudioFrame):
        frames.append(frame)

    b.bind(emit, ignore, collect)
    await b.connect("rx", "sim", "sim:0")
    await b.select_mode("rx", "wfm", {})
    b.start_background_tasks()
    try:
        await asyncio.sleep(0.5)
    finally:
        await b.shutdown()
    assert frames and all(f.channels == 2 and f.sample_rate_hz == 48000 for f in frames)
    pcm = np.frombuffer(frames[0].pcm16, "<i2").reshape(-1, 2)
    left, right = (np.abs(np.fft.rfft(pcm[:, c].astype(float))).argmax() * 48000 / len(pcm) for c in (0, 1))
    assert (round(left), round(right)) == (440, 660)


def _station_iq(seconds=1.0):
    """What a device tuned LO_OFFSET_HZ below the station delivers, a stereo station with 1 kHz left and 400 Hz right."""
    transmit = _repo_module("test_wfm_rx").transmit
    iq = transmit(("tone", 1000.0, 400.0, 0.5), seconds=seconds, rate=RATE, preemphasis_us=0)
    return (iq * np.exp(2j * np.pi * LO_OFFSET_HZ * np.arange(len(iq)) / RATE)).astype(np.complex64)


def _tone(x, hz, fs=48000):
    n = np.arange(len(x))
    w = np.hanning(len(x))
    return abs(2 * np.sum(x * w * np.exp(-2j * np.pi * hz * n / fs)) / np.sum(w))


def _pcm(frames):
    return np.concatenate([np.frombuffer(f.pcm16, "<i2").reshape(-1, 2) for f in frames]).astype(float) / 32767


async def test_wfm_reaches_the_browser_as_stereo_at_48_khz(tmp_path, monkeypatch):
    b, _events, audio, built = await _adsl_backend(tmp_path, monkeypatch, RATE, _station_iq())
    b._loop = asyncio.get_running_loop()
    b.rx.freq_hz = 90_300_000.0
    await b.select_mode("rx", "wfm", {"deemphasis_us": 0})
    tb = b.rx.tb
    assert tb.wfm is not None
    assert built[0].frequency_hz == 90_300_000.0 - LO_OFFSET_HZ  # the device is tuned below the station
    assert tb.nominal_freq_hz == 90_300_000.0
    await asyncio.to_thread(tb.wait)
    await asyncio.sleep(0.3)
    assert audio and all(f.channels == 2 and f.sample_rate_hz == 48000 for f in audio)
    assert all(len(f.pcm16) >= 4800 * 2 * 2 and len(f.pcm16) % 4 == 0 for f in audio)  # at least 100 ms, whole stereo samples
    pcm = _pcm(audio)[int(0.3 * 48000):]
    assert _tone(pcm[:, 0], 1000) == pytest.approx(0.5, abs=0.03)
    assert _tone(pcm[:, 1], 400) == pytest.approx(0.5, abs=0.03)
    assert _tone(pcm[:, 1], 1000) < 0.02 and _tone(pcm[:, 0], 400) < 0.02
    await b.disconnect("rx")


async def test_stereo_and_deemphasis_change_without_a_rebuild(tmp_path, monkeypatch):
    b, _events, _audio, built = await _adsl_backend(tmp_path, monkeypatch, RATE, _station_iq())
    b._loop = asyncio.get_running_loop()
    b.rx.freq_hz = 90_300_000.0
    await b.select_mode("rx", "wfm", {})
    tb = b.rx.tb
    await b.select_mode("rx", "wfm", {"stereo": False, "deemphasis_us": 75})
    assert b.rx.tb is tb and len(built) == 1
    assert b.rx.mode_params == {"stereo": False, "deemphasis_us": 75}
    assert tb.wfm.deemphasis_us == 75
    await b.disconnect("rx")


async def test_wfm_needs_a_high_enough_sample_rate_and_an_rf_device(tmp_path, monkeypatch):
    b, _events, _audio, _built = await _adsl_backend(tmp_path, monkeypatch, RATE, _station_iq(0.2))
    b.rx.gains["sample_rate"] = 1_000_000  # enough
    await b.select_mode("rx", "wfm", {})
    assert b.rx.tb.sample_rate == 1_000_000
    with pytest.raises(SessionError, match="needs at least"):
        await b.set_gain("rx", "sample_rate", 500_000)
    await b.disconnect("rx")


def test_the_waterfall_marker_and_mode_lists_know_wfm():
    b = radio_backend.GnuRadioBackend()
    features = b.features()
    assert "wfm" in features["rx_modes"]
    assert "wfm" not in features["tx_modes"]
    assert features["rx_bands"]["wfm"] == [-120_000, 120_000]
    assert all("wfm" in modes_ for t, modes_ in features["rx_device_modes"].items() if t in ("pluto", "hackrf", "rtlsdr"))


async def test_the_pilot_is_reported_as_an_event(tmp_path, monkeypatch):
    b, events, _audio, _built = await _adsl_backend(tmp_path, monkeypatch, RATE, _station_iq(2.0))
    b._loop = asyncio.get_running_loop()
    b.rx.freq_hz = 90_300_000.0
    b.start_background_tasks()
    try:
        await b.select_mode("rx", "wfm", {})
        await _settle(b, events, "wfm_status", 2, seconds=8)
        status = [f for n, f in events if n == "wfm_status"]
        assert status and status[-1]["pilot"] is True
        assert status[-1]["pilot_khz"] == pytest.approx(7.5, abs=1.0)
    finally:
        await b.disconnect("rx")
        await b.shutdown()
