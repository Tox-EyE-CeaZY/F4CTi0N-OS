"""faction-btguard: keep the Bluetooth controller alive so paired remotes can always reconnect.

Runs as root (it needs rfkill, systemctl and the USB bus). A TV box has no use for Bluetooth
being off: without it the remote is dead, and with a dead remote nobody can turn it back on.

What it watches (cheap: a few sysfs reads and one BlueZ call every POLL_S, plus signals):
- rfkill soft block on Bluetooth (desktop applets, airplane mode, a stale saved state);
- bluetoothd not running;
- BlueZ's adapter missing or Powered=false;
- the kernel log, for the way the 2015 MacBook Pro's Broadcom USB controller (05ac:8290 and
  relatives) dies: "hci0: command 0x0c03 tx timeout" then "BCM: Reset failed (-110)". After that
  the controller ignores every command; only re-enumerating it on USB (or reloading btusb)
  brings it back, which is what this daemon does.

Recovery climbs a ladder, waiting between steps and backing off once the ladder is used up:
  unblock rfkill -> power on (BlueZ) -> restart bluetooth.service -> reset the USB device
  (authorized 0/1; falls back to reloading btusb) -> restart bluetooth.service -> ...
A hard (switch) rfkill block can't be fixed in software; it is only logged.
"""
from __future__ import annotations

import asyncio
import errno
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("faction.btguard")

SYS_RFKILL = Path("/sys/class/rfkill")
SYS_BT = Path("/sys/class/bluetooth")
SYS_USB = Path("/sys/bus/usb/devices")
BLUEZ_STATE = Path("/var/lib/bluetooth")   # one dir per controller BlueZ has ever run

POLL_S = 10.0
GRACE_S = 4.0             # let BlueZ / paird fix a short blip themselves before acting
HEALTHY_RESET_S = 60.0    # this long healthy: next failure starts the ladder from the bottom
STEP_WAIT_S = {"unblock": 3.0, "power": 5.0, "restart": 10.0, "reset": 20.0}
BACKOFF_S = (30.0, 60.0, 120.0, 300.0, 600.0)
TIMEOUTS_TO_RESET = 3     # "tx timeout" lines within TIMEOUT_WINDOW_S that mean a dead controller
TIMEOUT_WINDOW_S = 60.0
MAX_RESETS = 3            # per boot: a chip whose firmware is hung needs a cold power-off instead
PORT_OFF_S = 5.0

# Kernel lines that mean the controller stopped answering.
FATAL_RE = re.compile(r"Bluetooth: hci\d+: (?:.*Reset failed|Hardware error|"
                      r".*[Ff]ailed to (?:send|load|read).*\(-110\)|.*Opcode 0x[0-9a-f]+ failed: -110)")
TIMEOUT_RE = re.compile(r"Bluetooth: hci\d+: command 0x[0-9a-f]+ tx timeout")


@dataclass
class Obs:
    soft_blocked: list[Path] = field(default_factory=list)   # rfkill dirs to unblock
    hard_blocked: bool = False
    hcis: list[str] = field(default_factory=list)            # kernel controllers (hci0 ...)
    bluez: bool = False                                      # bluetoothd on the bus
    adapter: str | None = None                               # BlueZ adapter object path
    powered: bool = False
    usb_present: bool = False                                # a BT controller is on USB at all
    known: bool = False          # BlueZ ran a controller on this machine before (any boot)

    @property
    def healthy(self) -> bool:
        return (not self.soft_blocked and not self.hard_blocked and self.bluez
                and self.adapter is not None and self.powered)


