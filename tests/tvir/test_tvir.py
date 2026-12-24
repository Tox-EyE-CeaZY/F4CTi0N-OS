import asyncio
import json

import pytest

from faction.tvir import core
from faction.tvir.core import CODE, CONTROL, EVENT, KEY_ID, SERVICE, Remote, Store, nec, table_writes

pytest.importorskip("dbus_fast")
from dbus_fast import Message, MessageType, Variant  # noqa: E402

from faction.tvir import daemon as dmod  # noqa: E402

ADDR = "E8:DF:24:A9:83:EF"
DEV = "/org/bluez/hci0/dev_E8_DF_24_A9_83_EF"
SVC = DEV + "/service0040"
CH = {CONTROL: SVC + "/char0041", KEY_ID: SVC + "/char0043", CODE: SVC + "/char0045", EVENT: SVC + "/char0047"}


def test_nec_matches_googles_lg_layout():
    code = nec(0x04, 0xC4)
    assert len(code) == 152 and code[:2] == b"\x03\x21"
    assert nec(0x04, 0xC4) != nec(0x04, 0xC5)
    w = table_writes("off")
    assert [x[0] for x in w] == [CONTROL, KEY_ID, CODE, CONTROL]
    assert w[0][1] == b"\x01" and w[-1][1] == b"\x00" and w[1][1] == b"\x00\x1a" and w[2][1] == nec(4, 0xC5)


def test_remote_reports_what_it_holds():
    r = Remote(ADDR)
    assert r.press() == "power" and r.needs_write() == "off"     # unknown: plain power, then write Off
    r.written("off")
    assert r.press() == "tv_off" and r.needs_write() is None
    r.desired = "on"
    assert r.needs_write() == "on"
    r.written("on")
    assert r.press() == "tv_on"
    r.lost()
    assert r.press() == "power"


def test_store_survives_restart(tmp_path):
    st = Store(tmp_path / "s.json")
    st.save({ADDR: Remote(ADDR, "on", "on")}, "on")
    again = st.load()
    assert again[ADDR].stored == "on" and st.desired() == "on"
    (tmp_path / "s.json").write_text("garbage")
    assert st.load() == {} and st.desired() is None


def objects(connected=True):
    o = {DEV: {"org.bluez.Device1": {"Address": ADDR, "Name": "Onn-Remote", "Connected": Variant("b", connected),
                                      "ServicesResolved": Variant("b", connected)}},
         SVC: {"org.bluez.GattService1": {"UUID": SERVICE, "Device": DEV}}}
    for uuid, p in CH.items():
        o[p] = {"org.bluez.GattCharacteristic1": {"UUID": uuid, "Service": SVC}}
    return o


class FakeDaemon(dmod.Daemon):
    def __init__(self, tmp_path, connected=True, fail_writes=False):
        self.calls, self.injected = [], []
        self._objs, self.fail_writes = objects(connected), fail_writes

        async def inject(a):
            self.injected.append(a)
        super().__init__(None, Store(tmp_path / "state.json"), inject=inject)

    async def _call(self, dest, path, iface, member, sig="", body=()):
        self.calls.append((path, member, list(body)))
        if member == "GetManagedObjects":
            return [self._objs]
        if member == "WriteValue" and self.fail_writes:
            raise RuntimeError("org.bluez.Error.Failed: Not connected")
        if member in ("Connect", "Disconnect"):
            raise AssertionError("must never connect or disconnect the remote")
        return []

    def writes(self):
        return [(p, bytes(b[0])) for p, m, b in self.calls if m == "WriteValue"]


def sig(path, iface, member, signature, body):
    return Message.new_signal(path, iface, member, signature, body)


def changed(path, iface, props):
    return sig(path, "org.freedesktop.DBus.Properties", "PropertiesChanged", "sa{sv}as", [iface, props, []])


async def settle(d):
    for _ in range(20):
        await asyncio.sleep(0)
    while d._tasks:
        await asyncio.gather(*list(d._tasks))


def run(coro):
    return asyncio.run(coro)


