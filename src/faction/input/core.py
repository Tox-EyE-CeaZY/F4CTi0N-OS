"""InputCore: device registry, modes, learn mode, output routing. No I/O of its own:
devices come from evdev_source / siri bridge, outputs go to an Emitter, signals to a callback.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Protocol

from faction.common.actions import ACTIONS, PROFILES
from . import classify as cls
from .emitter import NAMED_KEYS, Emitter
from .events import Button, Click, DeviceInfo, Ev, Key, Learnable, Pointer, Scroll, Swipe
from .mapper import Mapper
from .profiles import ProfileStore

log = logging.getLogger(__name__)

TRACKED = {"remote", "ir", "gamepad", "keyboard", "media", "touch"}
LEARN_TIMEOUT = 20.0
PASSTHROUGH_MODES = ("gamepad", "passthrough")


class Handle(Protocol):
    def grab(self) -> None: ...
    def ungrab(self) -> None: ...


class Dev:
    def __init__(self, info: DeviceInfo, kind: str, mapper: Mapper, handle: Handle | None):
        self.info, self.kind, self.mapper, self.handle = info, kind, mapper, handle
        self.id = info.id
        self.grabbed = False
        self.battery: int | None = None

    @property
    def usable(self) -> bool:
        return cls.is_usable(self.info, self.kind)

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"id": self.id, "name": self.info.name,
                             "kind": cls.kind_for_api(self.kind),
                             "bus": self.info.bus if self.info.bus in ("bt", "usb", "ir", "virtual") else "usb",
                             "profile": self.mapper.profile.get("id"), "usable": self.usable}
        if self.battery is not None:
            d["battery"] = self.battery
        return d


class InputCore:
    def __init__(self, emitter: Emitter, store: ProfileStore,
                 signal: Callable[..., None] = lambda *a: None,
                 settings: dict[str, Any] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.emitter, self.store, self.signal, self.clock = emitter, store, signal, clock
        self.settings = settings or {}
        self.devices: dict[str, Dev] = {}
        self.mode = "dpad"
        self.learning: tuple[str, str, float] | None = None   # action, device_id ("" any), deadline
        self._usable: bool | None = None

    # ------------------------------------------------------------ devices
    def add_device(self, info: DeviceInfo, handle: Handle | None = None) -> Dev | None:
        kind = cls.classify(info)
        if kind not in TRACKED:
            log.debug("ignoring %s (%s)", info.name, kind)
            return None
        mapper = Mapper(info, kind, self.store.resolve(info, kind),
                        pointer_speed=float(self.settings.get("input.pointer_speed", 1400)),
                        scroll_speed=float(self.settings.get("input.scroll_speed", 12)))
        mapper.mode = self.mode
        dev = Dev(info, kind, mapper, handle)
        if dev.id in self.devices and self.devices[dev.id].info.path != info.path:
            dev.id = f"{dev.id}-{len(self.devices)}"     # two identical pads without serials
        self.devices[dev.id] = dev
        self._apply_grab(dev)
        log.info("device %s: %s kind=%s profile=%s", dev.id, info.name, kind, mapper.profile.get("id"))
        self._changed()
        return dev

    def remove_path(self, path: str) -> None:
        for dev in list(self.devices.values()):
            if dev.info.path == path:
                self.remove_device(dev.id)

    def remove_device(self, dev_id: str) -> None:
        dev = self.devices.pop(dev_id, None)
        if not dev:
            return
        self._dispatch(dev, dev.mapper.release_all())
        if self.learning and self.learning[1] == dev_id:
            self.learning = None
        self._changed()

    def reload_profiles(self) -> None:
        self.store.reload()
        for dev in self.devices.values():
            self._dispatch(dev, dev.mapper.release_all())
            dev.mapper.profile = self.store.resolve(dev.info, dev.kind)

    def _changed(self) -> None:
        self.signal("DevicesChanged", json.dumps(self.list_devices()))
        self.announce()

    def announce(self, force: bool = False) -> None:
        usable = any(d.usable for d in self.devices.values())
        if force or usable != self._usable:
            self._usable = usable
            self.signal("InputDeviceAvailable" if usable else "NoInputDevices")

    def list_devices(self) -> list[dict[str, Any]]:
        return [d.to_json() for d in self.devices.values()]

    def set_battery(self, dev_id: str, percent: int) -> None:
        if dev_id in self.devices:
            self.devices[dev_id].battery = percent

    # ------------------------------------------------------------ grabbing
    def _want_grab(self, dev: Dev) -> bool:
        if dev.kind == "keyboard":          # typing must keep working everywhere
            return False
        if dev.kind == "gamepad":
            return self.mode not in PASSTHROUGH_MODES
        return bool(dev.mapper.profile.get("grab", True))

    def _apply_grab(self, dev: Dev) -> None:
        want = self._want_grab(dev)
        if dev.handle is None or want == dev.grabbed:
            return
        try:
            dev.handle.grab() if want else dev.handle.ungrab()
            dev.grabbed = want
        except OSError as e:
            log.warning("grab(%s)=%s failed: %s", dev.id, want, e)

    def set_mode(self, mode: str) -> bool:
        if mode not in PROFILES:
            return False
        if mode == self.mode:
            return True
        for dev in self.devices.values():
            self._dispatch(dev, dev.mapper.release_all())
        self.mode = mode
        for dev in self.devices.values():
            dev.mapper.mode = mode
            self._apply_grab(dev)
        return True

    # ------------------------------------------------------------ events
    def handle(self, dev_id: str, ev: Ev, now: float | None = None) -> None:
        dev = self.devices.get(dev_id)
        if dev:
            self._dispatch(dev, dev.mapper.feed(ev, self.clock() if now is None else now))

    def poll(self, now: float | None = None) -> float | None:
        """Run timers (long-press, stick pointer, learn timeout). Returns next deadline."""
        now = self.clock() if now is None else now
        if self.learning and now > self.learning[2]:
            log.info("learn timed out")
            self.learning = None
        deadlines = []
        for dev in list(self.devices.values()):
            self._dispatch(dev, dev.mapper.poll(now))
            d = dev.mapper.next_deadline(now)
            if d is not None:
                deadlines.append(d)
        if self.learning:
            deadlines.append(self.learning[2])
        return min(deadlines) if deadlines else None

    def _emits(self, dev: Dev, action: str | None = None) -> bool:
        if dev.kind == "keyboard":
            return False                    # real key already reaches apps; avoid doubles
        if dev.kind == "gamepad" and self.mode in PASSTHROUGH_MODES:
            return action == "home"         # games get the pad; Guide still brings TV home
        return True

    def _dispatch(self, dev: Dev, outs: list) -> None:
        if self.learning and any(isinstance(o, Learnable) for o in outs):
            action, want_dev, _ = self.learning
            if not want_dev or want_dev == dev.id:
                lr = next(o for o in outs if isinstance(o, Learnable))
                self.store.bind(dev.id, lr.code, action)
                dev.mapper.forget(lr.ev_code)
                dev.mapper.profile = self.store.resolve(dev.info, dev.kind)
                self.learning = None
                self.signal("Learned", action, dev.id, lr.code)
                return
        for o in outs:
            if isinstance(o, Key):
                if o.value == 1:
                    self.signal("Action", o.action, dev.id)
                if o.action.startswith("launch:"):
                    continue
                if self._emits(dev, o.action):
                    self.emitter.action(o.action, o.value)
            elif isinstance(o, Button):
                self.signal("Button", o.name, dev.id)
            elif isinstance(o, Swipe):
                self.signal("Action", f"swipe:{o.direction}", dev.id)
            elif not self._emits(dev):
                continue
            elif isinstance(o, Pointer):
                self.emitter.rel(o.dx, o.dy)
            elif isinstance(o, Scroll):
                self.emitter.rel(0, 0, wheel=o.dy, hwheel=o.dx)
            elif isinstance(o, Click):
                self.emitter.key("BTN_LEFT" if o.button == "left" else "BTN_RIGHT", o.value)

    # ------------------------------------------------------------ learn
    def start_learn(self, action: str, device_id: str = "") -> bool:
        if not (action in ACTIONS or action.startswith("launch:")):
            return False
        if device_id and device_id not in self.devices:
            return False
        self.learning = (action, device_id, self.clock() + LEARN_TIMEOUT)
        return True

    def cancel_learn(self) -> None:
        self.learning = None

    def reset_device(self, device_id: str) -> None:
        self.store.reset(device_id)
        dev = self.devices.get(device_id)
        if dev:
            dev.mapper.profile = self.store.resolve(dev.info, dev.kind)

    # ------------------------------------------------------------ injection (phone, OSK, apps)
    def inject_action(self, action: str, source: str = "api") -> bool:
        if action not in ACTIONS and not action.startswith("launch:"):
            return False
        self.signal("Action", action, source)
        if not action.startswith("launch:"):
            self.emitter.action(action, 1)
            self.emitter.action(action, 0)
        return True

    def inject_text(self, text: str) -> int:
        return self.emitter.text(text)

    def inject_key(self, name: str) -> bool:
        k = NAMED_KEYS.get(name) or (name if name.startswith("KEY_") else None)
        if not k:
            return False
        self.emitter.tap_key(k)
        return True

    def inject_pointer(self, dx: int, dy: int) -> None:
        self.emitter.rel(dx, dy)

    def inject_click(self, button: str = "left") -> None:
        k = {"right": "BTN_RIGHT", "middle": "BTN_MIDDLE"}.get(button, "BTN_LEFT")
        self.emitter.key(k, 1)
        self.emitter.key(k, 0)

    def inject_scroll(self, dx: int, dy: int) -> None:
        self.emitter.rel(0, 0, wheel=dy, hwheel=dx)
