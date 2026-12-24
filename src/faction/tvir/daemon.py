"""faction-tvird: keeps a Bluetooth remote's IR Power key on the right discrete TV code.

System service, user `faction`, system bus name org.faction.TvPower. Talks to BlueZ over D-Bus
only: StartNotify on the remote's IR key-event characteristic and WriteValue to its IR table.
Rules (docs/TV-POWER.md, verified on the onn remote 2026-12-23):

- Never Device1.Connect / Disconnect. Disconnect drops the remote's buttons and BlueZ stops
  reconnecting it. We only ever use the link the remote itself brings up when a button is pressed.
- Write only while the remote is connected (awake), normally right after one of its presses.
- Nothing is written once shutdown has started (faction-bt-shutdown closes the chip after us).
- When bluetoothd restarts (faction-btguard), find the characteristics again and re-subscribe.

The shell asks through the tv-power hook: /usr/libexec/faction/tv-power.d/onn -> SetNext("on"|"off").
Each Power press is reported to faction-inputd as tv_on / tv_off (what the remote really sent), or
as plain "power" while we don't know what it holds.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method

from .core import CODE, CONTROL, EVENT, KEY_ID, POWER_KEY, SERVICE, STATES, Remote, Store, input_slug, \
    parse_event, table_writes

log = logging.getLogger("faction.tvird")

BLUEZ = "org.bluez"
OM = "org.freedesktop.DBus.ObjectManager"
PROPS = "org.freedesktop.DBus.Properties"
GATT_SVC = "org.bluez.GattService1"
GATT_CHR = "org.bluez.GattCharacteristic1"
DEVICE = "org.bluez.Device1"
NAME = "org.faction.TvPower"
PATH = "/org/faction/TvPower"
STATE = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/faction-tvird")) / "state.json"
CHARS = {CONTROL: "control", KEY_ID: "key_id", CODE: "code", EVENT: "event"}
RESCAN_DELAY_S = 1.0
POWERKEY_FIFO = os.environ.get("FACTION_POWERKEY_FIFO", "/run/faction-powerkey/remote")
SHUTDOWN_WAIT_S = 3.0


def unwrap(v):
    if isinstance(v, Variant):
        return unwrap(v.value)
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


class Link:
    """Where a remote lives in BlueZ's object tree right now."""

    def __init__(self, device: str):
        self.device = device
        self.chars: dict[str, str] = {}     # role -> object path
        self.connected = False
        self.resolved = False

    @property
    def ready(self) -> bool:
        return self.connected and self.resolved and len(self.chars) == len(CHARS)


class TvPowerInterface(ServiceInterface):
    def __init__(self, daemon: "Daemon"):
        super().__init__(NAME)
        self.d = daemon

    @method()
    def SetNext(self, state: "s") -> "b":  # noqa: N802,F821
        return self.d.set_next(state)

    @method()
    def Status(self) -> "s":  # noqa: N802,F821
        return json.dumps(self.d.status())