def test_first_connect_writes_off_and_press_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)

    async def go():
        d = FakeDaemon(tmp_path)
        await d.scan()
        await settle(d)
        assert ("%s" % CH[EVENT], "StartNotify", []) in d.calls
        assert d.writes()[2] == (CH[CODE], nec(4, 0xC5)) and d.remotes[ADDR].stored == "off"
        d.handle(changed(CH[EVENT], "org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"\x00\x00\x1a")}))
        d.handle(changed(CH[EVENT], "org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"\x01\x00\x1a")}))
        await settle(d)
        assert d.injected == ["tv_off"]                         # down only; up ignored
        n = len(d.writes())
        assert d.set_next("on")
        await settle(d)
        assert d.writes()[n + 2] == (CH[CODE], nec(4, 0xC4)) and d.remotes[ADDR].stored == "on"
        d.handle(changed(CH[EVENT], "org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"\x00\x00\x1a")}))
        await settle(d)
        assert d.injected[-1] == "tv_on"
        assert json.loads((tmp_path / "state.json").read_text())["remotes"][ADDR]["stored"] == "on"
    run(go())


async def _nosleep(*_a, **_k):
    return None


def test_asleep_remote_waits_for_its_next_press(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)

    async def go():
        Store(tmp_path / "state.json").save({ADDR: Remote(ADDR, "off", "off")}, "off")
        d = FakeDaemon(tmp_path, connected=False)
        await d.scan()
        d.set_next("on")                                        # e.g. idle screen-off: remote asleep
        await settle(d)
        assert d.writes() == [] and d.remotes[ADDR].stored == "off"
        d.handle(changed(DEV, "org.bluez.Device1", {"Connected": Variant("b", True),
                                                    "ServicesResolved": Variant("b", True)}))
        d.handle(changed(CH[EVENT], "org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"\x00\x00\x1a")}))
        await settle(d)
        assert d.injected == ["tv_off"]                         # it really sent Off: the shell believes that
        assert d.remotes[ADDR].stored == "on"                   # and the rewrite happened while it was awake
    run(go())


def test_failed_write_keeps_old_code_unless_table_was_cleared(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)

    async def go():
        Store(tmp_path / "state.json").save({ADDR: Remote(ADDR, "off", "on")}, "on")
        d = FakeDaemon(tmp_path, fail_writes=True)
        await d.scan()
        await settle(d)
        assert d.remotes[ADDR].stored == "off"                  # first write failed: nothing was cleared
    run(go())


def test_bluetooth_power_means_table_lost_and_unpair_forgets(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)

    async def go():
        Store(tmp_path / "state.json").save({ADDR: Remote(ADDR, "off", "off")}, "off")
        d = FakeDaemon(tmp_path, connected=False)
        await d.scan()
        d.handle(sig("/org/faction/Input", "org.faction.Input", "Action", "ss",
                     ["power", "bluetooth-0000:0000-e8-df-24-a9-83-ef"]))
        assert d.remotes[ADDR].stored is None
        d.remotes[ADDR].written("off")
        d.handle(sig("/", "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", "oas",
                     [DEV, ["org.bluez.Device1"]]))
        assert d.remotes[ADDR].stored is None and ADDR not in d.links
    run(go())


def test_stopping_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)

    async def go():
        d = FakeDaemon(tmp_path)
        await d.stop()
        await d.scan()
        await settle(d)
        assert d.writes() == []
    run(go())


def test_onn_hook_script_passes_next(tmp_path):
    import os
    import subprocess
    from pathlib import Path
    hook = Path(__file__).resolve().parents[2] / "image/files/usr/libexec/faction/tv-power.d/onn"
    fake = tmp_path / "busctl"
    log = tmp_path / "log"
    fake.write_text(f"#!/bin/sh\necho \"$@\" >> {log}\n")
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:/usr/bin:/bin")
    subprocess.run(["bash", str(hook), "--send", "on", "--next", "off"], env=env, check=True)
    subprocess.run(["bash", str(hook), "--send", "on"], env=env, check=True)
    assert log.read_text().split("\n")[0].endswith("SetNext s off") and len(log.read_text().splitlines()) == 1


def test_power_hold_reaches_powerkeyd(tmp_path, monkeypatch):
    monkeypatch.setattr(dmod.asyncio, "sleep", _nosleep)
    import os
    fifo = tmp_path / "remote"
    os.mkfifo(fifo)
    rfd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    monkeypatch.setattr(dmod, "POWERKEY_FIFO", str(fifo))

    async def go():
        d = FakeDaemon(tmp_path)
        await d.scan()
        await settle(d)
        ev = lambda b: d.handle(changed(CH[EVENT], "org.bluez.GattCharacteristic1", {"Value": Variant("ay", b)}))
        ev(b"\x00\x00\x1a")
        ev(b"\x01\x00\x1a")
        ev(b"\x00\x00\x1a")
        d.handle(changed(DEV, "org.bluez.Device1", {"Connected": Variant("b", False)}))   # gone mid-hold
        ev(b"\x00\x00\xb2")                                    # other IR keys: not Power
        await settle(d)
        assert os.read(rfd, 64) == b"101L"
    run(go())
