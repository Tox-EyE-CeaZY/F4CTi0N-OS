"""Apple TV (Siri) Remote, 1st gen (2015 A1513 / A1962, glass touch surface), over Bluetooth LE.

BlueZ's HID-over-GATT plugin pairs the remote and turns it into a uhid device, but its report map
is vendor-defined only, so the kernel makes a /dev/hidrawN and no input device: out of the box the
remote does nothing. It also sends nothing until feature report 0xF0 is set to 0xAF, again on every
connect. inputd does both through hidraw and feeds a virtual device into InputCore (profile
apple-siri-remote.json). This replaces an earlier GATT-over-D-Bus bridge that could never work:
BlueZ hides the HID service from D-Bus clients once its HoG plugin has claimed it.

Protocol (docs/PROTOCOL.md of github.com/a-funk/open-appleremote, measured on an A1962 with
BlueZ 5.72), all in input report 0xFC:
  byte 1  kind: 0x00 buttons only (3 bytes), 0x01/0x02 touch with 1/2 fingers (14/21 bytes),
          0x10 Siri audio, 0xE0 unlock reply
  byte 2  buttons down right now, in every report:
          0x01 TV/home · 0x02 vol+ · 0x04 vol- · 0x08 play/pause · 0x10 Siri · 0x20 Menu · 0x80 click
  touch   bytes 4-5: the remote's clock, 16-bit LE, 2000 ticks/s; a touch report every 20 ticks
          (100 Hz). Passed on as MSC_TIMESTAMP so the mapper can undo Bluetooth's bunching.
          finger records of 7 bytes from byte 7: X = b0 | (b1 & 0x0F) << 8, Y = b1 >> 4 | b2 << 4,
          both signed 12-bit, +Y up; record byte 6 bits 0-2 = state, finger down in states 3..6.
Gen 2/3 (2021+, aluminium clickpad) remotes use other report ids and are not decoded here.
"""
from __future__ import annotations

import asyncio
import errno
import fcntl
import logging
import os
import re
import time
from pathlib import Path

from .events import AbsRange, DeviceInfo, Ev

log = logging.getLogger(__name__)

BUTTONS = {0x01: "KEY_HOMEPAGE", 0x02: "KEY_VOLUMEUP", 0x04: "KEY_VOLUMEDOWN",
           0x08: "KEY_PLAYPAUSE", 0x10: "KEY_VOICECOMMAND", 0x20: "KEY_MENU", 0x80: "KEY_SELECT"}
REPORT_ID = 0xFC
UNLOCK = bytes([0xF0, 0xAF])           # feature report 0xF0 := 0xAF
KIND_BUTTONS, KIND_TOUCH1, KIND_TOUCH2 = 0x00, 0x01, 0x02
DOWN_STATES = range(3, 7)
CLOCK_HZ = 2000                        # remote clock ticks per second (bytes 4-5 of touch reports)
STATS_TOUCHES = 5                      # log link timing for this many touches per connection
# Measured span: X -1818..-182, Y -1074..612 (+up). Y is flipped so that +y = down, like a screen.
X_RANGE = AbsRange(-1850, -150)
Y_RANGE = AbsRange(-650, 1100)

APPLE_BT = 0x004C                      # Apple's Bluetooth SIG company id (HID vendor over BLE)
GEN1_PRODUCTS = {0x0266, 0x026D}
NAME_RE = re.compile(r"(Siri Remote|Apple TV Remote)", re.I)
SYS_HIDRAW = Path("/sys/class/hidraw")
DEV = Path("/dev")
RESCAN_S = 2.0


def device_info(address: str, product: int = 0x026D) -> DeviceInfo:
    return DeviceInfo(
        path=f"virtual:siri:{address}", name="Apple TV Remote (Siri)", vendor=APPLE_BT,
        product=product, bus="bt", uniq=address.lower(),
        keys=frozenset(set(BUTTONS.values()) | {"BTN_TOUCH"}),
        abs={"ABS_X": X_RANGE, "ABS_Y": Y_RANGE},
    )


def _s12(v: int) -> int:
    return v - 4096 if v & 0x800 else v


def finger(rec: bytes) -> tuple[int, int, int]:
    """7-byte finger record -> (x, y with +y down, state)."""
    x = _s12(rec[0] | (rec[1] & 0x0F) << 8)
    y = _s12(rec[1] >> 4 | rec[2] << 4)
    return x, -y, rec[6] & 0x07


