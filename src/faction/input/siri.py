"""Apple TV (Siri) Remote, 1st gen (2015, glass touch surface), over Bluetooth LE.

The remote speaks HID-over-GATT but sends nothing until the host writes 0xAF to the HID Control
Point and enables notifications on its input report. Linux has no driver for that, so inputd does
it in userspace and feeds a virtual device into InputCore (profile apple-siri-remote.json).

Protocol facts from the public write-up at github.com/Yanndroid/SiriRemote-Linux (README):
  report byte 0   finger count (touch reports)       byte 1  button bitmask
  touch report    len >= 13 and byte 2 == 50; x = b6 + 255*(b7 & 7); y = signed(b8), bottom->top
  buttons         0x01 TV/home · 0x02 vol+ · 0x04 vol- · 0x08 play/pause · 0x10 Siri
                  0x20 Menu · 0x80 touch surface click
Gen 2/3 (2021+, clickpad) remotes use a different layout and are not decoded here; their
standard HID buttons still work through evdev + the same profile, and learn mode covers the rest.
"""
from __future__ import annotations

import asyncio
import logging
import re

from .events import AbsRange, DeviceInfo, Ev

log = logging.getLogger(__name__)

BUTTONS = {0x01: "KEY_HOMEPAGE", 0x02: "KEY_VOLUMEUP", 0x04: "KEY_VOLUMEDOWN",
           0x08: "KEY_PLAYPAUSE", 0x10: "KEY_VOICECOMMAND", 0x20: "KEY_MENU", 0x80: "KEY_SELECT"}
TOUCH_MARK = 50
X_RANGE = AbsRange(0, 255 * 8)
Y_RANGE = AbsRange(-40, 70)          # after flipping so that +y = down, like a screen
NAME_RE = re.compile(r"(Siri Remote|Apple TV Remote|^Remote$)", re.I)

UUID_CONTROL_POINT = "00002a4c-0000-1000-8000-00805f9b34fb"
UUID_REPORT = "00002a4d-0000-1000-8000-00805f9b34fb"
UUID_BATTERY = "00002a19-0000-1000-8000-00805f9b34fb"
MAGIC = b"\xaf"


def device_info(address: str) -> DeviceInfo:
    return DeviceInfo(
        path=f"virtual:siri:{address}", name="Apple TV Remote (Siri)", vendor=0x05AC, product=0x0266,
        bus="bt", uniq=address.lower(),
        keys=frozenset(set(BUTTONS.values()) | {"BTN_TOUCH"}),
        abs={"ABS_X": X_RANGE, "ABS_Y": Y_RANGE},
    )


class SiriDecoder:
    """Bytes from the input report characteristic -> evdev-style events."""

    def __init__(self):
        self.buttons = 0
        self.touching = False

    def feed(self, data: bytes) -> list[Ev]:
        if len(data) < 2:
            return []
        out: list[Ev] = []
        b = data[1]
        changed = b ^ self.buttons
        for bit, key in BUTTONS.items():
            if changed & bit:
                out.append(Ev("EV_KEY", key, 1 if b & bit else 0))
        self.buttons = b
        is_touch = len(data) >= 13 and data[2] == TOUCH_MARK and data[0] > 0
        if is_touch:
            x = data[6] + 255 * (data[7] & 7)
            y = data[8] - 256 if data[8] > 127 else data[8]
            if not self.touching:
                self.touching = True
                out.append(Ev("EV_KEY", "BTN_TOUCH", 1))
            out.append(Ev("EV_ABS", "ABS_X", x))
            out.append(Ev("EV_ABS", "ABS_Y", -y))
        elif self.touching and (len(data) < 13 or data[0] == 0):
            self.touching = False
            out.append(Ev("EV_KEY", "BTN_TOUCH", 0))
        if out:
            out.append(Ev("EV_SYN", "SYN_REPORT", 0))
        return out

    def release_all(self) -> list[Ev]:
        return self.feed(bytes([0, 0]))


