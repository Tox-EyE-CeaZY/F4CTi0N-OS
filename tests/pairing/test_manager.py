import asyncio
import json

import pytest

from faction.pairing import manager as m
from fakes import FakeBT


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(m, "SETTLE_S", 0.01)


def setup(fail=()):
    bt, clk = FakeBT(fail), Clock()
    mgr = m.PairingManager(bt, {"pairing.rssi_threshold": -60}, clock=clk)
    ev = {"paired": [], "failed": [], "states": []}
    mgr.on_paired = lambda a, n, k: ev["paired"].append((a, n, k))
    mgr.on_failed = lambda a, r: ev["failed"].append((a, r))
    mgr.on_state = lambda js: ev["states"].append(json.loads(js)["state"])
    return bt, clk, mgr, ev


def feed(bt, clk, n, addr, rssi, times=3, **props):
    for _ in range(times):
        clk.t += 0.3
        path = bt.see(n, addr, rssi, **props)
    return path


def run(coro):
    return asyncio.run(coro)


def test_pairs_nearest_gamepad_not_headphones():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        assert bt.discovering
        feed(bt, clk, "A", "AA", -45, Name="AirPods", Icon="audio-headphones")
        feed(bt, clk, "B", "BB", -55, Name="Xbox Wireless Controller", Appearance=0x03C4)
        feed(bt, clk, "C", "CC", -48, Name="DualSense Wireless Controller", Class=0x002508)
        await asyncio.sleep(0.05)
        assert ev["paired"] == [("CC", "DualSense Wireless Controller", "gamepad")]
        assert mgr.state == m.IDLE and not bt.discovering
    run(go())


def test_far_device_not_autopaired_but_listed():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        feed(bt, clk, "B", "BB", -75, Name="Xbox Wireless Controller")
        await asyncio.sleep(0.05)
        assert ev["paired"] == []
        snap = mgr.snapshot()
        assert snap["candidates"][0]["address"] == "BB" and not snap["candidates"][0]["near"]
        assert await mgr.pair_address("BB")   # user picks it from the list
    run(go())


def test_failure_blocks_and_keeps_seeking():
    async def go():
        bt, clk, mgr, ev = setup(fail={"/org/bluez/hci0/dev_B"})
        await mgr.start_seeking("boot")
        feed(bt, clk, "B", "BB", -40, Name="Xbox Wireless Controller")
        await asyncio.sleep(0.05)
        assert ev["failed"] and bt.removed == ["/org/bluez/hci0/dev_B"]
        assert mgr.state == m.SEEKING
        feed(bt, clk, "B", "BB", -40, Name="Xbox Wireless Controller")
        await asyncio.sleep(0.05)
        assert ev["paired"] == []         # blocked for FAIL_BLOCK_S
    run(go())


def test_not_in_pairing_mode_skipped():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        feed(bt, clk, "B", "BB", -40, Name="Siri Remote", AdvertisingFlags=bytes([0x04]))
        await asyncio.sleep(0.05)
        assert ev["paired"] == []
    run(go())


def test_auto_seek_on_no_input_and_stop_on_input():
    async def go():
        bt, clk, mgr, ev = setup()
        mgr.update_inputs(0)
        clk.t += m.NO_INPUT_GRACE_S + 0.1
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.SEEKING and mgr.reason == "boot"
        mgr.update_inputs(1)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
        # device lost later -> "lost"
        mgr.update_inputs(0)
        clk.t += m.NO_INPUT_GRACE_S + 0.1
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.reason == "lost"
    run(go())


def test_dismiss_is_respected_until_inputs_change():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        await mgr.stop_seeking()
        clk.t += 100
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
    run(go())


def test_ir_activity_counts_as_input():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        mgr.note_ir_activity()
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
    run(go())


def test_user_seek_keeps_going_after_pair():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("user")
        feed(bt, clk, "B", "BB", -40, Name="Xbox Wireless Controller")
        await asyncio.sleep(0.05)
        assert ev["paired"] and mgr.state == m.SEEKING
        await mgr.stop_seeking()
    run(go())


