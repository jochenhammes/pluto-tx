"""What Web-TRX 2.0 adds on the server: radio processes (rigs), a second receiver, one transmitter owner, coupling,
memories, recording, data levels and WebRTC audio -- all against SimBackend, no hardware."""
import asyncio
import os
import signal
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from web_trx import profiles, protocol, rtc
from web_trx.auth import AuthManager
from web_trx.client import Client
from web_trx.recorder import Recorder
from web_trx.server import create_app
from web_trx.session import SessionManager
from web_trx.sim_backend import SimBackend
from web_trx.store import StateStore, normalize_memory

PASSWORD = "test-password"


def app_for(backend=None):
    return create_app(backend if backend is not None else SimBackend(), auth=AuthManager(password=PASSWORD),
                      tx_log_path=":memory:")


def login(client: TestClient) -> None:
    assert client.post("/login", json={"password": PASSWORD}).status_code == 200


def next_event(ws, name: str, timeout_s: float = 10.0, **match) -> dict:
    """The next JSON event `name` with the given fields; binary frames and other events are skipped."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        message = ws.receive()
        if message.get("text") is None:
            continue
        import json

        event = json.loads(message["text"])
        if event["event"] == name and all(event.get(k) == v for k, v in match.items()):
            return event
    raise AssertionError(f"no {name} {match} within {timeout_s} s")


def next_frame(ws, frame_type: int, rx: int = 1, timeout_s: float = 10.0) -> bytes:
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        data = ws.receive().get("bytes")
        if data is not None and data[0] == frame_type and data[1] == rx:
            return data
    raise AssertionError(f"no frame {frame_type} of receiver {rx}")


def connect(ws, direction: str, connection: str = "", rx: int = 1) -> None:
    ws.send_json({"request": "connect", "direction": direction, "device_type": "sim", "connection": connection, "rx": rx})
    next_event(ws, "connected", direction=direction)


# -- radio process -------------------------------------------------------------------------------------------------

def test_the_server_runs_the_backend_in_its_own_process_and_survives_its_death(monkeypatch):
    monkeypatch.delenv("WEB_TRX_NO_RIG", raising=False)
    monkeypatch.setenv("WEB_TRX_BACKEND", "sim")
    app = create_app(auth=AuthManager(password=PASSWORD), tx_log_path=":memory:")
    with TestClient(app) as client:
        login(client)
        manager = app.state.manager
        assert client.get("/health").json()["backend"] == "SimBackend"
        with client.websocket_connect("/ws") as ws:
            hello = next_event(ws, "hello")
            assert hello["device_types"]["rx"] and "ft8" in hello["features"].get("tx_modes", ["ft8"])
            connect(ws, "rx")
            ws.send_json({"request": "select_mode", "direction": "rx", "mode": "fm", "params": {}})
            next_event(ws, "mode", mode="fm")
            next_frame(ws, protocol.BinaryFrameType.SPECTRUM_ROW)
            next_frame(ws, protocol.BinaryFrameType.RX_AUDIO)
            connect(ws, "tx")
            ws.send_json({"request": "select_mode", "direction": "tx", "mode": "fm", "params": {}})
            next_event(ws, "mode", mode="fm", direction="tx")
            ws.send_json({"request": "ptt_on"})
            next_event(ws, "keyed")
            assert manager.backend.snapshot()["tx"]["keyed"] is True

            pid = manager.backend._process.pid
            assert pid != os.getpid()
            os.kill(pid, signal.SIGKILL)
            next_event(ws, "unkeyed")
            next_event(ws, "error", code="rig_crashed")
            ws.send_json({"request": "connect", "direction": "rx", "device_type": "sim"})  # the new process works
            next_event(ws, "connected", direction="rx")
            assert manager.backend._process.pid != pid
        process = manager.backend._process
    assert process.poll() is not None  # the server's shutdown ended the radio process


def test_errors_keep_their_code_across_the_process_boundary(monkeypatch):
    monkeypatch.delenv("WEB_TRX_NO_RIG", raising=False)
    monkeypatch.setenv("WEB_TRX_BACKEND", "sim")
    app = create_app(auth=AuthManager(password=PASSWORD), tx_log_path=":memory:")
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            ws.send_json({"request": "ptt_on"})
            error = next_event(ws, "error", request="ptt_on")
            assert "not connected" in error["message"] or "no mode" in error["message"]


# -- second receiver ------------------------------------------------------------------------------------------------

def test_a_second_receiver_has_its_own_events_audio_and_waterfall():
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            ws.send_json({"request": "rx_add"})
            added = next_event(ws, "receiver_added", rx=2)
            assert added["state"]["device_types"]["rx"]
            connect(ws, "rx", "a")
            connect(ws, "rx", "b", rx=2)
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 144_300_000, "rx": 2})
            next_event(ws, "tuned", rx=2, freq_hz=144_300_000)
            ws.send_json({"request": "select_mode", "direction": "rx", "mode": "ssb", "params": {}, "rx": 2})
            next_event(ws, "mode", rx=2, mode="ssb")
            next_frame(ws, protocol.BinaryFrameType.SPECTRUM_ROW, rx=2)
            next_frame(ws, protocol.BinaryFrameType.RX_AUDIO, rx=2)
            manager = app.state.manager
            assert manager.rigs[1].snapshot()["rx"]["freq_hz"] != 144_300_000
            ws.send_json({"request": "rx_remove", "rx": 2})
            next_event(ws, "receiver_removed", rx=2)
            assert list(manager.rigs) == [1]
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 1e6, "rx": 2})
            next_event(ws, "error", code="no_receiver")


def test_one_device_cannot_be_used_twice():
    with TestClient(app_for()) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            connect(ws, "rx", "a")
            ws.send_json({"request": "rx_add"})
            next_event(ws, "receiver_added")
            ws.send_json({"request": "connect", "direction": "rx", "device_type": "sim", "connection": "a", "rx": 2})
            next_event(ws, "error", code="device_busy")


# -- transmitter owner and coupling -------------------------------------------------------------------------------

def test_only_one_browser_has_the_transmitter():
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as first, client.websocket_connect("/ws") as second:
            next_event(first, "hello")
            assert next_event(second, "hello")["tx_other"] is False
            connect(first, "tx")
            next_event(second, "tx_owner", other=True)
            first.send_json({"request": "select_mode", "direction": "tx", "mode": "fm", "params": {}})
            next_event(first, "mode")
            second.send_json({"request": "ptt_on"})
            next_event(second, "error", code="tx_owned_elsewhere")
            second.send_json({"request": "tx_take"})
            next_event(second, "tx_owner", other=False)
            next_event(first, "tx_owner", other=True)
            second.send_json({"request": "ptt_on"})
            next_event(second, "keyed")
            first.send_json({"request": "tx_take"})
            next_event(first, "error", code="tx_busy")
            first.send_json({"request": "estop"})  # works from every browser
            next_event(second, "estop")


def test_reading_the_js8_automation_does_not_claim_the_transmitter():
    """Every page asks for the inbox and the status when it loads."""
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as listener, client.websocket_connect("/ws") as operator:
            next_event(listener, "hello")
            next_event(operator, "hello")
            listener.send_json({"request": "js8_auto", "action": "inbox"})
            next_event(listener, "js8_inbox")
            listener.send_json({"request": "js8_auto", "action": "status"})
            next_event(listener, "js8_auto")
            connect(operator, "tx")  # would be refused if the listener owned the transmitter now
            listener.send_json({"request": "js8_auto", "action": "clear_queue"})
            next_event(listener, "error", code="tx_owned_elsewhere")


def test_the_owner_leaving_ends_its_transmission_even_with_others_connected():
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as watcher:
            next_event(watcher, "hello")
            with client.websocket_connect("/ws") as owner:
                next_event(owner, "hello")
                connect(owner, "tx")
                owner.send_json({"request": "select_mode", "direction": "tx", "mode": "fm", "params": {}})
                next_event(owner, "mode")
                owner.send_json({"request": "ptt_on"})
                next_event(owner, "keyed")
            next_event(watcher, "unkeyed")
            next_event(watcher, "tx_owner", other=False)


def test_the_transmitter_follows_the_coupled_receiver_with_its_offset():
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            assert next_event(ws, "hello")["coupling"]["configured"] is False
            connect(ws, "rx", "a")
            connect(ws, "tx")
            ws.send_json({"request": "couple", "coupled": True, "rx": 1, "offset_hz": -7_600_000})
            next_event(ws, "coupling", coupled=True)
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 439_150_000})
            next_event(ws, "tuned", direction="tx", freq_hz=431_550_000)
            ws.send_json({"request": "tune", "direction": "tx", "freq_hz": 438_550_000})  # a new offset
            assert next_event(ws, "coupling")["offset_hz"] == pytest.approx(-600_000)
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 439_000_000})
            next_event(ws, "tuned", direction="tx", freq_hz=438_400_000)


@pytest.mark.parametrize("mode", ["adsb", "wfm"])
def test_the_transmitter_never_follows_into_a_receive_only_mode(mode):
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            connect(ws, "rx", "a")
            connect(ws, "tx")
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 432_600_000})
            next_event(ws, "tuned", direction="tx", freq_hz=432_600_000)
            ws.send_json({"request": "select_mode", "direction": "rx", "mode": mode})
            next_event(ws, "mode", mode=mode, direction="rx")
            if mode == "wfm":  # ADS-B tunes itself when selected
                ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 98_500_000})
                next_event(ws, "tuned", direction="rx")
            time.sleep(0.3)  # the coupling runs as its own task
            with client.websocket_connect("/ws") as other:
                hello = next_event(other, "hello")
            assert hello["rx"]["freq_hz"] != 432_600_000
            assert hello["tx"]["freq_hz"] == 432_600_000


def test_the_coupling_catches_up_after_a_detour_to_meshcore():
    app = app_for()
    with TestClient(app) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            connect(ws, "rx", "a")
            connect(ws, "tx")
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 432_600_000})
            next_event(ws, "tuned", direction="tx", freq_hz=432_600_000)
            for direction in ("rx", "tx"):  # the order the browser uses
                ws.send_json({"request": "select_mode", "direction": direction, "mode": "meshcore"})
                next_event(ws, "mode", mode="meshcore", direction=direction)
            for direction in ("rx", "tx"):
                ws.send_json({"request": "select_mode", "direction": direction, "mode": "fm"})
                next_event(ws, "mode", mode="fm", direction=direction)
            time.sleep(0.3)
            with client.websocket_connect("/ws") as other:
                hello = next_event(other, "hello")
            assert hello["tx"]["freq_hz"] == hello["rx"]["freq_hz"] != 869_618_000


# -- memories, recording, levels ------------------------------------------------------------------------------------

def test_memories_are_kept_on_the_server_and_survive_a_restart(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(str(path))
    entry = store.save_memory({"name": "DB0XYZ", "freq_hz": 439_150_000, "mode": "fm", "offset_hz": -7_600_000,
                               "params": {"ctcss_hz": 88.5}})
    store.save_memory({**entry, "name": "DB0ABC"})
    again = StateStore(str(path))
    assert [m["name"] for m in again.memories] == ["DB0ABC"]
    again.delete_memory(entry["id"])
    assert StateStore(str(path)).memories == []


@pytest.mark.parametrize("bad", [{}, {"name": "", "freq_hz": 1, "mode": "fm"}, {"name": "x", "freq_hz": -1, "mode": "fm"},
                                 {"name": "x", "freq_hz": float("nan"), "mode": "fm"}, {"name": "x", "freq_hz": 1},
                                 {"name": "x" * 41, "freq_hz": 1, "mode": "fm"}])
def test_invalid_memories_are_refused(bad):
    with pytest.raises(ValueError):
        normalize_memory(bad)


def test_memory_requests_reach_every_browser():
    with TestClient(app_for()) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            ws.send_json({"request": "memory_save", "memory": {"name": "Anruf", "freq_hz": 145_500_000, "mode": "fm"}})
            entry = next_event(ws, "memories")["memories"][0]
            ws.send_json({"request": "memory_delete", "id": entry["id"]})
            assert next_event(ws, "memories")["memories"] == []


def tone(seconds: float, rate: int = 16000) -> bytes:
    return (np.sin(np.arange(int(rate * seconds)) * 0.3) * 8000).astype("<i2").tobytes()


def test_recorder_clips_end_with_the_squelch_and_respect_the_limit(tmp_path):
    written = []
    recorder = Recorder(str(tmp_path), max_mb=100, on_clip=written.append)
    recorder.set_mode(1, "squelch")
    for _ in range(10):
        recorder.feed(1, tone(0.1), 16000, 1, {"freq_hz": 145_500_000, "mode": "fm"})
    recorder.tick()
    assert recorder.recording(1)            # the pause is not long enough yet
    recorder._clips[1].last -= 2.0
    recorder.tick()
    assert [e["duration_s"] for e in written] == [1.0]
    entry = recorder.list()[0]
    assert entry["freq_hz"] == 145_500_000 and recorder.path(entry["file"])
    assert recorder.path("../state.json") is None and recorder.path("x.mp3") is None
    recorder.feed(1, tone(0.2), 16000, 1, {"freq_hz": 1, "mode": "fm"})  # a crackle: thrown away
    recorder.finish(1)
    assert len(recorder.list()) == 1
    recorder.max_bytes = 10
    recorder.feed(1, tone(1.0), 16000, 1, {"freq_hz": 1, "mode": "fm"})
    recorder.finish(1)
    assert recorder.list() == []           # the oldest are deleted until the limit holds


def test_recording_over_the_websocket_and_download(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_TRX_RECORDINGS_DIR", str(tmp_path))
    with TestClient(app_for()) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            assert next_event(ws, "hello")["recording_available"] is True
            connect(ws, "rx", "a")
            ws.send_json({"request": "select_mode", "direction": "rx", "mode": "fm", "params": {}})
            next_event(ws, "mode")
            ws.send_json({"request": "record", "rx": 1, "mode": "manual"})
            next_event(ws, "record", mode="manual")
            time.sleep(1.2)
            ws.send_json({"request": "record", "rx": 1, "mode": "off"})
            clips = next_event(ws, "clips")["clips"]
            assert clips[0]["mode"] == "fm" and clips[0]["duration_s"] > 0.5
            response = client.get(f"/clips/{clips[0]['file']}")
            assert response.status_code == 200 and len(response.content) > 1000
            client.cookies.clear()
            assert client.get(f"/clips/{clips[0]['file']}").status_code == 401


def test_data_levels_change_waterfall_and_audio():
    with TestClient(app_for()) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            next_event(ws, "hello")
            ws.send_json({"request": "set_level", "level": "eco"})
            next_event(ws, "level", level="eco")
            connect(ws, "rx", "a")
            ws.send_json({"request": "select_mode", "direction": "rx", "mode": "wfm", "params": {}})
            next_event(ws, "mode")
            row = protocol.decode_spectrum_row(next_frame(ws, protocol.BinaryFrameType.SPECTRUM_ROW))
            assert len(row["row"]) == 512
            audio = protocol.decode_rx_audio(next_frame(ws, protocol.BinaryFrameType.RX_AUDIO))  # stereo off
            assert audio["channels"] == 1 and audio["sample_rate_hz"] == 16000
            ws.send_json({"request": "view", "spectrum": [], "audio": [1]})
            ws.send_json({"request": "ping", "t": 1})
            next_event(ws, "pong", t=1)
            for _ in range(20):  # only audio from now on
                data = ws.receive().get("bytes")
                assert data is None or data[0] != protocol.BinaryFrameType.SPECTRUM_ROW


def test_waterfall_rows_are_thinned_to_the_level():
    from web_trx.client import Client

    client = Client(None)
    client.level = "eco"   # 8 rows/s from a source of 30 rows/s
    sent = sum(client.wants_row(1, 30.0) for _ in range(300))
    assert 78 <= sent <= 82
    client.level = "min"
    assert not client.wants_row(1, 30.0)


def test_fallback_audio_is_reduced_per_level():
    stereo = np.array([100, 300] * 480, dtype="<i2").tobytes()
    assert profiles.reduce_pcm(stereo, 48000, 2, profiles.LEVELS["full"]) == (stereo, 48000, 2)
    pcm, rate, channels = profiles.reduce_pcm(stereo, 48000, 2, profiles.LEVELS["min"])
    assert (rate, channels) == (8000, 1)
    assert np.all(np.frombuffer(pcm, dtype="<i2") == 200)


# -- WebRTC ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer_fails", [True, False])
async def test_browser_dropped_while_its_audio_connection_is_set_up(monkeypatch, answer_fails):
    """The liveness check gives up on a browser during its offer: the peer is closed, no answer and no error follow."""
    peers = []

    class SlowPeer:
        def __init__(self, profile, on_mic):
            self.closes = 0
            self.closed = asyncio.Event()
            peers.append(self)

        async def answer(self, sdp):
            await self.closed.wait()
            if answer_fails:
                raise RuntimeError("RTCPeerConnection is closed")
            return "answer"

        async def close(self):
            self.closes += 1
            self.closed.set()

    monkeypatch.setattr(rtc, "AVAILABLE", True)
    monkeypatch.setattr(rtc, "Peer", SlowPeer)
    manager, client, sent = SessionManager(SimBackend()), Client(None), []
    client.send_json = sent.append
    offer = asyncio.create_task(manager._dispatch_client("rtc_offer", {"sdp": "offer"}, client))
    await asyncio.sleep(0)
    await manager._release(client)
    await offer
    assert client.rtc is None and sent == []
    assert peers[0].closes == 2  # again after answer(): it may have opened something after the first time


async def test_failed_audio_offer_is_reported_and_leaves_no_peer(monkeypatch):
    closed = []

    class BrokenPeer:
        def __init__(self, profile, on_mic):
            pass

        async def answer(self, sdp):
            raise ValueError("bad offer")

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(rtc, "AVAILABLE", True)
    monkeypatch.setattr(rtc, "Peer", BrokenPeer)
    manager, client = SessionManager(SimBackend()), Client(None)
    with pytest.raises(ValueError, match="bad offer"):
        await manager._dispatch_client("rtc_offer", {"sdp": "offer"}, client)
    assert client.rtc is None and closed == [True]


@pytest.mark.skipif(not rtc.AVAILABLE, reason="aiortc not installed")
def test_playout_buffer_waits_plays_and_ends():
    buffer = rtc.PlayoutBuffer()
    assert buffer.pop() is None
    buffer.push(np.ones((1000, 2), dtype=np.int16))
    assert buffer.pop() is None        # still collecting
    buffer.push(np.ones((1000, 2), dtype=np.int16))
    assert buffer.pop().shape == (960, 2)
    assert buffer.pop().shape == (960, 2)
    last = buffer.pop()
    assert last[:80].any() and not last[80:].any()
    assert buffer.pop() is None


@pytest.mark.skipif(not rtc.AVAILABLE, reason="aiortc not installed")
async def test_webrtc_carries_receive_audio_and_the_microphone():
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCRtpSender, RTCSessionDescription
    from aiortc.mediastreams import AudioStreamTrack

    heard: list[int] = []

    async def on_mic(pcm16: bytes, rate: int) -> None:
        assert rate == 48000
        heard.append(len(pcm16) // 2)

    peer = rtc.Peer(lambda: profiles.LEVELS["eco"], on_mic)
    browser = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    received: dict[int, list] = {1: [], 2: []}
    readers = []

    @browser.on("track")
    def on_track(track):
        number = len(readers) + 1

        async def read():
            while True:
                frame = await track.recv()
                received[number].append(np.abs(frame.to_ndarray()).max())

        readers.append(asyncio.ensure_future(read()))

    for _ in range(2):
        browser.addTransceiver("audio", direction="recvonly")
    browser.addTransceiver(AudioStreamTrack(), direction="sendonly")  # a silent microphone
    await browser.setLocalDescription(await browser.createOffer())
    answer = await peer.answer(browser.localDescription.sdp)
    await browser.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
    try:
        for _ in range(100):
            if peer.connected:
                break
            await asyncio.sleep(0.05)
        assert peer.connected
        loud = (np.sin(np.arange(1600) * 0.3) * 12000).astype("<i2").tobytes()
        for _ in range(12):  # 1.2 s of tone for receiver 1 only
            peer.feed(1, loud, 16000, 1)
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.4)
        assert max(received[1]) > 4000, "receiver 1 hears the tone"
        assert max(received[2]) < 500, "receiver 2 stays silent"
        assert sum(heard) > 24000, "the microphone arrives"
        assert RTCRtpSender  # imported for the codec list in rtc.py
    finally:
        for reader in readers:
            reader.cancel()
        await peer.close()
        await browser.close()


# -- a radio that is tuned by hand (AIOC) -------------------------------------------------------------------------

def test_a_radio_keeps_its_own_frequency_and_couples_only_with_a_radio(monkeypatch):
    monkeypatch.setenv("WEB_TRX_SIM_AIOC", "1")
    backend = SimBackend()
    with TestClient(app_for(backend)) as client:
        login(client)
        with client.websocket_connect("/ws") as ws:
            hello = next_event(ws, "hello")
            assert ["aioc", "AIOC (Funkgerät)"] in hello["device_types"]["tx"]
            assert hello["features"]["tx_device_caps"]["aioc"] == {"frequency_range_hz": None, "power": False, "prepare": False}
            connect(ws, "tx")  # an SDR as transmitter, a radio as receiver
            ws.send_json({"request": "tune", "direction": "tx", "freq_hz": 2_400_100_000})
            next_event(ws, "tuned", direction="tx", freq_hz=2_400_100_000)
            ws.send_json({"request": "connect", "direction": "rx", "device_type": "aioc"})
            next_event(ws, "connected", direction="rx")
            ws.send_json({"request": "couple", "coupled": True, "rx": 1, "offset_hz": 0})
            ws.send_json({"request": "tune", "direction": "rx", "freq_hz": 145_600_000})
            next_event(ws, "tuned", direction="rx", freq_hz=145_600_000)
            time.sleep(0.3)
            assert backend.snapshot()["tx"]["freq_hz"] == 2_400_100_000  # the SDR did not follow the radio's dial
            ws.send_json({"request": "connect", "direction": "tx", "device_type": "aioc"})
            next_event(ws, "tuned", direction="tx", freq_hz=145_600_000)  # now both are the radio: they couple
            ws.send_json({"request": "select_mode", "direction": "tx", "mode": "fm", "params": {"ctcss_hz": 88.5}})
            next_event(ws, "mode", direction="tx", mode="fm")
            assert backend.snapshot()["tx"]["mode_params"] == {}
            ws.send_json({"request": "select_mode", "direction": "tx", "mode": "ssb", "params": {}})
            next_event(ws, "error", request="select_mode")