class Ladder:
    """Pure policy: given what we see and the time, which repair to try next (or None)."""

    def __init__(self):
        self.bad_since: float | None = None
        self.good_since: float | None = None
        self.step = 0
        self.rounds = 0
        self.next_at = 0.0
        self.wedged = False        # kernel says the controller is dead even if BlueZ says Powered
        self.timeouts: list[float] = []
        self.hard_logged = False
        self.seen = False          # a controller existed once, so "none now" means it died

    def kernel_line(self, line: str, now: float) -> bool:
        """Feed one kernel log line. True if it makes the controller count as dead."""
        if FATAL_RE.search(line):
            log.warning("controller failed: %s", line.strip())
            self.wedged = True
            return True
        if TIMEOUT_RE.search(line):
            self.timeouts = [t for t in self.timeouts if now - t < TIMEOUT_WINDOW_S] + [now]
            if len(self.timeouts) >= TIMEOUTS_TO_RESET:
                log.warning("controller stopped answering (%d command timeouts)", len(self.timeouts))
                self.timeouts.clear()
                self.wedged = True
                return True
        return False

    def decide(self, o: Obs, now: float) -> str | None:
        if o.healthy and not self.wedged:
            self.seen = True
            self.bad_since = None
            if self.good_since is None:
                self.good_since = now
            if self.step and now - self.good_since >= HEALTHY_RESET_S:
                log.info("Bluetooth healthy again")
                self.step = self.rounds = 0
            return None
        self.good_since = None
        if o.hard_blocked and not o.soft_blocked:
            if not self.hard_logged:
                self.hard_logged = True
                log.warning("Bluetooth is hard-blocked (hardware switch/firmware); can't fix that")
            return None
        if o.hcis or o.usb_present or o.known:
            self.seen = True
        if not self.seen:
            return None            # no Bluetooth controller (yet): nothing to repair
        if self.bad_since is None:
            self.bad_since = now
        if not self.wedged and not o.soft_blocked and now - self.bad_since < GRACE_S:
            return None
        if now < self.next_at:
            return None
        action = self._next(o)
        if action == "reset":
            self.wedged = False
        wait = STEP_WAIT_S[action]
        if self.step >= len(LADDER):
            wait = max(wait, BACKOFF_S[min(self.rounds, len(BACKOFF_S) - 1)])
            self.rounds += 1
            self.step = 1        # skip "power" next round: it already failed
        self.next_at = now + wait
        return action

    def _next(self, o: Obs) -> str:
        if o.soft_blocked:
            return "unblock"     # always first, doesn't use up a step
        if not o.bluez:
            return "restart"
        if self.wedged:
            self.step = max(self.step, LADDER.index("reset"))
        while self.step < len(LADDER):
            action = LADDER[self.step]
            self.step += 1
            if action == "power" and (o.adapter is None or o.powered):
                continue       # nothing to power on: adapter missing, or powered but dead
            return action
        return "reset"


LADDER = ("power", "restart", "reset", "restart")


# -- observation (sysfs + BlueZ) -----------------------------------------------------------------
def read_rfkill(root: Path = SYS_RFKILL) -> tuple[list[Path], bool]:
    soft, hard = [], False
    try:
        entries = list(root.iterdir())
    except OSError:
        return soft, hard
    for d in entries:
        try:
            if (d / "type").read_text().strip() != "bluetooth":
                continue
            if (d / "soft").read_text().strip() == "1":
                soft.append(d)
            if (d / "hard").read_text().strip() == "1":
                hard = True
        except OSError:
            continue
    return soft, hard


def read_hcis(root: Path = SYS_BT) -> list[str]:
    try:
        return sorted(p.name for p in root.iterdir() if re.fullmatch(r"hci\d+", p.name))
    except OSError:
        return []


