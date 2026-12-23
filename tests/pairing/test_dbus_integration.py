"""End-to-end over a private dbus-daemon: fake org.bluez <-> BlueZ client/agent <-> org.faction.Pairing.

Skipped when dbus-daemon is not installed. No Bluetooth hardware needed.
"""
import asyncio
import json
import os
import shutil
import subprocess

import pytest
from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.errors import DBusError
from dbus_fast.service import PropertyAccess, ServiceInterface, dbus_property, method, signal

from faction.pairing import manager as m
from faction.pairing.bluez import Agent, BlueZ
from faction.pairing.service import PairingInterface

pytestmark = pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="needs dbus-daemon")


@pytest.fixture
def bus_address():
    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                         stdout=subprocess.PIPE, text=True)
    addr = p.stdout.readline().strip()
    yield addr
    p.terminate()
    p.wait()


class FakeAdapter(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.Adapter1")
        self.discovering = False
        self.removed = []
        self._powered = False

    @method()
    def SetDiscoveryFilter(self, f: "a{sv}") -> None: ...  # noqa: F821

    @method()
    def StartDiscovery(self) -> None:
        self.discovering = True

    @method()
    def StopDiscovery(self) -> None:
        self.discovering = False

    @method()
    def RemoveDevice(self, path: "o") -> None:  # noqa: F821
        self.removed.append(path)

    @dbus_property()
    def Powered(self) -> "b":  # noqa: F821
        return self._powered

    @Powered.setter
    def Powered(self, v: "b"):  # noqa: F821
        self._powered = v

    @dbus_property()
    def Pairable(self) -> "b":  # noqa: F821
        return True

    @Pairable.setter
    def Pairable(self, v: "b"):  # noqa: F821
        pass


class FakeAgentManager(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.AgentManager1")
        self.agent = None

    @method()
    def RegisterAgent(self, path: "o", cap: "s") -> None:  # noqa: F821
        self.agent = path

    @method()
    def RequestDefaultAgent(self, path: "o") -> None: ...  # noqa: F821


class FakeDevice(ServiceInterface):
    def __init__(self, bus, path, addr, name, appearance, rssi, agent_mgr):
        super().__init__("org.bluez.Device1")
        self.bus, self.path, self.agent_mgr = bus, path, agent_mgr
        self._addr, self._name, self._app, self._rssi = addr, name, appearance, rssi
        self._paired = self._trusted = self._connected = False
        self.agent_owner = None

    @method()
    async def Pair(self) -> None:
        # Like BlueZ: ask the registered agent to confirm a numeric comparison.
        reply = await self.bus.call(Message(
            destination=self.agent_owner, path=self.agent_mgr.agent,
            interface="org.bluez.Agent1", member="RequestConfirmation",
            signature="ou", body=[self.path, 123456]))
        if reply.message_type == MessageType.ERROR:
            raise DBusError("org.bluez.Error.AuthenticationRejected", "agent said no")
        self._paired = True
        self.emit_properties_changed({"Paired": True})

    @method()
    def Connect(self) -> None:
        self._connected = True

    @method()
    def CancelPairing(self) -> None: ...

    @dbus_property(access=PropertyAccess.READ)
    def Address(self) -> "s":  # noqa: F821
        return self._addr

    @dbus_property(access=PropertyAccess.READ)
    def Name(self) -> "s":  # noqa: F821
        return self._name

    @dbus_property(access=PropertyAccess.READ)
    def Appearance(self) -> "q":  # noqa: F821
        return self._app

    @dbus_property(access=PropertyAccess.READ)
    def RSSI(self) -> "n":  # noqa: F821
        return self._rssi

    @dbus_property(access=PropertyAccess.READ)
    def Paired(self) -> "b":  # noqa: F821
        return self._paired

    @dbus_property()
    def Trusted(self) -> "b":  # noqa: F821
        return self._trusted

    @Trusted.setter
    def Trusted(self, v: "b"):  # noqa: F821
        self._trusted = v

    def bump_rssi(self, v):
        self._rssi = v
        self.emit_properties_changed({"RSSI": v})


async def _call(bus, member, sig="", body=None):
    r = await bus.call(Message(destination="org.faction.Pairing", path="/org/faction/Pairing",
                               interface="org.faction.Pairing", member=member,
                               signature=sig, body=body or []))
    assert r.message_type == MessageType.METHOD_RETURN, r.body
    return r.body


def test_end_to_end_autopair(bus_address, monkeypatch):
    monkeypatch.setattr(m, "SETTLE_S", 0.05)

    async def go():
        bz = await MessageBus(bus_address=bus_address).connect()
        adapter, mgr_iface = FakeAdapter(), FakeAgentManager()
        bz.export("/org/bluez", mgr_iface)
        bz.export("/org/bluez/hci0", adapter)
        await bz.request_name("org.bluez")

        paird_bus = await MessageBus(bus_address=bus_address).connect()
        bt = BlueZ(bus=paird_bus)
        mgr = m.PairingManager(bt, {"pairing.rssi_threshold": -60})
        paird_bus.export("/org/faction/Pairing", PairingInterface(mgr))
        await paird_bus.request_name("org.faction.Pairing")
        await bt.start()
        await bt.register_agent(Agent(mgr.agent_allows, mgr.agent_show_code))
        assert mgr_iface.agent == "/org/faction/PairingAgent"

        shell = await MessageBus(bus_address=bus_address).connect()
        got = asyncio.Queue()

        def on_sig(msg):
            if msg.message_type == MessageType.SIGNAL and msg.interface == "org.faction.Pairing":
                got.put_nowait((msg.member, msg.body))
        shell.add_message_handler(on_sig)
        await shell.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                 interface="org.freedesktop.DBus", member="AddMatch",
                                 signature="s", body=["type='signal',interface='org.faction.Pairing'"]))

        await _call(shell, "StartSeeking", "s", ["boot"])
        assert adapter.discovering and adapter._powered

        far = FakeDevice(bz, "/org/bluez/hci0/dev_F", "FF:FF", "Siri Remote", 0x0180, -80, mgr_iface)
        near = FakeDevice(bz, "/org/bluez/hci0/dev_N", "11:22", "Xbox Wireless Controller",
                          0x03C4, -50, mgr_iface)
        for d in (far, near):
            d.agent_owner = paird_bus.unique_name
            bz.export(d.path, d)
        for v in (-49, -51, -50):
            await asyncio.sleep(0.02)
            near.bump_rssi(v)
            far.bump_rssi(-80)

        paired = None
        for _ in range(100):
            member, body = await asyncio.wait_for(got.get(), 3)
            if member == "Paired":
                paired = body
                break
        assert paired == ["11:22", "Xbox Wireless Controller", "gamepad"]
        assert near._trusted and near._connected and not far._paired
        state = json.loads((await _call(shell, "State"))[0])
        assert state["state"] == "idle" and not adapter.discovering

        # Agent refuses pairing that F4CTi0N did not start.
        rogue = await bz.call(Message(destination=paird_bus.unique_name,
                                      path="/org/faction/PairingAgent",
                                      interface="org.bluez.Agent1", member="RequestConfirmation",
                                      signature="ou", body=[far.path, 1]))
        assert rogue.message_type == MessageType.ERROR
        assert rogue.error_name == "org.bluez.Error.Rejected"

        for b in (bz, paird_bus, shell):
            b.disconnect()

    asyncio.run(asyncio.wait_for(go(), 15))