class SiriDecoder:
    """hidraw input reports (report id 0xFC first) -> evdev-style events."""

    def __init__(self):
        self.buttons = 0
        self.touching = False
        self._clock: tuple[float, float] | None = None    # (unwrapped ticks, host time) of the last
        self.arrivals: list[tuple[float, float]] = []     # this touch: (host time, remote seconds)

    def _unwrap(self, raw: int, now: float) -> float:
        """16-bit remote clock -> ticks that keep counting. The clock wraps every 32.8 s, so pick the
        wrap that lands nearest to where our own clock says the remote should be by now."""
        if self._clock is None:
            ticks = float(raw)
        else:
            expect = self._clock[0] + (now - self._clock[1]) * CLOCK_HZ
            ticks = expect + ((raw - expect + 32768) % 65536 - 32768)
        self._clock = (ticks, now)
        return ticks

    def feed(self, data: bytes, now: float | None = None) -> list[Ev]:
        if len(data) < 3 or data[0] != REPORT_ID:
            return []
        now = time.monotonic() if now is None else now
        out: list[Ev] = []
        b = data[2]
        changed = b ^ self.buttons
        for bit, key in BUTTONS.items():
            if changed & bit:
                out.append(Ev("EV_KEY", key, 1 if b & bit else 0))
        self.buttons = b
        kind = data[1]
        if kind in (KIND_TOUCH1, KIND_TOUCH2) and len(data) >= 14:
            x, y, state = finger(data[7:14])
            ticks = self._unwrap(data[4] | data[5] << 8, now)
            if state in DOWN_STATES:
                if not self.touching:
                    self.touching = True
                    self.arrivals = []
                    out.append(Ev("EV_KEY", "BTN_TOUCH", 1))
                self.arrivals.append((now, ticks / CLOCK_HZ))
                out.append(Ev("EV_MSC", "MSC_TIMESTAMP", round(ticks * 1_000_000 / CLOCK_HZ)))
                out.append(Ev("EV_ABS", "ABS_X", x))
                out.append(Ev("EV_ABS", "ABS_Y", y))
            elif self.touching:
                out += self._lift()
        elif kind == KIND_BUTTONS and self.touching:
            out += self._lift()          # touch reports stop when the finger is gone
        if out:
            out.append(Ev("EV_SYN", "SYN_REPORT", 0))
        return out

    def _lift(self) -> list[Ev]:
        self.touching = False
        return [Ev("EV_KEY", "BTN_TOUCH", 0)]

    def release_all(self) -> list[Ev]:
        out = [Ev("EV_KEY", key, 0) for bit, key in BUTTONS.items() if self.buttons & bit]
        self.buttons = 0
        if self.touching:
            out += self._lift()
        if out:
            out.append(Ev("EV_SYN", "SYN_REPORT", 0))
        return out


def link_stats(arrivals: list[tuple[float, float]]) -> str | None:
    """One line on how a touch's reports reached us: the remote's own spacing against the arrival
    spacing. Bunched = arrived within 3 ms of the previous one (same Bluetooth connection event)."""
    if len(arrivals) < 20:
        return None
    host = sorted(b[0] - a[0] for a, b in zip(arrivals, arrivals[1:]))
    remote = sorted(b[1] - a[1] for a, b in zip(arrivals, arrivals[1:]))
    n = len(host)
    bunched = sum(1 for d in host if d < 0.003)

    def ms(v: float) -> str:
        return f"{v * 1000:.0f}"

    return (f"{len(arrivals)} reports, remote every {ms(remote[n // 2])} ms; arrivals p50 "
            f"{ms(host[n // 2])} p90 {ms(host[int(n * 0.9)])} max {ms(host[-1])} ms, "
            f"{100 * bunched // n}% bunched")


def _hiocsfeature(length: int) -> int:
    # _IOC(_IOC_WRITE | _IOC_READ, 'H', 0x06, len)
    return (3 << 30) | (length << 16) | (ord("H") << 8) | 0x06