class Daemon:
    def __init__(self, bus: MessageBus, store: Store, inject=None):
        self.bus = bus
        self.store = store
        self.remotes: dict[str, Remote] = store.load()
        self.desired: str | None = store.desired()
        self.links: dict[str, Link] = {}               # addr -> Link
        self.stopping = False
        self._writing: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        self._rescan: asyncio.TimerHandle | None = None
        self._inject = inject or self._inject_input
        self._held: set[str] = set()                   # remotes with Power down right now

    # ------------------------------------------------------------ helpers
    def _spawn(self, coro) -> None:
        t = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def _call(self, dest, path, iface, member, sig="", body=()):
        reply = await self.bus.call(Message(destination=dest, path=path, interface=iface, member=member,
                                            signature=sig, body=list(body)))
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(f"{reply.error_name}: {reply.body[0] if reply.body else ''}")
        return reply.body

    def _save(self) -> None:
        self.store.save(self.remotes, self.desired)

    def status(self) -> dict:
        return {"desired": self.desired, "stopping": self.stopping,
                "remotes": {a: {"stored": r.stored, "connected": a in self.links and self.links[a].connected,
                                "ready": a in self.links and self.links[a].ready}
                            for a, r in self.remotes.items()}}

    # ------------------------------------------------------------ BlueZ object tree
    async def scan(self) -> None:
        try:
            (objs,) = await self._call(BLUEZ, "/", OM, "GetManagedObjects")
        except Exception as e:
            log.info("BlueZ not there yet: %s", e)
            self.links.clear()
            return
        objs = unwrap(objs)
        services = {p: i[GATT_SVC] for p, i in objs.items()
                    if GATT_SVC in i and str(i[GATT_SVC].get("UUID", "")).lower() == SERVICE}
        links: dict[str, Link] = {}
        for spath, svc in services.items():
            dpath = svc.get("Device")
            dev = objs.get(dpath, {}).get(DEVICE)
            if not dev or not dev.get("Address"):
                continue
            addr = dev["Address"].upper()
            link = Link(dpath)
            link.connected = bool(dev.get("Connected"))
            link.resolved = bool(dev.get("ServicesResolved"))
            for cpath, i in objs.items():
                c = i.get(GATT_CHR)
                if c and c.get("Service") == spath and str(c.get("UUID", "")).lower() in CHARS:
                    link.chars[CHARS[str(c["UUID"]).lower()]] = cpath
            links[addr] = link
            if addr not in self.remotes:
                log.info("IR remote %s found (%s)", addr, dev.get("Name", "?"))
                self.remotes[addr] = Remote(addr, None, self.desired)
                self._save()
        self.links = links
        for addr in links:
            self._spawn(self.awake(addr))

    def schedule_rescan(self) -> None:
        if self._rescan:
            self._rescan.cancel()
        self._rescan = asyncio.get_running_loop().call_later(RESCAN_DELAY_S, lambda: self._spawn(self.scan()))

    def addr_of(self, path: str) -> str | None:
        for addr, link in self.links.items():
            if path == link.device or path in link.chars.values():
                return addr
        return None

    # ------------------------------------------------------------ remote awake: subscribe + write
    async def awake(self, addr: str) -> None:
        link = self.links.get(addr)
        if not link or not link.ready or self.stopping:
            return
        try:
            await self._call(BLUEZ, link.chars["event"], GATT_CHR, "StartNotify")
        except Exception as e:                    # already notifying for us, or it went to sleep again
            log.debug("StartNotify %s: %s", addr, e)
        await self.write_pending(addr)

    async def write_pending(self, addr: str) -> None:
        r, link = self.remotes.get(addr), self.links.get(addr)
        if not r or not link or addr in self._writing:
            return
        self._writing.add(addr)
        try:
            while not self.stopping and link.ready and (want := r.needs_write()):
                started = False
                try:
                    for uuid, value, pause in table_writes(want):
                        if self.stopping and not started:
                            return
                        role = CHARS[uuid]
                        await self._call(BLUEZ, link.chars[role], GATT_CHR, "WriteValue", "aya{sv}",
                                         [value, {"type": Variant("s", "request")}])
                        started = True
                        if pause:
                            await asyncio.sleep(pause)
                except Exception as e:
                    log.info("remote %s asleep or busy, Power=%s waits for its next press (%s)", addr, want, e)
                    if started:                   # start cleared the table: it no longer holds the old code
                        r.lost()
                        self._save()
                    return
                r.written(want)
                self._save()
                log.info("remote %s: Power now sends TV %s", addr, want)
        finally:
            self._writing.discard(addr)

    # ------------------------------------------------------------ events
    def powerkey(self, what: str) -> None:
        """Tell faction-powerkeyd (hold Power to restart): "1" down, "0" up, "L" lost."""
        try:
            fd = os.open(POWERKEY_FIFO, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            log.debug("powerkeyd FIFO: %s", e)
            return
        try:
            os.write(fd, what.encode())
        except OSError as e:
            log.debug("powerkeyd FIFO write: %s", e)
        finally:
            os.close(fd)

    def _release(self, addr: str) -> None:
        if addr in self._held:
            self._held.discard(addr)
            self.powerkey("L")

    def on_key_event(self, addr: str, value: bytes) -> None:
        ev = parse_event(value)
        if not ev:
            return
        down, key = ev
        if key != POWER_KEY:
            return
        if not down:
            if addr in self._held:
                self._held.discard(addr)
                self.powerkey("0")
            return
        self._held.add(addr)
        self.powerkey("1")                          # held HOLD_S: powerkeyd restarts cleanly
        r = self.remotes.setdefault(addr, Remote(addr, None, self.desired))
        action = r.press()
        log.info("remote %s Power pressed, sent %s -> %s", addr, r.stored or "unknown", action)
        self._spawn(self._inject(action))
        self._spawn(self.write_pending(addr))     # awake right now: the best moment to rewrite

    def on_input_action(self, action: str, device_id: str) -> None:
        """A Bluetooth Power key from a remote we think has Power on IR: its table was lost."""
        if action != "power":
            return
        for addr, r in self.remotes.items():
            if r.stored and device_id.endswith(input_slug(addr)):
                log.warning("remote %s sent Power over Bluetooth: its IR table is gone, rewriting", addr)
                r.lost()
                self._save()
                self._spawn(self.write_pending(addr))

    def set_next(self, state: str) -> bool:
        if state not in STATES:
            return False
        self.desired = state
        for r in self.remotes.values():
            r.desired = state
        self._save()
        for addr in list(self.links):
            self._spawn(self.write_pending(addr))
        return True

    def handle(self, msg: Message):
        if msg.message_type != MessageType.SIGNAL:
            return None
        try:
            if msg.interface == PROPS and msg.member == "PropertiesChanged":
                iface, changed = msg.body[0], unwrap(msg.body[1])
                addr = self.addr_of(msg.path)
                if not addr:
                    return None
                link = self.links[addr]
                if iface == GATT_CHR and msg.path == link.chars.get("event") and "Value" in changed:
                    self.on_key_event(addr, bytes(changed["Value"]))
                elif iface == DEVICE:
                    if "Connected" in changed:
                        link.connected = bool(changed["Connected"])
                        if not link.connected:
                            self._release(addr)   # no release will come: not held any more
                    if "ServicesResolved" in changed:
                        link.resolved = bool(changed["ServicesResolved"])
                    if link.ready:
                        self._spawn(self.awake(addr))
            elif msg.interface == OM and msg.member == "InterfacesRemoved":
                path, ifaces = msg.body[0], msg.body[1]
                addr = self.addr_of(path)
                if addr and DEVICE in ifaces and path == self.links[addr].device:
                    log.info("remote %s removed (unpaired): its IR table will be rewritten after pairing", addr)
                    self.remotes[addr].lost()     # pairing to a host wipes the table
                    self._save()
                    self.links.pop(addr, None)
            elif msg.interface == OM and msg.member == "InterfacesAdded":
                if GATT_SVC in msg.body[1] or GATT_CHR in msg.body[1]:
                    self.schedule_rescan()
            elif msg.interface == "org.freedesktop.DBus" and msg.member == "NameOwnerChanged" \
                    and msg.body[0] == BLUEZ:
                for a in list(self._held):
                    self._release(a)
                self.links.clear()
                if msg.body[2]:
                    log.info("bluetoothd (re)started: finding the remote again")
                    self.schedule_rescan()
            elif msg.interface == "org.faction.Input" and msg.member == "Action" and len(msg.body) >= 2:
                self.on_input_action(msg.body[0], msg.body[1])
        except (IndexError, KeyError, TypeError, ValueError) as e:
            log.debug("ignored signal %s.%s: %s", msg.interface, msg.member, e)
        return None

    async def _inject_input(self, action: str) -> None:
        try:
            await self._call("org.faction.Input", "/org/faction/Input", "org.faction.Input", "InjectAction",
                             "s", [action])
        except Exception as e:
            log.warning("couldn't tell faction-inputd %s: %s", action, e)

    async def stop(self) -> None:
        """Shutdown: no new writes; let one in flight finish (never leave the chip mid-write)."""
        self.stopping = True
        for addr in list(self._held):
            self._release(addr)
        end = asyncio.get_running_loop().time() + SHUTDOWN_WAIT_S
        while self._writing and asyncio.get_running_loop().time() < end:
            await asyncio.sleep(0.05)


MATCHES = [
    f"type='signal',sender='{BLUEZ}',interface='{PROPS}',member='PropertiesChanged'",
    f"type='signal',sender='{BLUEZ}',interface='{OM}'",
    "type='signal',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='org.bluez'",
    "type='signal',interface='org.faction.Input',member='Action'",
]


async def run() -> int:
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    d = Daemon(bus, Store(STATE))
    bus.export(PATH, TvPowerInterface(d))
    for rule in MATCHES:
        await d._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch",
                      "s", [rule])
    bus.add_message_handler(d.handle)
    await bus.request_name(NAME)
    await d.scan()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(s, stop.set)
    await stop.wait()
    await d.stop()
    return 0


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    return asyncio.run(run())