class SiriBridge:
    """Finds connected Siri Remotes through BlueZ (system bus) and pumps them into InputCore.

    Hardware-untested. BlueZ's HoG plugin may claim the HID service and hide its characteristics
    from D-Bus clients; in that case we log it and the remote's plain HID buttons (if any) still
    arrive through evdev.
    """

    def __init__(self, core, kick):
        self.core, self.kick = core, kick
        self.active: dict[str, tuple[str, SiriDecoder]] = {}   # device obj path -> (dev id, decoder)
        self.bus = None

    async def run(self) -> None:
        try:
            from dbus_fast import BusType, Message
            from dbus_fast.aio import MessageBus
        except ImportError:
            log.info("dbus-fast missing: Siri Remote bridge disabled")
            return
        try:
            self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception as e:      # no system bus in tests/containers
            log.info("no system bus for Siri bridge: %s", e)
            return
        self.bus.add_message_handler(self._on_message)
        for rule in ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties'",
                     "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.ObjectManager'"):
            await self.bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                        interface="org.freedesktop.DBus", member="AddMatch",
                                        signature="s", body=[rule]))
        await self.rescan()
        await asyncio.Event().wait()

    async def _objects(self) -> dict:
        from dbus_fast import Message
        reply = await self.bus.call(Message(destination="org.bluez", path="/",
                                            interface="org.freedesktop.DBus.ObjectManager",
                                            member="GetManagedObjects"))
        return reply.body[0] if reply and reply.body else {}

    async def rescan(self) -> None:
        try:
            objs = await self._objects()
        except Exception as e:
            log.debug("bluez unavailable: %s", e)
            return
        for path, ifaces in objs.items():
            d = ifaces.get("org.bluez.Device1")
            if not d:
                continue
            name = _v(d.get("Name")) or _v(d.get("Alias")) or ""
            if _v(d.get("Connected")) and NAME_RE.search(name) and path not in self.active:
                await self._attach(path, _v(d.get("Address")) or path, objs)

    async def _attach(self, dev_path: str, address: str, objs: dict) -> None:
        from dbus_fast import Message, Variant
        chars = {p: i["org.bluez.GattCharacteristic1"] for p, i in objs.items()
                 if p.startswith(dev_path + "/") and "org.bluez.GattCharacteristic1" in i}
        cp = [p for p, c in chars.items() if _v(c.get("UUID")) == UUID_CONTROL_POINT]
        reports = [p for p, c in chars.items()
                   if _v(c.get("UUID")) == UUID_REPORT and "notify" in (_v(c.get("Flags")) or [])]
        if not cp or not reports:
            log.warning("Siri Remote %s: HID characteristics hidden by BlueZ (hog plugin); "
                        "touch surface unavailable, buttons via evdev only", address)
            return
        dev = self.core.add_device(device_info(address))
        if dev is None:
            return
        dec = SiriDecoder()
        self.active[dev_path] = (dev.id, dec)
        for r in reports:
            await self.bus.call(Message(destination="org.bluez", path=r,
                                        interface="org.bluez.GattCharacteristic1", member="StartNotify"))
        await self.bus.call(Message(destination="org.bluez", path=cp[0],
                                    interface="org.bluez.GattCharacteristic1", member="WriteValue",
                                    signature="aya{sv}", body=[MAGIC, {"type": Variant("s", "request")}]))
        for p, c in chars.items():
            if _v(c.get("UUID")) == UUID_BATTERY and _v(c.get("Value")):
                self.core.set_battery(dev.id, int(_v(c["Value"])[0]))
        log.info("Siri Remote %s attached (%d report chars)", address, len(reports))

    def _detach(self, dev_path: str) -> None:
        entry = self.active.pop(dev_path, None)
        if entry:
            dev_id, dec = entry
            for ev in dec.release_all():
                self.core.handle(dev_id, ev)
            self.core.remove_device(dev_id)

    def _on_message(self, msg) -> None:
        if msg.member == "PropertiesChanged" and msg.body and msg.body[0] == "org.bluez.GattCharacteristic1":
            value = msg.body[1].get("Value")
            for dev_path, (dev_id, dec) in self.active.items():
                if msg.path.startswith(dev_path + "/") and value is not None:
                    for ev in dec.feed(bytes(_v(value))):
                        self.core.handle(dev_id, ev)
                    self.kick()
        elif msg.member == "PropertiesChanged" and msg.body and msg.body[0] == "org.bluez.Device1":
            conn = msg.body[1].get("Connected")
            if conn is not None and not _v(conn):
                self._detach(msg.path)
            elif conn is not None:
                asyncio.ensure_future(self.rescan())
        elif msg.member == "InterfacesAdded":
            asyncio.ensure_future(self.rescan())
        elif msg.member == "InterfacesRemoved" and msg.body:
            self._detach(msg.body[0])


def _v(x):
    return getattr(x, "value", x)
