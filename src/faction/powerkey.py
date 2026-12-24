"""faction-powerkeyd: hold Power to restart, whatever state the rest of the system is in.

Runs as root, outside the TV session, locked in memory at real-time priority, and only reads
KEY_POWER from every input device that has one (the Mac's power button, and the "F4CTi0N Remote"
device inputd re-emits remote buttons on). It never grabs a device, so a tap still reaches the
shell (Sleep).

- Hold HOLD_S: clean restart (`systemctl reboot`).
- If the machine is still up GRACE_S later (a stuck shutdown), or Power is held FORCE_S: forced
  restart through the kernel (sysrq: sync, remount read-only, reboot). Needs only the kernel.
  A second hold during the restart forces too. A device that vanishes mid-hold (Bluetooth remote
  during shutdown) no longer counts as held. Bluetooth is detached before sysrq.
- ACPI power buttons report press and release together, so they can't be held; on those,
  TRIPLE_N presses within TRIPLE_S do the same as a hold.
- Remotes whose Power fires IR (onn) send no Bluetooth key, so faction-tvird reports their presses
  through the FIFO REMOTE_FIFO: "1" down, "0" up, "L" lost (link gone or tvird stopping).

The kernel side is covered too: kernel.panic restarts after a panic (sysctl.d), and systemd's
hardware watchdog restarts the machine if PID 1 itself stops responding (system.conf.d).
"""
from __future__ import annotations

import ctypes
import logging
import os
import select
import subprocess
import sys
import threading
import time
from typing import Callable

log = logging.getLogger("faction.powerkey")

HOLD_S = 3.0
# Forcing skips every driver's shutdown: the 2015 MBP's Bluetooth chip, reset that way with a live
# remote link, comes back hung until a cold power-off. So forcing needs a clear signal: a 15 s hold,
# a second deliberate hold during the restart, or a shutdown that is really stuck (GRACE_S; a staged
# OS update is finalized during shutdown and can take a while).
FORCE_S = 15.0
GRACE_S = 90.0
TRIPLE_N = 3
TRIPLE_S = 2.5
INSTANT_S = 0.05          # press+release closer than this = a button that can't be held (ACPI)
RESCAN_S = 3.0
REMOTE_FIFO = "/run/faction-powerkey/remote"
REMOTE_DEV = "remote-ir"


class HoldWatcher:
    """Pure logic. feed() presses/releases, poll() the clock; both return "reboot", "force" or None."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.down: dict[str, float] = {}      # device -> pressed at
        self.taps: dict[str, list[float]] = {}
        self.reboot_at: float | None = None
        self.forced = False

    def lost(self, dev: str) -> None:
        """The device went away (a Bluetooth remote drops off when bluetoothd stops during the
        restart): no release will ever come, so it isn't held any more."""
        self.down.pop(dev, None)

    def feed(self, dev: str, value: int, now: float | None = None) -> str | None:
        now = self.clock() if now is None else now
        if value == 1:
            if dev not in self.down:                 # ignore autorepeat-style duplicate presses
                self.down[dev] = now
            return None
        if value == 0 and dev in self.down:
            pressed = self.down.pop(dev)
            if now - pressed <= INSTANT_S and dev != REMOTE_DEV:   # BLE batches the IR remote's down+up
                taps = [t for t in self.taps.get(dev, []) if now - t <= TRIPLE_S] + [now]
                self.taps[dev] = taps
                if len(taps) >= TRIPLE_N:
                    self.taps[dev] = []
                    return self._reboot(now)
        return None

    def poll(self, now: float | None = None) -> str | None:
        now = self.clock() if now is None else now
        for pressed in self.down.values():
            held = now - pressed
            if held >= FORCE_S:
                return self._force()
            if held >= HOLD_S and self.reboot_at is None:
                return self._reboot(now)
            if held >= HOLD_S and self.reboot_at is not None and pressed > self.reboot_at:
                return self._force()                # a second hold while restarting: don't wait
        if self.reboot_at is not None and now - self.reboot_at >= GRACE_S:
            return self._force()
        return None

    def next_deadline(self, now: float | None = None) -> float | None:
        now = self.clock() if now is None else now
        ds = []
        for pressed in self.down.values():
            if self.reboot_at is None or pressed > self.reboot_at:
                ds.append(pressed + HOLD_S)
            ds.append(pressed + FORCE_S)
        if self.reboot_at is not None and not self.forced:
            ds.append(self.reboot_at + GRACE_S)
        return max(0.0, min(ds) - now) if ds else None

    def _reboot(self, now: float) -> str | None:
        if self.reboot_at is not None:
            return None
        self.reboot_at = now
        return "reboot"

    def _force(self) -> str | None:
        if self.forced:
            return None
        self.forced = True
        return "force"


# ------------------------------------------------------------------ actions
SYSRQ = "/proc/sysrq-trigger"