def known_controller(root: Path = BLUEZ_STATE) -> bool:
    """True if BlueZ has stored state for a controller: this machine has Bluetooth, so a boot
    where no controller shows up at all is a failure to repair, not a machine without one."""
    try:
        return any(re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", p.name) for p in root.iterdir())
    except OSError:
        return False


def bt_usb_devices(root: Path = SYS_USB) -> list[Path]:
    """USB devices with a Bluetooth HCI interface (class e0/01/01), e.g. the MacBook's 05ac:8290."""
    found = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return found
    for d in entries:
        if ":" not in d.name:
            continue
        try:
            cls = (d / "bInterfaceClass").read_text().strip()
            sub = (d / "bInterfaceSubClass").read_text().strip()
            proto = (d / "bInterfaceProtocol").read_text().strip()
        except OSError:
            continue
        if (cls, sub, proto) == ("e0", "01", "01"):
            dev = root / d.name.split(":")[0]
            if dev not in found:
                found.append(dev)
    return sorted(found)


class Guard:
    def __init__(self, bus=None, run=None, clock=time.monotonic,
                 sys_rfkill: Path = SYS_RFKILL, sys_bt: Path = SYS_BT, sys_usb: Path = SYS_USB,
                 bluez_state: Path = BLUEZ_STATE, btusb: Path = Path("/sys/bus/usb/drivers/btusb")):
        self.bus = bus
        self.run = run or _run
        self.clock = clock
        self.sys_rfkill, self.sys_bt, self.sys_usb = sys_rfkill, sys_bt, sys_usb
        self.bluez_state = bluez_state
        self.btusb = btusb
        self.ladder = Ladder()
        self.resets = 0
        self.ports: set[Path] = set()      # hub ports the controller sat on (it vanishes on reset)
        self.wake = asyncio.Event()

    async def observe(self) -> Obs:
        soft, hard = read_rfkill(self.sys_rfkill)
        o = Obs(soft_blocked=soft, hard_blocked=hard, hcis=read_hcis(self.sys_bt),
                usb_present=bool(bt_usb_devices(self.sys_usb)),
                known=known_controller(self.bluez_state))
        o.bluez, o.adapter, o.powered = await self._bluez_state()
        return o

    async def _bluez_state(self) -> tuple[bool, str | None, bool]:
        if self.bus is None:
            return False, None, False
        from dbus_fast import Message, MessageType
        try:
            reply = await asyncio.wait_for(self.bus.call(Message(
                destination="org.bluez", path="/", member="GetManagedObjects",
                interface="org.freedesktop.DBus.ObjectManager")), 5.0)
        except Exception as e:
            log.debug("BlueZ query failed: %s", e)
            return False, None, False
        if reply.message_type == MessageType.ERROR:
            return False, None, False
        objs = reply.body[0]
        adapters = sorted(p for p, i in objs.items() if "org.bluez.Adapter1" in i)
        for p in adapters:
            v = objs[p]["org.bluez.Adapter1"].get("Powered")
            if v is not None and v.value:
                return True, p, True
        return True, (adapters[0] if adapters else None), False

    async def tick(self) -> str | None:
        o = await self.observe()
        action = self.ladder.decide(o, self.clock())
        if action:
            log.warning("Bluetooth not working (rfkill soft=%s, hci=%s, bluetoothd=%s, adapter=%s, "
                        "powered=%s): %s", bool(o.soft_blocked), ",".join(o.hcis) or "none",
                        o.bluez, o.adapter, o.powered, action)
            try:
                await getattr(self, "_do_" + action)(o)
            except Exception:
                log.exception("%s failed", action)
        return action

    # -- repairs -------------------------------------------------------------------------------
    async def _do_unblock(self, o: Obs) -> None:
        for d in o.soft_blocked:
            (d / "soft").write_text("0")

    async def _do_power(self, o: Obs) -> None:
        await self._set_powered(o.adapter, True)

    async def _set_powered(self, adapter: str, on: bool, timeout: float = 10.0) -> None:
        from dbus_fast import Message, Variant
        reply = await asyncio.wait_for(self.bus.call(Message(
            destination="org.bluez", path=adapter, interface="org.freedesktop.DBus.Properties",
            member="Set", signature="ssv", body=["org.bluez.Adapter1", "Powered",
                                                  Variant("b", on)])), timeout)
        if reply.error_name:
            log.warning("power %s refused: %s %s", "on" if on else "off", reply.error_name,
                        reply.body)

    async def _do_restart(self, o: Obs) -> None:
        await self.run(["systemctl", "restart", "bluetooth.service"])

    async def _do_reset(self, o: Obs) -> None:
        self.resets += 1
        if self.resets > MAX_RESETS:
            if self.resets == MAX_RESETS + 1:
                log.error("Bluetooth controller still dead after %d resets: its firmware is hung and "
                          "needs a cold power-off (shut down, unplug, wait, SMC reset). Not touching "
                          "it again this boot.", MAX_RESETS)
            return
        for dev in bt_usb_devices(self.sys_usb):
            port = dev / "port"
            if port.exists():
                self.ports.add(port.resolve())
        done = False
        for port in sorted(self.ports):
            # Disabling the hub port drops the device and re-enumerates it on enable. (Toggling
            # `authorized` instead makes the kernel re-send SET_CONFIGURATION to the hung chip,
            # which times out (-110) and leaves it with no interfaces at all: seen on the MBP.)
            try:
                log.warning("power-cycling USB port %s (Bluetooth controller)", port.name)
                (port / "disable").write_text("1")
                await asyncio.sleep(PORT_OFF_S)
                (port / "disable").write_text("0")
                done = True
            except OSError as e:
                log.warning("port power-cycle of %s failed: %s", port.name, e)
        if not done:
            log.warning("reloading btusb")
            await self.run(["modprobe", "-r", "btusb"])
            await asyncio.sleep(1.0)
            await self.run(["modprobe", "btusb"])

    async def shutdown(self) -> None:
        """Before a restart: power the controller off and detach btusb, so the chip is idle and
        clean when the machine resets. The MBP's chip comes up hung after about 1 in 3 warm
        restarts (tx timeout on HCI Reset ~10 s into the next boot); a clean close is the cheapest
        thing that may prevent that."""
        _, adapter, powered = await self._bluez_state()
        if adapter and powered:
            try:
                await self._set_powered(adapter, False, timeout=3.0)
            except Exception as e:
                log.info("power off before restart: %s", e)
        drv = self.btusb
        try:
            ifaces = sorted(p.name for p in drv.iterdir() if ":" in p.name)
        except OSError:
            ifaces = []
        for name in ifaces:
            try:
                (drv / "unbind").write_text(name)
            except OSError as e:
                log.info("unbind %s: %s", name, e)
        log.info("Bluetooth controller closed for restart (%s)", ", ".join(ifaces) or "none bound")

    # -- loops ---------------------------------------------------------------------------------
    async def poll(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("check failed")
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), POLL_S)
                await asyncio.sleep(0.5)   # let a burst of signals settle
            except asyncio.TimeoutError:
                pass

    def watch_kmsg(self, path: str = "/dev/kmsg") -> None:
        """Follow the kernel log (from now on) for controller failures."""
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            os.lseek(fd, 0, os.SEEK_END)
        except OSError as e:
            log.warning("kernel log unavailable: %s", e)
            return

        def readable():
            while True:
                try:
                    rec = os.read(fd, 8192)
                except BlockingIOError:
                    return
                except OSError as e:     # EPIPE: we fell behind and lines were overwritten
                    if e.errno == errno.EPIPE:
                        continue
                    return
                if not rec:
                    return
                line = rec.decode("utf-8", "replace").split(";", 1)[-1]
                if self.ladder.kernel_line(line, self.clock()):
                    self.wake.set()
        asyncio.get_running_loop().add_reader(fd, readable)

    async def watch_bluez(self) -> None:
        """Re-check right away when bluetoothd comes or goes or an adapter changes."""
        from dbus_fast import Message, MessageType
        for rule in ("type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',"
                     "arg0='org.bluez'",
                     "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',"
                     "member='PropertiesChanged',arg0='org.bluez.Adapter1'"):
            await self.bus.call(Message(destination="org.freedesktop.DBus",
                                        path="/org/freedesktop/DBus",
                                        interface="org.freedesktop.DBus", member="AddMatch",
                                        signature="s", body=[rule]))

        def handler(msg):
            if msg.message_type == MessageType.SIGNAL and (
                    msg.member == "NameOwnerChanged" or msg.sender != "org.freedesktop.DBus"):
                self.wake.set()
            return None
        self.bus.add_message_handler(handler)


async def _run(cmd: list[str]) -> int:
    try:
        p = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.PIPE)
        _, err = await asyncio.wait_for(p.communicate(), 60.0)
    except (OSError, asyncio.TimeoutError) as e:
        log.warning("%s: %s", " ".join(cmd), e)
        return -1
    if p.returncode:
        log.warning("%s exited %s: %s", " ".join(cmd), p.returncode,
                    err.decode(errors="replace").strip())
    return p.returncode


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    from dbus_fast import BusType
    from dbus_fast.aio import MessageBus
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    g = Guard(bus)
    if "--shutdown" in sys.argv[1:]:
        await g.shutdown()
        return
    try:
        await g.watch_bluez()
    except Exception as e:
        log.warning("BlueZ signals unavailable, polling only: %s", e)
    g.watch_kmsg()
    await g.poll()


if __name__ == "__main__":
    asyncio.run(main())
