"""paird policy: when to seek, which device to auto-pair, state for the shell.

Backend-agnostic: ``bt`` is a ``bluez.BlueZ`` (or a test fake) exposing ``adapter``,
``devices``, ``on_device``/``on_removed``/``on_adapter`` callbacks and async
``power_on/start_discovery/stop_discovery/pair/remove``.

State machine (ARCHITECTURE.md §8):
  idle --(no usable input for NO_INPUT_GRACE_S / user request)--> seeking
  seeking --(nearest eligible device stable for SETTLE_S)--> pairing --> idle (or seeking)
"""
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import classify as cls
from .proximity import RssiTracker

log = logging.getLogger("faction.paird")

IDLE, SEEKING, PAIRING = "idle", "seeking", "pairing"
NO_INPUT_GRACE_S = 5.0
# A paired remote/pad that isn't connected is usually asleep: BLE remotes drop the link after a
# few seconds idle and reconnect on the next key press. At boot give it time to do that before
# offering to pair a new one; later, never pop up "looking for remotes" over a film because the
# remote dozed off (that also starts discovery, which slows its reconnect on combo chips).
BONDED_BOOT_GRACE_S = 30.0
REPOWER_DELAY_S = 1.0
SETTLE_S = 1.5            # after the first "near" device, wait this long so a nearer one can win
FAIL_BLOCK_S = 30.0       # don't auto-retry a device that just failed
USER_SEEK_TIMEOUT_S = 120.0
CONTINUOUS_SCAN_S = 180.0  # then duty-cycle discovery (Wi-Fi/BT coexistence on combo chips)
DUTY_ON_S, DUTY_OFF_S = 20.0, 40.0


@dataclass
class Candidate:
    path: str
    address: str
    name: str
    kind: str
    pairing_mode: bool
    tracker: RssiTracker = field(default_factory=RssiTracker)