def test_adapter_switched_off_comes_back_on(bus_address, monkeypatch):
    # Something (desktop applet, firmware hiccup) powers the adapter off: paird powers it back on
    # so paired remotes can reconnect. faction-btguard handles the cases paird can't.
    monkeypatch.setattr(m, "REPOWER_DELAY_S", 0.05)

    async def go():
        bz = await MessageBus(bus_address=bus_address).connect()
        adapter = FakeAdapter()
        bz.export("/org/bluez", FakeAgentManager())
        bz.export("/org/bluez/hci0", adapter)
        await bz.request_name("org.bluez")
        paird_bus = await MessageBus(bus_address=bus_address).connect()
        bt = BlueZ(bus=paird_bus)
        mgr = m.PairingManager(bt, {})
        await bt.start()
        for _ in range(50):
            if adapter._powered:
                break
            await asyncio.sleep(0.02)
        assert adapter._powered                      # powered at startup
        adapter._powered = False
        adapter.emit_properties_changed({"Powered": False})
        await asyncio.sleep(0.1)
        assert mgr.bt_ok is False or adapter._powered
        for _ in range(50):
            if adapter._powered:
                break
            await asyncio.sleep(0.02)
        assert adapter._powered
        for b in (bz, paird_bus):
            b.disconnect()

    asyncio.run(asyncio.wait_for(go(), 10))
