"""faction-btguard: Bluetooth watchdog ladder, kernel-log detection and sysfs readers."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from faction import btguard as bg  # noqa: E402

GOOD = dict(bluez=True, adapter="/org/bluez/hci0", powered=True, hcis=["hci0"], usb_present=True)


def obs(**kw):
    o = bg.Obs(**{**GOOD, **kw})
    return o


def walk(ladder, o, start=0.0, until=2000.0, step=1.0):
    out, t = [], start
    while t < until:
        a = ladder.decide(o, t)
        if a:
            out.append((t, a))
        t += step
    return out


def test_healthy_does_nothing():
    assert walk(bg.Ladder(), obs(), until=100) == []


def test_unpowered_adapter_climbs_the_ladder_with_backoff():
    acts = walk(bg.Ladder(), obs(powered=False), until=400)
    names = [a for _, a in acts]
    assert names[:4] == ["power", "restart", "reset", "restart"]
    assert acts[0][0] >= bg.GRACE_S                    # blips are left to BlueZ/paird
    # after a full round it backs off and skips "power"
    assert names[4:6] == ["restart", "reset"]
    assert acts[4][0] - acts[3][0] >= bg.BACKOFF_S[0]


def test_soft_block_is_unblocked_first():
    l = bg.Ladder()
    o = obs(powered=False, soft_blocked=[Path("/sys/class/rfkill/rfkill0")])
    assert walk(l, o, until=6)[0][1] == "unblock"


def test_hard_block_is_left_alone():
    assert walk(bg.Ladder(), obs(powered=False, hard_blocked=True), until=200) == []


def test_machine_without_bluetooth_is_left_alone():
    assert walk(bg.Ladder(), obs(adapter=None, powered=False, hcis=[], usb_present=False)) == []


def test_controller_that_vanished_is_reset():
    l = bg.Ladder()
    l.decide(obs(), 0)
    names = [a for _, a in walk(l, obs(adapter=None, powered=False, hcis=[], usb_present=False),
                                start=1, until=60)]
    assert names[:2] == ["restart", "reset"]          # no adapter: "power" is skipped


def test_bluetoothd_down_is_restarted():
    assert walk(bg.Ladder(), obs(bluez=False, adapter=None, powered=False), until=6)[0][1] == "restart"


def test_kernel_reset_failure_forces_usb_reset_even_if_bluez_says_powered():
    l = bg.Ladder()
    assert l.decide(obs(), 0) is None
    assert l.kernel_line("Bluetooth: hci0: BCM: Reset failed (-110)", 1)
    assert l.decide(obs(), 1) == "reset"              # no grace: the controller is dead
    assert l.decide(obs(), 30) is None                # back to normal once it answers


def test_tx_timeouts_need_several_in_a_row():
    l = bg.Ladder()
    line = "Bluetooth: hci0: command 0x0c03 tx timeout"
    assert not l.kernel_line(line, 0)
    assert not l.kernel_line(line, 100)               # old one expired
    assert not l.kernel_line(line, 110)
    assert l.kernel_line(line, 120)
    assert not l.kernel_line("usb 1-3: new full-speed USB device", 121)


def test_recovers_and_starts_over():
    l = bg.Ladder()
    walk(l, obs(powered=False), until=20)
    assert l.step > 0
    walk(l, obs(), start=20, until=20 + bg.HEALTHY_RESET_S + 2)
    assert l.step == 0


def _w(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_sysfs_readers(tmp_path):
    rf = tmp_path / "rfkill"
    _w(rf / "rfkill0" / "type", "wlan\n"); _w(rf / "rfkill0" / "soft", "1\n"); _w(rf / "rfkill0" / "hard", "0\n")
    _w(rf / "rfkill1" / "type", "bluetooth\n"); _w(rf / "rfkill1" / "soft", "1\n"); _w(rf / "rfkill1" / "hard", "0\n")
    soft, hard = bg.read_rfkill(rf)
    assert soft == [rf / "rfkill1"] and not hard

    bt = tmp_path / "bluetooth"
    (bt / "hci0").mkdir(parents=True); (bt / "hci0:256").mkdir()
    assert bg.read_hcis(bt) == ["hci0"]

    usb = tmp_path / "usb"
    for name, cls in (("1-3:1.0", "e0"), ("1-3:1.1", "e0"), ("1-4:1.0", "03")):
        _w(usb / name / "bInterfaceClass", cls + "\n")
        _w(usb / name / "bInterfaceSubClass", "01\n")
        _w(usb / name / "bInterfaceProtocol", "01\n")
    (usb / "1-3").mkdir()
    assert bg.bt_usb_devices(usb) == [usb / "1-3"]


def test_tick_runs_repairs(tmp_path, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(bg.asyncio, "sleep", lambda s: real_sleep(0))
    rf = tmp_path / "rfkill"
    _w(rf / "rfkill1" / "type", "bluetooth"); _w(rf / "rfkill1" / "soft", "1"); _w(rf / "rfkill1" / "hard", "0")
    usb = tmp_path / "usb"
    for f, v in (("bInterfaceClass", "e0"), ("bInterfaceSubClass", "01"), ("bInterfaceProtocol", "01")):
        _w(usb / "1-3:1.0" / f, v)
    _w(tmp_path / "ports" / "usb1-port3" / "disable", "0")
    (usb / "1-3").mkdir(exist_ok=True)
    (usb / "1-3" / "port").symlink_to(tmp_path / "ports" / "usb1-port3")
    ran = []

    async def run(cmd):
        ran.append(cmd)
        return 0
    t = [0.0]
    g = bg.Guard(run=run, clock=lambda: t[0], sys_rfkill=rf, sys_bt=tmp_path / "bt", sys_usb=usb,
                 bluez_state=tmp_path / "lib")
    state = {"v": (True, "/org/bluez/hci0", False)}

    async def bluez():
        return state["v"]
    g._bluez_state = bluez

    async def go():
        t[0] = 10
        assert await g.tick() == "unblock"
        assert (rf / "rfkill1" / "soft").read_text() == "0"
        state["v"] = (False, None, False)
        t[0] = 20
        assert await g.tick() == "restart"
        assert ran == [["systemctl", "restart", "bluetooth.service"]]
        g.ladder.kernel_line("Bluetooth: hci0: BCM: Reset failed (-110)", 21)
        t[0] = 40
        state["v"] = (True, "/org/bluez/hci0", True)
        assert await g.tick() == "reset"
        assert (tmp_path / "ports" / "usb1-port3" / "disable").read_text() == "0"
        assert ran[-1][0] == "systemctl"                  # no btusb reload: the port cycle worked
        # A chip whose firmware is hung: stop after MAX_RESETS, don't keep hammering it.
        for _ in range(bg.MAX_RESETS + 3):
            await g._do_reset(None)
        assert g.resets > bg.MAX_RESETS
    asyncio.run(go())


def test_known_controller(tmp_path):
    assert not bg.known_controller(tmp_path / "missing")
    (tmp_path / "lib" / "98:01:A7:9B:FE:1A").mkdir(parents=True)
    assert bg.known_controller(tmp_path / "lib")
    # boot where the chip never showed up at all: still repaired, because it existed before
    l = bg.Ladder()
    acts = walk(l, obs(adapter=None, powered=False, hcis=[], usb_present=False, known=True), until=60)
    assert [a for _, a in acts][:2] == ["restart", "reset"]


def test_shutdown_closes_controller(tmp_path):
    drv = tmp_path / "btusb"
    for n in ("1-3:1.2", "1-3:1.3"):
        (drv / n).mkdir(parents=True)
    g = bg.Guard(btusb=drv)
    powered = []

    async def bluez():
        return True, "/org/bluez/hci0", True

    async def setp(a, on, timeout=10.0):
        powered.append(on)
    g._bluez_state, g._set_powered = bluez, setp
    asyncio.run(g.shutdown())
    assert powered == [False]
    assert (drv / "unbind").read_text() == "1-3:1.3"   # last write wins in a plain file