def test_agent_only_allows_own_pairing():
    bt, clk, mgr, ev = setup()
    bt.devices["/x"] = {"Trusted": False}
    bt.devices["/y"] = {"Trusted": True}
    assert not mgr.agent_allows("/x")
    assert mgr.agent_allows("/y")
    mgr.pairing_path = "/x"
    assert mgr.agent_allows("/x")


def test_connect_failure_after_bond_keeps_pairing():
    # Pair() made the bond, only the first Connect failed: the bond must survive (removing it
    # is what leaves a remote blinking red after the next reboot).
    async def go():
        bt, clk, mgr, ev = setup()
        bt.connect_fail.add("/org/bluez/hci0/dev_R")
        await mgr.start_seeking("boot")
        feed(bt, clk, "R", "RR", -40, Name="Xbox Wireless Controller")
        await asyncio.sleep(0.05)
        assert bt.removed == []
        assert ev["failed"] == [] and ev["paired"] and ev["paired"][0][0] == "RR"
        assert mgr.state == m.IDLE
    run(go())


def test_adapter_powered_on_when_idle():
    # Paired remotes reconnect only to a powered adapter; paird powers it at startup even when
    # it isn't searching, without making it pairable.
    async def go():
        bt, clk, mgr, ev = setup()
        mgr._on_adapter(True)
        await asyncio.sleep(0)
        assert bt.powered == [False]
    run(go())


def test_bridged_remote_counts_as_input():
    # The Siri Remote has no evdev node; inputd reports it and paird must not nag for a remote.
    async def go():
        bt, clk, mgr, ev = setup()
        mgr.bridged_inputs = 1
        for _ in range(5):
            clk.t += 2
            mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
    run(go())


def _bond(bt, n="R", name="onn Remote", connected=False):
    path = f"/org/bluez/hci0/dev_{n}"
    bt.devices[path] = {"Address": n * 2, "Name": name, "Paired": True, "Bonded": True,
                        "Trusted": True, "Connected": connected}
    return path


def test_sleeping_paired_remote_does_not_nag_later():
    # BLE remotes drop the link when idle and reconnect on a key press: no "looking for remotes"
    # overlay (and no discovery) over whatever is playing.
    async def go():
        bt, clk, mgr, ev = setup()
        mgr.bt_ok = True
        _bond(bt)
        mgr.update_inputs(1)
        for _ in range(60):
            clk.t += 2
            mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE and not bt.discovering
    run(go())


def test_paired_remote_gets_longer_grace_at_boot():
    async def go():
        bt, clk, mgr, ev = setup()
        mgr.bt_ok = True
        _bond(bt)
        mgr.update_inputs(0)
        clk.t += m.NO_INPUT_GRACE_S + 1
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
        clk.t += m.BONDED_BOOT_GRACE_S
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.SEEKING and mgr.reason == "boot"
    run(go())


def test_connected_remote_counts_before_its_input_node_appears():
    async def go():
        bt, clk, mgr, ev = setup()
        await mgr.start_seeking("boot")
        _bond(bt, connected=True)
        mgr.update_inputs(0)
        await asyncio.sleep(0)
        assert mgr.state == m.IDLE
    run(go())


def test_paired_headphones_are_not_a_remote():
    async def go():
        bt, clk, mgr, ev = setup()
        mgr.bt_ok = True
        _bond(bt, "H", "WH-1000XM4", connected=True)
        assert mgr.bonded_inputs() == (0, 0)
    run(go())


def test_adapter_switched_off_is_switched_back_on(monkeypatch):
    async def go():
        monkeypatch.setattr(m, "REPOWER_DELAY_S", 0.01)
        bt, clk, mgr, ev = setup()
        mgr._on_powered(False)
        assert mgr.bt_ok is False
        await asyncio.sleep(0.05)
        assert bt.powered == [False]
    run(go())
