"""One HackRF as receiver and transmitter: the two take turns (web_trx/half_duplex.py). No hardware."""

from __future__ import annotations

import asyncio

import pytest

from web_trx import modes, pluto_path

pluto_path.ensure_importable()
radio_backend = pytest.importorskip("web_trx.radio_backend")

from gnuradio import blocks, gr

from web_trx import half_duplex
from web_trx.session import SessionError


class Rig:
    """Which flowgraph would have the HackRF open, in order."""

    def __init__(self, backend, monkeypatch):
        self.log = []
        self.holder = set()
        rig = self

        class OnAirSink(gr.hier_block2):
            def __init__(self):
                gr.hier_block2.__init__(self, "sink", gr.io_signature(1, 1, gr.sizeof_gr_complex), gr.io_signature(0, 0, 0))
                self.throttle = blocks.throttle(gr.sizeof_gr_complex, 48_000)
                self.null = blocks.null_sink(gr.sizeof_gr_complex)
                self.connect(self, self.throttle, self.null)

        class FakeHackRF(half_duplex.HackRFDevice):
            def build_sink(self):
                assert "rx" not in rig.holder, "the receiver still has the HackRF"
                rig.holder.add("tx")
                rig.log.append("tx open")
                return OnAirSink()

            def set_frequency(self, freq_hz):
                self.frequency_hz = freq_hz

            def set_power(self, stage_name, value):
                pass

            def post_unkey(self):
                pass

            def force_safe_state(self):
                if "tx" in rig.holder:
                    rig.holder.discard("tx")
                    rig.log.append("tx closed")

            @staticmethod
            def probe_with_timeout(connection, timeout_s=5.0):
                assert not rig.holder, "probing would take the HackRF away from its user"

        class FakeRxFlowgraph:
            def __init__(self):  # like the real one, it runs at the rate asked for
                self.sample_rate = (backend._rx_sample_rate(backend.rx.mode)
                                    or radio_backend.rx_devices.DEVICE_REGISTRY["hackrf"].default_sample_rate_hz)

            def shutdown(self):
                rig.holder.discard("rx")
                rig.log.append("rx closed")

            shutdown_safe = shutdown

        async def select_rx(mode, params):
            if backend._hd_on_air:
                return
            await backend._teardown_rx()
            assert "tx" not in rig.holder, "the transmitter still has the HackRF"
            rig.holder.add("rx")
            rig.log.append("rx open")
            backend.rx.tb, backend.rx.mode, backend.rx.mode_params = FakeRxFlowgraph(), mode, dict(params)

        monkeypatch.setitem(radio_backend.tx_devices.DEVICE_REGISTRY, "hackrf", FakeHackRF)
        monkeypatch.setattr(radio_backend.rx_devices.DEVICE_REGISTRY["hackrf"], "probe_with_timeout",
                            staticmethod(lambda *_: None))
        monkeypatch.setattr(backend, "_select_rx_mode", select_rx)


async def _hackrf_only(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_TRX_SETTINGS_PATH", str(tmp_path / "settings.json"))
    backend = radio_backend.GnuRadioBackend()
    events = []

    async def emit_event(name, fields):
        events.append(name)

    async def ignore(_frame):
        pass

    backend.bind(emit_event, ignore, ignore)
    backend._loop = asyncio.get_running_loop()
    rig = Rig(backend, monkeypatch)
    await backend.connect("rx", "hackrf", "abc")
    await backend.select_mode("rx", "fm", modes.normalize_params("rx", "fm", {}))
    await backend.connect("tx", "hackrf", "abc")
    backend.tx.freq_hz = 433_450_000.0
    await backend.select_mode("tx", "fm", modes.normalize_params("tx", "fm", {}))
    return backend, events, rig


async def test_the_receiver_keeps_the_hackrf_until_ptt_and_gets_it_back(tmp_path, monkeypatch):
    backend, events, rig = await _hackrf_only(tmp_path, monkeypatch)
    try:
        assert rig.holder == {"rx"} and rig.log == ["rx open"]
        assert isinstance(backend.tx.tb.device, half_duplex.ParkedHackRF)
        await backend.ptt(True)
        assert backend.keyed and rig.holder == {"tx"}
        assert backend.snapshot()["rx"]["paused"]
        await backend.ptt(False)
        assert not backend.keyed and rig.holder == {"rx"}
        order = [step for i, step in enumerate(rig.log) if i == 0 or step != rig.log[i - 1]]  # unkeying rebuilds the sink
        assert order == ["rx open", "rx closed", "tx open", "tx closed", "rx open"]
        assert isinstance(backend.tx.tb.device, half_duplex.ParkedHackRF)
        assert events.count("rx_paused") == 2 and "keyed" in events and "unkeyed" in events
    finally:
        await backend.shutdown()


async def test_a_release_while_the_hackrf_changes_hands_does_not_transmit(tmp_path, monkeypatch):
    backend, events, rig = await _hackrf_only(tmp_path, monkeypatch)
    try:
        press = asyncio.create_task(backend.ptt(True))
        while not backend._hd_on_air:
            await asyncio.sleep(0)
        await backend.ptt(False)
        await press
        assert not backend.keyed and "keyed" not in events
        assert rig.holder == {"rx"}
    finally:
        await backend.shutdown()


async def test_estop_gives_the_hackrf_back_to_the_receiver(tmp_path, monkeypatch):
    backend, _events, rig = await _hackrf_only(tmp_path, monkeypatch)
    try:
        await backend.ptt(True)
        await backend.estop()
        for _ in range(100):
            if rig.holder == {"rx"}:
                break
            await asyncio.sleep(0.02)
        assert not backend.keyed and rig.holder == {"rx"}
        assert backend.tx.tb is None  # the operator arms the transmitter again, as after any E-STOP
    finally:
        await backend.shutdown()


async def test_without_the_receiver_the_transmitter_has_the_real_device(tmp_path, monkeypatch):
    backend, _events, rig = await _hackrf_only(tmp_path, monkeypatch)
    try:
        await backend.disconnect("rx")
        assert rig.holder == {"tx"}
        assert not isinstance(backend.tx.tb.device, half_duplex.ParkedHackRF)
        await backend.connect("rx", "hackrf", "abc")
        assert isinstance(backend.tx.tb.device, half_duplex.ParkedHackRF) and not rig.holder
    finally:
        await backend.shutdown()


async def test_a_series_is_refused_on_a_shared_hackrf(tmp_path, monkeypatch):
    backend, _events, _rig = await _hackrf_only(tmp_path, monkeypatch)
    try:
        if "ft8" not in backend.features()["tx_modes"]:
            pytest.skip("FT8 is not available")
        await backend.select_mode("tx", "ft8", modes.normalize_params("tx", "ft8", {}))
        with pytest.raises(SessionError, match="one HackRF"):
            await backend.ptt(True)
        assert not backend.keyed
    finally:
        await backend.shutdown()