class PairingManager:
    def __init__(self, bt, settings: dict[str, Any] | None = None, *, ir_available: bool = False,
                 clock: Callable[[], float] = time.monotonic):
        s = settings or {}
        self.bt = bt
        self.threshold = int(s.get("pairing.rssi_threshold", -60))
        self.auto = bool(s.get("pairing.auto", True))
        self.ir_available = ir_available
        self.clock = clock

        self.state = IDLE
        self.reason = ""
        self.candidates: dict[str, Candidate] = {}
        self.pairing_path: str | None = None
        self.blocked: dict[str, float] = {}
        self.bt_ok = False

        self._no_input_since: float | None = None
        self._booted = False          # first no-input episode is "boot", later ones "lost"
        self._had_input = False
        self._dismissed = False
        self._ir_active = False
        self.bridged_inputs = 0      # remotes inputd decodes itself (no evdev node), from inputd
        self._settle: asyncio.Task | None = None
        self._timeout: asyncio.Task | None = None
        self._scanner: asyncio.Task | None = None
        self._last_emit = 0.0

        # Outputs (service wires these to D-Bus signals / shell prompts).
        self.on_state: Callable[[str], None] = lambda js: None
        self.on_paired: Callable[[str, str, str], None] = lambda a, n, k: None
        self.on_failed: Callable[[str, str], None] = lambda a, r: None
        self.on_code: Callable[[str, str, str], None] = lambda a, n, code: None

        bt.on_device = self._on_device
        bt.on_removed = self._on_removed
        bt.on_adapter = self._on_adapter
        bt.on_powered = self._on_powered
        self._last_inputs: tuple[int, int, int] | None = None

    # -- state -------------------------------------------------------------
    def snapshot(self) -> dict:
        now = self.clock()
        cands = []
        for c in self.candidates.values():
            rssi = c.tracker.value(now)
            if rssi is None or c.kind == cls.OTHER and not c.name:
                continue
            cands.append({"address": c.address, "name": c.name or c.address, "kind": c.kind,
                          "rssi": rssi, "near": c.tracker.is_near(self.threshold, now=now)})
        cands.sort(key=lambda x: -x["rssi"])
        return {"state": self.state, "reason": self.reason, "bluetooth": self.bt_ok,
                "ir": self.ir_available, "candidates": cands}

    def state_json(self) -> str:
        return json.dumps(self.snapshot())

    def _emit(self, force: bool = True) -> None:
        now = self.clock()
        if not force and now - self._last_emit < 1.0:   # RSSI updates: max 1 Hz to the shell
            return
        self._last_emit = now
        self.on_state(self.state_json())

    def _set_state(self, state: str) -> None:
        if state != self.state:
            log.info("state %s -> %s (%s)", self.state, state, self.reason)
            self.state = state
        self._emit()

    # -- BlueZ events --------------------------------------------------------
    def _on_adapter(self, ok: bool) -> None:
        self.bt_ok = ok
        if ok and self.state == SEEKING:
            asyncio.ensure_future(self._start_scan())
        elif ok:
            # Paired remotes can only reconnect to a powered adapter. Don't rely on BlueZ's
            # AutoEnable (or the desktop's applet remembering "off"): a TV box keeps BT on.
            asyncio.ensure_future(self._power_on())
        self._emit()

    def _on_powered(self, on: bool) -> None:
        self.bt_ok = on
        if on and self.state == SEEKING:
            asyncio.ensure_future(self._start_scan())
        elif not on:
            # Something switched it off (desktop applet, firmware hiccup). Switch it back on;
            # faction-btguard (root) takes over if this doesn't work (rfkill, dead controller).
            asyncio.get_event_loop().call_later(
                REPOWER_DELAY_S, lambda: asyncio.ensure_future(self._power_on()))
        self._emit()

    async def _power_on(self) -> None:
        try:
            await self.bt.power_on(pairable=False)
        except Exception as e:
            log.warning("power on failed: %s", e)

    def _on_removed(self, path: str) -> None:
        if self.candidates.pop(path, None):
            self._emit(force=False)

    def _on_device(self, path: str, props: dict) -> None:
        if props.get("Paired") or props.get("Bonded"):
            if self.candidates.pop(path, None):
                self._emit(force=False)
            return
        c = self.candidates.get(path)
        if c is None:
            c = Candidate(path, props.get("Address", ""), "", cls.OTHER, True)
            self.candidates[path] = c
        c.address = props.get("Address", c.address)
        c.name = cls.display_name(props) or c.name
        c.kind = cls.classify(props)
        c.pairing_mode = cls.in_pairing_mode(props)
        if "RSSI" in props and props["RSSI"] is not None:
            c.tracker.add(props["RSSI"], self.clock())
        if self.state == SEEKING:
            self._emit(force=False)
            self._maybe_autopair()

    # -- auto-pair -----------------------------------------------------------
    def eligible(self) -> list[Candidate]:
        now = self.clock()
        out = []
        for c in self.candidates.values():
            if c.kind not in cls.AUTO_KINDS or not c.pairing_mode:
                continue
            if self.blocked.get(c.path, 0) > now:
                continue
            if c.tracker.is_near(self.threshold, now=now):
                out.append(c)
        out.sort(key=lambda c: -(c.tracker.value(now) or -999))
        return out

    def _maybe_autopair(self) -> None:
        if not self.auto or self.state != SEEKING or self._settle:
            return
        if self.eligible():
            self._settle = asyncio.ensure_future(self._settle_then_pair())

    async def _settle_then_pair(self) -> None:
        try:
            await asyncio.sleep(SETTLE_S)
            if self.state != SEEKING:
                return
            best = self.eligible()
            if best:
                await self.pair_path(best[0].path)
        finally:
            self._settle = None
            if self.state == SEEKING:
                self._maybe_autopair()

    # -- public API (D-Bus methods map 1:1) -----------------------------------
    async def start_seeking(self, reason: str = "user") -> None:
        self.reason = reason or "user"
        if reason == "user":
            self._dismissed = False
        self._cancel(self._timeout)
        if self.reason == "user":
            self._timeout = asyncio.ensure_future(self._user_timeout())
        if self.state == SEEKING:
            self._emit()
            return
        self._set_state(SEEKING)
        await self._start_scan()

    async def stop_seeking(self, dismissed: bool = True) -> None:
        if dismissed and self.reason in ("boot", "lost"):
            self._dismissed = True   # don't nag again until input situation changes
        for t in (self._settle, self._timeout, self._scanner):
            self._cancel(t)
        self._settle = self._timeout = self._scanner = None
        await self.bt.stop_discovery()
        self.reason = ""
        self._set_state(IDLE)

    async def pair_address(self, address: str) -> bool:
        path = self._path_for(address)
        if path is None:
            self.on_failed(address, "unknown device")
            return False
        return await self.pair_path(path)

    async def pair_path(self, path: str) -> bool:
        c = self.candidates.get(path)
        props = self.bt.devices.get(path, {})
        address = c.address if c else props.get("Address", path)
        name = (c.name if c else cls.display_name(props)) or address
        kind = c.kind if c else cls.classify(props)
        if self.pairing_path:
            return False
        prev = self.state
        self.pairing_path = path
        self._set_state(PAIRING)
        self._cancel(self._scanner)
        self._scanner = None
        await self.bt.stop_discovery()   # pairing is much more reliable with inquiry off
        try:
            await self.bt.pair(path)
        except Exception as e:  # BluezError or transport error
            if getattr(e, "bonded", False):
                # The bond and trust are in place; only the first connect failed. Removing the
                # device here would throw the pairing away and leave the remote blinking for a
                # host that forgot it. It reconnects by itself on its next key press.
                log.warning("paired %s (%s) but first connect failed: %s", name, address, e)
            else:
                return await self._pair_failed(path, address, name, prev, e)
        if self.bt.devices.get(path, {}).get("Bonded") is False:
            log.warning("%s (%s) paired without bonding: it will be forgotten on reboot",
                        name, address)
        log.info("paired %s %s (%s)", kind, name, address)
        self.pairing_path = None
        self.candidates.pop(path, None)
        if self.reason == "user":
            self.state = SEEKING      # Settings screen: keep looking for more devices
            self._emit()
            await self._start_scan()
        else:
            await self.stop_seeking(dismissed=False)
        self.on_paired(address, name, kind)
        return True

    async def _pair_failed(self, path: str, address: str, name: str, prev: str,
                           e: Exception) -> bool:
        reason = getattr(e, "name", "") or str(e)
        log.warning("pair %s (%s) failed: %s", name, address, e)
        self.blocked[path] = self.clock() + FAIL_BLOCK_S
        await self.bt.remove(path)   # clear half-made bonds (DS4 etc. need this)
        self.candidates.pop(path, None)
        self.pairing_path = None
        self.on_failed(address, reason)
        if prev == SEEKING or self.reason:
            self.state = SEEKING
            self._emit()
            await self._start_scan()
        else:
            self._set_state(IDLE)
        return False

    async def forget(self, address: str) -> None:
        path = self._path_for(address)
        if path:
            await self.bt.remove(path)

    # -- agent hooks ---------------------------------------------------------
    def agent_allows(self, device_path: str) -> bool:
        """Agent accepts the device we're pairing, or ones the user already trusted."""
        if device_path == self.pairing_path:
            return True
        return bool(self.bt.devices.get(device_path, {}).get("Trusted"))

    def agent_show_code(self, device_path: str, code: str) -> None:
        props = self.bt.devices.get(device_path, {})
        self.on_code(props.get("Address", ""), props.get("Name") or "device", code)

    # -- input presence ------------------------------------------------------
    def note_ir_activity(self) -> None:
        """inputd saw a key from an IR remote: that's a working input."""
        self._ir_active = True
        self.update_inputs(1)

    def bonded_inputs(self) -> tuple[int, int]:
        """(paired remotes/pads/keyboards, how many of them are connected right now)."""
        bonded = connected = 0
        for props in self.bt.devices.values():
            if not (props.get("Paired") or props.get("Bonded")):
                continue
            if cls.classify(props) not in cls.AUTO_KINDS:
                continue
            bonded += 1
            if props.get("Connected"):
                connected += 1
        return bonded, connected

    def update_inputs(self, count: int) -> None:
        """Called periodically with the number of usable input devices."""
        if self._ir_active:
            count += 1
        count += self.bridged_inputs
        bonded, connected = self.bonded_inputs()
        # A connected HID device counts even before its input node shows up.
        count = max(count, connected)
        if (count, bonded, connected) != self._last_inputs:
            self._last_inputs = (count, bonded, connected)
            log.info("inputs: %d usable; Bluetooth remotes/pads: %d paired, %d connected%s",
                     count, bonded, connected, "" if self.bt_ok else " (Bluetooth off)")
        now = self.clock()
        if count > 0:
            self._no_input_since = None
            self._booted = True
            self._had_input = True
            self._dismissed = False
            if self.state == SEEKING and self.reason in ("boot", "lost"):
                asyncio.ensure_future(self.stop_seeking(dismissed=False))
            return
        if self._no_input_since is None:
            self._no_input_since = now
        if self.state != IDLE or self._dismissed:
            return
        reason = "lost" if self._had_input else "boot"
        grace = NO_INPUT_GRACE_S
        if bonded and self.bt_ok:
            if reason == "lost":
                return               # paired remote asleep: it reconnects on a key press
            grace = BONDED_BOOT_GRACE_S
        if now - self._no_input_since >= grace:
            self._booted = True
            asyncio.ensure_future(self.start_seeking(reason))

    # -- internals -----------------------------------------------------------
    def _path_for(self, address: str) -> str | None:
        a = address.upper()
        for p, props in self.bt.devices.items():
            if str(props.get("Address", "")).upper() == a:
                return p
        for p, c in self.candidates.items():
            if c.address.upper() == a:
                return p
        return None

    async def _start_scan(self) -> None:
        if not self.bt.adapter:
            return
        self._cancel(self._scanner)
        try:
            await self.bt.power_on()
            await self.bt.start_discovery()
        except Exception as e:
            log.warning("discovery failed: %s", e)
            return
        self._scanner = asyncio.ensure_future(self._duty_cycle())

    async def _duty_cycle(self) -> None:
        try:
            await asyncio.sleep(CONTINUOUS_SCAN_S)
            while self.state == SEEKING:
                await self.bt.stop_discovery()
                await asyncio.sleep(DUTY_OFF_S)
                await self.bt.start_discovery()
                await asyncio.sleep(DUTY_ON_S)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("discovery failed: %s", e)

    async def _user_timeout(self) -> None:
        await asyncio.sleep(USER_SEEK_TIMEOUT_S)
        if self.state == SEEKING and self.reason == "user":
            await self.stop_seeking(dismissed=False)

    @staticmethod
    def _cancel(t: asyncio.Task | None) -> None:
        if t and not t.done() and t is not asyncio.current_task():
            t.cancel()