def clean_reboot() -> None:
    log.warning("Power held: restarting")
    try:
        subprocess.Popen(["systemctl", "reboot", "--no-block"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.error("systemctl reboot failed (%s); forcing", e)
        force_reboot()


BTUSB = "/sys/bus/usb/drivers/btusb"


def close_bluetooth(btusb: str = BTUSB) -> None:
    """Detach the Bluetooth controller so the kernel closes it before a forced restart (sysrq
    skips driver shutdown). Kernel-only, quick, harmless if there is none."""
    try:
        ifaces = sorted(n for n in os.listdir(btusb) if ":" in n)
    except OSError:
        return
    for name in ifaces:
        try:
            with open(os.path.join(btusb, "unbind"), "w") as f:
                f.write(name)
        except OSError as e:
            log.error("btusb unbind %s failed: %s", name, e)


def force_reboot(sysrq: str = SYSRQ, sleep: Callable[[float], None] = time.sleep,
                 btusb: str = BTUSB) -> None:
    """Emergency sync, remount read-only, reboot. Works with userspace wedged."""
    log.warning("forcing a restart through the kernel")
    close_bluetooth(btusb)
    for key, wait in (("s", 1.5), ("u", 1.0), ("b", 0.0)):
        try:
            with open(sysrq, "w") as f:
                f.write(key)
        except OSError as e:
            log.error("sysrq %s failed: %s", key, e)
        if wait:
            sleep(wait)


def _lock_memory() -> None:
    """Keep the daemon paged in so it still runs when the system is thrashing."""
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        if libc.mlockall(3) != 0:          # MCL_CURRENT | MCL_FUTURE
            log.info("mlockall failed: errno %d", ctypes.get_errno())
    except OSError:
        pass


# ------------------------------------------------------------------ devices
def _power_devices(known: dict) -> None:
    """Open every /dev/input/event* that can send KEY_POWER (not grabbed). known: path -> device."""
    from evdev import InputDevice, ecodes
    try:
        paths = {os.path.join("/dev/input", n) for n in os.listdir("/dev/input") if n.startswith("event")}
    except OSError:
        return
    for p in list(known):
        if p not in paths:
            try:
                known.pop(p).close()
            except Exception:
                pass
    for p in paths - set(known):
        try:
            dev = InputDevice(p)
        except OSError:
            continue
        if ecodes.KEY_POWER in dev.capabilities().get(ecodes.EV_KEY, []):
            log.info("watching %s (%s)", p, dev.name)
            known[p] = dev
        else:
            dev.close()


def open_remote_fifo(path: str = REMOTE_FIFO, group: str = "faction") -> int | None:
    """Create the FIFO faction-tvird (user faction) writes IR Power presses to. Opened read-write so
    it never reports EOF when no writer is attached. -> fd, or None."""
    import grp
    import stat
    try:
        gid = grp.getgrnam(group).gr_gid
    except KeyError:
        gid = None
    d = os.path.dirname(path)
    try:
        os.makedirs(d, mode=0o750, exist_ok=True)
        try:
            if not stat.S_ISFIFO(os.lstat(path).st_mode):
                os.unlink(path)
        except FileNotFoundError:
            pass
        if not os.path.exists(path):
            os.mkfifo(path, 0o620)
        os.chmod(d, 0o750)
        os.chmod(path, 0o620)
        if gid is not None:
            os.chown(d, 0, gid)
            os.chown(path, 0, gid)
        return os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except OSError as e:
        log.error("remote Power FIFO %s: %s", path, e)
        return None


def feed_remote(w: HoldWatcher, data: bytes, now: float | None = None) -> list[str | None]:
    """Apply what faction-tvird wrote to the FIFO."""
    out = []
    for c in data.decode("ascii", "ignore"):
        if c == "1":
            out.append(w.feed(REMOTE_DEV, 1, now))
        elif c == "0":
            out.append(w.feed(REMOTE_DEV, 0, now))
        elif c == "L":
            w.lost(REMOTE_DEV)
    return out


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    try:
        from evdev import ecodes
    except ImportError:
        log.error("python3-evdev missing")
        return 1
    _lock_memory()
    w = HoldWatcher()
    devices: dict = {}
    last_scan = 0.0
    fifo = open_remote_fifo()

    def act(what):
        if what == "reboot":
            threading.Thread(target=clean_reboot, daemon=True).start()
        elif what == "force":
            force_reboot()

    while True:
        now = time.monotonic()
        if now - last_scan >= RESCAN_S:
            _power_devices(devices)
            for gone in [d for d in w.down if d not in devices]:
                w.lost(gone)
            last_scan = now
        timeout = w.next_deadline()
        timeout = RESCAN_S if timeout is None else min(RESCAN_S, timeout + 0.01)
        by_fd = {d.fd: (p, d) for p, d in devices.items()}
        try:
            ready, _, _ = select.select(list(by_fd) + ([fifo] if fifo is not None else []), [], [], timeout)
        except (OSError, ValueError):
            ready = []
            last_scan = 0.0
        for fd in ready:
            if fd == fifo:
                try:
                    for what in feed_remote(w, os.read(fifo, 256)):
                        act(what)
                except BlockingIOError:
                    pass
                except OSError as e:
                    log.error("remote Power FIFO: %s", e)
                continue
            path, dev = by_fd[fd]
            try:
                for ev in dev.read():
                    if ev.type == ecodes.EV_KEY and ev.code == ecodes.KEY_POWER and ev.value in (0, 1):
                        act(w.feed(path, ev.value))
            except OSError:
                devices.pop(path, None)
                w.lost(path)
        act(w.poll())


if __name__ == "__main__":
    sys.exit(run())
