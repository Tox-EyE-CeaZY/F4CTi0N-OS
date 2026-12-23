"""Real devices: enumerate /dev/input/event*, follow hotplug, grab, and pump events into InputCore.

Needs python3-evdev. Hotplug uses python3-pyudev when present, plus a cheap rescan of /dev/input
(a directory listing; no CPU cost worth measuring) every RESCAN_S as a safety net: a node whose
open failed (permissions not applied yet, device still settling) is picked up on the next pass
instead of being lost until the remote reconnects.
"""
from __future__ import annotations

import asyncio
import errno
import logging
import os

from .core import InputCore
from .events import AbsRange, DeviceInfo, Ev

log = logging.getLogger(__name__)

RESCAN_S = 3.0
BUS_NAMES = {0x03: "usb", 0x05: "bt", 0x18: "ir", 0x06: "virtual", 0x11: "internal", 0x19: "internal"}
# 0x11 BUS_I8042 (PS/2 laptop keyboards), 0x19 BUS_HOST


def info_from_evdev(dev) -> DeviceInfo:
    from evdev import ecodes
    caps = dev.capabilities(absinfo=True)

    def names(codes, table):
        out = set()
        for c in codes:
            c = c[0] if isinstance(c, tuple) else c
            n = table.get(c)
            if isinstance(n, (list, tuple)):
                out.update(n)
            elif n:
                out.add(n)
        return out

    keys = names(caps.get(ecodes.EV_KEY, []), {**ecodes.KEY, **ecodes.BTN})
    absd: dict[str, AbsRange] = {}
    for code, ai in caps.get(ecodes.EV_ABS, []):
        n = ecodes.ABS.get(code)
        for name in (n if isinstance(n, (list, tuple)) else [n]):
            if name:
                absd[name] = AbsRange(ai.min, ai.max, ai.flat)
    bus = BUS_NAMES.get(dev.info.bustype, "other")
    if "Apple Infrared" in dev.name:
        bus = "ir"
    return DeviceInfo(
        path=dev.path, name=dev.name, vendor=dev.info.vendor, product=dev.info.product, bus=bus,
        phys=dev.phys or "", uniq=dev.uniq or "", keys=frozenset(keys), abs=absd,
        rels=frozenset(names(caps.get(ecodes.EV_REL, []), ecodes.REL)),
        msc=frozenset(names(caps.get(ecodes.EV_MSC, []), ecodes.MSC)),
    )


class _Handle:
    def __init__(self, dev):
        self.dev = dev

    def grab(self):
        self.dev.grab()

    def ungrab(self):
        try:
            self.dev.ungrab()
        except OSError:
            pass


class EvdevSource:
    def __init__(self, core: InputCore, kick):
        """kick(): ask the daemon loop to re-run core.poll() timers now."""
        self.core, self.kick = core, kick
        self.open: dict[str, tuple[object, str]] = {}     # path -> (InputDevice, device id)
        self.ignored: set[str] = set()                     # opened fine, core didn't want it
        self._type_names: dict[int, str] = {}
        self._code_names: dict[tuple[int, int], str] = {}

    def _names(self, etype: int, code: int) -> tuple[str, str]:
        from evdev import ecodes
        t = self._type_names.get(etype)
        if t is None:
            t = ecodes.EV.get(etype, f"EV_{etype}")
            self._type_names[etype] = t
        c = self._code_names.get((etype, code))
        if c is None:
            table = {ecodes.EV_KEY: {**ecodes.KEY, **ecodes.BTN}, ecodes.EV_ABS: ecodes.ABS,
                     ecodes.EV_REL: ecodes.REL, ecodes.EV_MSC: ecodes.MSC,
                     ecodes.EV_SYN: ecodes.SYN}.get(etype, {})
            n = table.get(code, f"{t}_{code}")
            c = n[0] if isinstance(n, (list, tuple)) else n
            # prefer the gamepad names (BTN_SOUTH over BTN_A / BTN_GAMEPAD) and KEY_ over BTN_
            if isinstance(n, (list, tuple)):
                for pref in ("BTN_SOUTH", "BTN_EAST", "BTN_NORTH", "BTN_WEST"):
                    if pref in n:
                        c = pref
            self._code_names[(etype, code)] = c
        return t, c

    def scan(self) -> None:
        try:
            paths = {f"/dev/input/{n}" for n in os.listdir("/dev/input") if n.startswith("event")}
        except OSError:
            paths = set()
        self.ignored &= paths
        for p in sorted(paths - self.open.keys() - self.ignored):
            self.add(p)
        for p in list(self.open.keys() - paths):
            self.remove(p)

    def add(self, path: str) -> None:
        from evdev import InputDevice
        if path in self.open:
            return
        try:
            dev = InputDevice(path)
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENODEV):
                log.info("open %s: %s (retrying)", path, e)
            return
        try:
            info = info_from_evdev(dev)
        except OSError as e:     # device vanished while we read its capabilities
            log.info("read %s: %s (retrying)", path, e)
            dev.close()
            return
        d = self.core.add_device(info, _Handle(dev))
        if d is None:
            dev.close()
            self.ignored.add(path)
            return
        self.open[path] = (dev, d.id)
        asyncio.get_running_loop().add_reader(dev.fd, self._readable, path)

    def remove(self, path: str) -> None:
        self.ignored.discard(path)
        entry = self.open.pop(path, None)
        if not entry:
            return
        dev, dev_id = entry
        try:
            asyncio.get_running_loop().remove_reader(dev.fd)
        except (ValueError, OSError):
            pass
        try:
            dev.close()
        except OSError:
            pass
        self.core.remove_device(dev_id)

    def _readable(self, path: str) -> None:
        entry = self.open.get(path)
        if not entry:
            return
        dev, dev_id = entry
        try:
            for e in dev.read():
                t, c = self._names(e.type, e.code)
                self.core.handle(dev_id, Ev(t, c, e.value, e.timestamp()))
        except BlockingIOError:
            pass
        except OSError as e:
            if e.errno == errno.ENODEV:
                self.remove(path)
            else:
                log.warning("read %s: %s", path, e)
        self.kick()

    async def watch(self) -> None:
        """Hotplug loop. pyudev monitor if available, else rescan every 2 s."""
        try:
            import pyudev
            ctx = pyudev.Context()
            mon = pyudev.Monitor.from_netlink(ctx)
            mon.filter_by("input")
            mon.start()
            loop = asyncio.get_running_loop()

            def on_udev():
                for d in iter(lambda: mon.poll(0), None):
                    node = d.device_node
                    if not node or not node.startswith("/dev/input/event"):
                        continue
                    if d.action == "add":
                        # udev may not have applied permissions yet; retry shortly
                        loop.call_later(0.3, self.add, node)
                    elif d.action == "remove":
                        self.remove(node)
            loop.add_reader(mon.fileno(), on_udev)
        except ImportError:
            pass
        except Exception as e:     # no netlink (containers): polling alone still works
            log.warning("udev monitor unavailable, polling /dev/input: %s", e)
        while True:
            await asyncio.sleep(RESCAN_S)
            self.scan()