def read_uevent(node: str, sys_hidraw: Path = SYS_HIDRAW) -> dict[str, str]:
    try:
        text = (sys_hidraw / node / "device" / "uevent").read_text()
    except OSError:
        return {}
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def match(uevent: dict[str, str]) -> int | None:
    """Return the product id if this hidraw node is a gen-1 Siri Remote over Bluetooth."""
    try:
        bus, vendor, product = (int(p, 16) for p in uevent.get("HID_ID", "").split(":"))
    except ValueError:
        return None
    if bus != 0x05 or vendor != APPLE_BT:
        return None
    if product in GEN1_PRODUCTS or NAME_RE.search(uevent.get("HID_NAME", "")):
        return product
    return None


class SiriBridge:
    """Finds Siri Remote hidraw nodes, unlocks them and pumps their reports into InputCore.

    The node appears on every (re)connect and vanishes when the remote sleeps, so we rescan the
    /sys/class/hidraw listing every couple of seconds (cheap) and drop a node on read error.
    Needs read/write on the node: 70-faction.rules gives group `input` access to Apple BT hidraw.
    """

    def __init__(self, core, kick, sys_hidraw: Path = SYS_HIDRAW, dev: Path = DEV):
        self.core, self.kick = core, kick
        self.sys_hidraw, self.dev = sys_hidraw, dev
        self.active: dict[str, tuple[int, str, SiriDecoder]] = {}   # node -> (fd, dev id, decoder)
        self._touches: dict[str, int] = {}                           # node -> touches logged
        self._warned: set[str] = set()

    async def run(self) -> None:
        while True:
            try:
                self.rescan()
            except Exception:
                log.exception("Siri Remote rescan failed")
            await asyncio.sleep(RESCAN_S)

    def rescan(self) -> None:
        try:
            nodes = {p.name for p in self.sys_hidraw.iterdir()}
        except OSError:
            return
        for node in list(self.active):
            if node not in nodes:
                self._detach(node)
        for node in sorted(nodes - self.active.keys()):
            ue = read_uevent(node, self.sys_hidraw)
            product = match(ue)
            if product is not None:
                self._attach(node, ue.get("HID_UNIQ") or node, product)

    def _attach(self, node: str, address: str, product: int) -> None:
        path = self.dev / node
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e:
            if node not in self._warned:
                self._warned.add(node)
                log.warning("Siri Remote %s: cannot open %s: %s", address, path, e)
            return
        try:
            fcntl.ioctl(fd, _hiocsfeature(len(UNLOCK)), UNLOCK)
        except OSError as e:
            # Keep the node: the remote may still answer, and we retry on the next connect.
            log.warning("Siri Remote %s: unlock failed: %s", address, e)
        dev = self.core.add_device(device_info(address, product))
        if dev is None:
            os.close(fd)
            return
        self._warned.discard(node)
        self.active[node] = (fd, dev.id, SiriDecoder())
        self._touches[node] = 0
        asyncio.get_event_loop().add_reader(fd, self._readable, node)
        log.info("Siri Remote %s attached on %s", address, node)

    def _readable(self, node: str) -> None:
        entry = self.active.get(node)
        if not entry:
            return
        fd, dev_id, dec = entry
        while True:
            try:
                data = os.read(fd, 64)
            except BlockingIOError:
                break
            except OSError as e:
                if e.errno not in (errno.EIO, errno.ENODEV):
                    log.warning("Siri Remote %s: read failed: %s", node, e)
                self._detach(node)
                return
            if not data:
                self._detach(node)
                return
            was_touching = dec.touching
            for ev in dec.feed(data):
                self.core.handle(dev_id, ev)
            if was_touching and not dec.touching:
                self._log_touch(node, dec)
        self.kick()

    def _log_touch(self, node: str, dec: SiriDecoder) -> None:
        line = link_stats(dec.arrivals)
        if not line:
            return
        n = self._touches.get(node, 0)
        self._touches[node] = n + 1
        log.log(logging.INFO if n < STATS_TOUCHES else logging.DEBUG, "Siri Remote touch: %s", line)

    def _detach(self, node: str) -> None:
        entry = self.active.pop(node, None)
        self._touches.pop(node, None)
        if not entry:
            return
        fd, dev_id, dec = entry
        try:
            asyncio.get_event_loop().remove_reader(fd)
        except Exception:
            pass
        os.close(fd)
        for ev in dec.release_all():
            self.core.handle(dev_id, ev)
        self.core.remove_device(dev_id)
        self.kick()
        log.info("Siri Remote on %s detached (asleep or gone)", node)
