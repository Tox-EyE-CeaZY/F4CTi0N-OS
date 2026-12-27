"""InputCore: device registry, modes, learn mode, output routing. No I/O of its own:
devices come from evdev_source / siri bridge, outputs go to an Emitter, signals to a callback.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Protocol

from faction.common.actions import ACTIONS, PROFILES
from faction.common import vt
from . import classify as cls
from .emitter import NAMED_KEYS, Emitter
from .events import Button, Click, DeviceInfo, Ev, Key, Learnable, Pointer, Scroll, Swipe
from .mapper import Mapper
from .profiles import ProfileStore

log = logging.getLogger(__name__)

# System actions beyond common.actions.ACTIONS. They have no standard key, so they are delivered
# only as Action signals (system bus), which the shell/greeter/session see even while Steam or the
# desktop has focus. "none" unbinds a button.
SYSTEM_ACTIONS = ("mode_switch", "switch:tv", "switch:steam", "switch:desktop", "quick_menu", "mouse_mode",
                  "none")
SIGNAL_ONLY_PREFIXES = ("launch:", "switch:")
SIGNAL_ONLY = {"mode_switch", "quick_menu", "mouse_mode", "tv_on", "tv_off"}
# A TV power backend reporting what a remote's own IR Power press just sent the TV (docs/TV-POWER.md).
# InjectAction only; not offered for remapping.
TV_ACTIONS = ("tv_on", "tv_off")
# On a text console (tty2.., Claude Remote Control on tty8) the shell isn't on screen, so these
# buttons send "console_return" instead; faction-system switches back to the TV's VT.
CONSOLE_RETURN_FROM = {"mode_switch", "quick_menu", "switch:tv"}


def valid_action(action: str) -> bool:
    return (action in ACTIONS or action in SYSTEM_ACTIONS or action in TV_ACTIONS
            or (action.startswith("launch:") and len(action) > 7))


def signal_only(action: str) -> bool:
    return action in SIGNAL_ONLY or action.startswith(SIGNAL_ONLY_PREFIXES)


def action_catalog() -> list[dict[str, str]]:
    """What the remap UI offers. launch:<app id> is added by the UI per installed app."""
    labels = {"up": "Up", "down": "Down", "left": "Left", "right": "Right", "select": "Select / OK",
              "back": "Back", "home": "Home", "menu": "Menu / options", "play_pause": "Play / pause",
              "next": "Next / fast forward", "prev": "Previous / rewind", "vol_up": "Volume up",
              "vol_down": "Volume down", "mute": "Mute", "power": "Power / sleep", "search": "Search",
              "keyboard": "On-screen keyboard", "mode_switch": "Mode switcher (F4CTi0N / Steam / Desktop)",
              "switch:tv": "Go to F4CTi0N", "switch:steam": "Go to Steam", "switch:desktop": "Go to Desktop",
              "quick_menu": "Quick menu", "mouse_mode": "Mouse mode (on / off)", "none": "Do nothing"}
    return [{"action": a, "label": labels.get(a, a)} for a in (*ACTIONS, *SYSTEM_ACTIONS)]


TRACKED = {"remote", "ir", "gamepad", "keyboard", "media", "touch"}
LEARN_TIMEOUT = 20.0
STUCK_S = 20.0          # a button "held" this long with the device otherwise silent lost its release
HOLD_LEARN_S = 0.8      # in learn mode, holding a button this long binds it as a long press
HOLD_MS = 700           # the long-press time stored for such a binding
# "android": like "gamepad" (pads go straight to Android), but the remote's Back is Android's own
# Back key (KEY_BACK). KEY_ESC only falls back to Back where the app doesn't take Escape itself.
# "android_app": the same, for an Android app opened from its own Faction tile. Home is Faction's
# alone there: sent on, it took Android to its launcher behind Faction, so coming back to the app
# showed Android's home screen first (and an app reopened that way restarted instead of resuming).
PASSTHROUGH_MODES = ("gamepad", "android", "android_app", "passthrough")
ANDROID_MODES = ("android", "android_app")
ANDROID_APP_SHELL_ACTIONS = ("home",)
# Volume is the shell's (PipeWire, one step per press, its own bar). In android mode the key is not
# sent on, or Android also moves its own level and draws its own bar: a doubled step and two bars.
ANDROID_SHELL_ACTIONS = ("vol_up", "vol_down", "mute")
BROWSER_DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
BROWSER_POINTER_INTERVAL = 1 / 60
# Edge scrolling in mouse mode (PlayStation browser style): keep pushing the cursor against a screen
# edge and the page scrolls that way. inputd can't read the cursor, so it tracks it: gamescope moves
# it by our unaccelerated deltas and clamps it to the window, and so does _move. Re-synced (warped to
# the middle) whenever mouse mode turns on.
EDGE_DWELL_S = 0.2       # pushing for this long at the edge before scrolling: a swipe that just ends there doesn't
EDGE_IDLE_S = 0.25       # no outward push for this long: the next push starts over (dwell again)
EDGE_PX_PER_NOTCH = 80   # pushed-past pixels per wheel notch: a faster push scrolls faster
EDGE_RAMP_START, EDGE_RAMP_S = 0.3, 1.0   # scrolling starts at 30% speed and reaches full speed in 1 s
DEFAULT_SCREEN = (1920, 1080)
# How the mouse-mode toast names a button: action-keyed hold rules use the action, others the key.
_BUTTON_NAMES = {"play_pause": "Play/Pause", "back": "Back", "home": "Home", "menu": "Menu",
                 "select": "OK", "search": "Search", "BTN_THUMBR": "the right stick",
                 "BTN_THUMBL": "the left stick", "BTN_START": "Menu", "BTN_SELECT": "View",
                 "BTN_MODE": "Guide", "KEY_PLAYPAUSE": "Play/Pause", "KEY_BACK": "Back", "KEY_MENU": "Menu"}


def _button_name(code: str) -> str:
    if code in _BUTTON_NAMES:
        return _BUTTON_NAMES[code]
    c = code.split(":", 1)[-1]
    for pre in ("BTN_", "KEY_"):
        c = c[len(pre):] if c.startswith(pre) else c
    return c.replace("_", " ").title()


class Handle(Protocol):
    def grab(self) -> None: ...
    def ungrab(self) -> None: ...


class Dev:
    def __init__(self, info: DeviceInfo, kind: str, mapper: Mapper, handle: Handle | None):
        self.info, self.kind, self.mapper, self.handle = info, kind, mapper, handle
        self.id = info.id
        self.grabbed = False
        self.battery: int | None = None
        self.held: dict[str, float] = {}     # actions this device pressed and has not released
        self.last_seen = 0.0                 # last event of any kind, key repeats included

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
                 clock: Callable[[], float] = time.monotonic,
                 on_text_vt: Callable[[], bool] = vt.on_text_vt):
        self.emitter, self.store, self.signal, self.clock = emitter, store, signal, clock
        self.on_text_vt = on_text_vt
        self.settings = settings or {}
        self.devices: dict[str, Dev] = {}
        self.mode = "dpad"
        self.mouse = False               # mouse mode: arrows / sticks / touch move a cursor, OK clicks
        self._browser_held: dict[tuple[str, str], tuple[float, float]] = {}
        self.touch_pointer = False       # touch surfaces act as a mouse (browser in front)
        self.screen = DEFAULT_SCREEN     # cursor bounds (the shell sends the real size: SetScreenSize)
        self._pos = [DEFAULT_SCREEN[0] / 2, DEFAULT_SCREEN[1] / 2]   # where the cursor should be
        self._edge: list = [None, None]  # per axis: [direction, first push, last push, pushed px]
        self.learning: tuple[str, str, float] | None = None   # action, device_id ("" any), deadline
        self.skip_codes: set[str] = set()                       # a tap on one of these skips (sweep)
        # learn press waiting for release (tap) or HOLD_LEARN_S (long press):
        # [action, device_id, code, ev_code, pressed_at]
        self._learn_press: list | None = None
        self._now = 0.0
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
        mapper.mode = "pointer" if self.mouse else self.mode
        mapper.touch_pointer = self.touch_pointer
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
        if self._learn_press and self._learn_press[1] == dev_id:
            self._learn_press = None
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
            return self.mouse or self.mode not in PASSTHROUGH_MODES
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
        self._browser_held.clear()
        self.mode = mode
        for dev in self.devices.values():     # mouse mode outlives this; the shell ends it on app change
            dev.mapper.mode = "pointer" if self.mouse else mode
            self._apply_grab(dev)
        return True

    def set_mouse(self, on: bool, source: str = "api") -> None:
        """Mouse mode, in any app and in Faction itself: d-pad / stick / touch surface move the
        cursor, OK clicks. Controllers are taken back from a game while it is on. Signals
        MouseModeChanged(on, source, hint): hint names the button that toggles it on that device."""
        on = bool(on)
        if on == self.mouse:
            return
        for dev in self.devices.values():
            self._dispatch(dev, dev.mapper.release_all())
        self.mouse = on
        self._browser_held.clear()
        for dev in self.devices.values():
            dev.mapper.mode = "pointer" if on else self.mode
            self._apply_grab(dev)
        if on:
            self._center_cursor()   # shows the cursor, and puts it where the tracking says it is
        self.signal("MouseModeChanged", on, source, self.mouse_hint(source))

    def set_screen(self, width: int, height: int) -> None:
        if width > 0 and height > 0:
            self.screen = (int(width), int(height))
            self._pos = [min(self._pos[0], width - 1), min(self._pos[1], height - 1)]

    def _center_cursor(self) -> None:
        """Into the top-left corner (gamescope clamps the overshoot), then to the middle."""
        w, h = self.screen
        self.emitter.rel(-4 * w, -4 * h)
        self.emitter.rel(w // 2, h // 2)
        self._pos = [float(w // 2), float(h // 2)]
        self._edge = [None, None]

    def _move(self, dx: int, dy: int) -> None:
        """Move the cursor; in mouse mode, a push past a screen edge scrolls instead (after
        EDGE_DWELL_S of pushing, so a swipe or step that merely reaches the edge doesn't)."""
        self.emitter.rel(dx, dy)
        now = self._now
        wheel = [0, 0]
        for axis, d in ((0, dx), (1, dy)):
            if not d:
                continue
            hi = self.screen[axis] - 1
            want = self._pos[axis] + d
            self._pos[axis] = min(max(want, 0.0), float(hi))
            over = want - self._pos[axis]
            e = self._edge[axis]
            if not over or not self.mouse:
                self._edge[axis] = None          # moving freely, or back off the edge
                continue
            sign = 1 if over > 0 else -1
            if e is None or e[0] != sign or now - e[2] > EDGE_IDLE_S:
                e = self._edge[axis] = [sign, now, now, 0.0]
            e[2] = now
            if now - e[1] < EDGE_DWELL_S:
                continue
            ramp = min(1.0, EDGE_RAMP_START + (1 - EDGE_RAMP_START) * (now - e[1] - EDGE_DWELL_S) / EDGE_RAMP_S)
            e[3] += abs(over) * ramp
            n = int(e[3] // EDGE_PX_PER_NOTCH)
            if n:
                e[3] -= n * EDGE_PX_PER_NOTCH
                wheel[axis] = n * sign
        if wheel[0] or wheel[1]:   # wheel up is positive: pushing down scrolls down
            self.emitter.rel(0, 0, wheel=-wheel[1], hwheel=wheel[0])

    def held_actions(self) -> list[str]:
        return sorted({a for dev in self.devices.values() for a in dev.held})

    def toggle_mouse(self, source: str = "api") -> None:
        self.set_mouse(not self.mouse, source)

    def mouse_hint(self, device_id: str) -> str:
        """"hold Play/Pause", "press the right stick", or "" when that device has no mouse-mode
        button (phone, Settings, quick menu)."""
        dev = self.devices.get(device_id)
        if not dev:
            return ""
        p = dev.mapper.profile
        for src, rule in (p.get("hold") or {}).items():
            if isinstance(rule, dict) and rule.get("action") == "mouse_mode":
                return "hold " + _button_name(src)
        for sec in ("keys", "scancodes"):
            for code, act in (p.get(sec) or {}).items():
                if act == "mouse_mode":
                    return "press " + _button_name(code)
        return ""

    def set_touch_pointer(self, on: bool) -> None:
        """Touch surfaces (Siri Remote) become a mouse, everything else keeps its mode: the
        browser needs a pointer, but the same remote's neighbours still navigate by arrows."""
        on = bool(on)
        if on == self.touch_pointer:
            return
        for dev in self.devices.values():
            self._dispatch(dev, dev.mapper.release_all())
        self.touch_pointer = on
        for dev in self.devices.values():
            dev.mapper.touch_pointer = on

    # ------------------------------------------------------------ events
    def handle(self, dev_id: str, ev: Ev, now: float | None = None) -> None:
        dev = self.devices.get(dev_id)
        if dev:
            now = self.clock() if now is None else now
            self._now = now
            dev.last_seen = now              # key repeats (value 2) count: the button is still there
            self._dispatch(dev, dev.mapper.feed(ev, now))
            lp = self._learn_press
            if lp and lp[1] == dev_id and ev.type == "EV_KEY" and ev.code == lp[3] and ev.value == 0:
                self._finish_learn(hold=now - lp[4] >= HOLD_LEARN_S)

    def poll(self, now: float | None = None) -> float | None:
        """Run timers (long-press, stick pointer, learn timeout). Returns next deadline."""
        now = self.clock() if now is None else now
        self._now = now
        for name in self.emitter.release_stale(time.monotonic()):
            log.warning("released %s: held with no release", name)
        if self.learning and now > self.learning[2]:
            log.info("learn timed out")
            self.learning = None
        if self._learn_press and now - self._learn_press[4] >= HOLD_LEARN_S:
            self._finish_learn(hold=True)
        deadlines = []
        for dev in list(self.devices.values()):
            self._release_stuck(dev, now)
            if dev.held:
                deadlines.append(max(min(dev.held.values()), dev.last_seen) + STUCK_S)
            self._dispatch(dev, dev.mapper.poll(now))
            d = dev.mapper.next_deadline(now)
            if d is not None:
                deadlines.append(d)
        if self.learning:
            deadlines.append(self.learning[2])
        if self._learn_press:
            deadlines.append(self._learn_press[4] + HOLD_LEARN_S)
        for (device_id, direction), (started, due) in list(self._browser_held.items()):
            if now >= due:
                step = int(4 + 16 * min(1, now - started))
                dx, dy = BROWSER_DIRECTIONS[direction]
                self._move(dx * step, dy * step)
                due = now + BROWSER_POINTER_INTERVAL
            self._browser_held[(device_id, direction)] = started, due
            deadlines.append(due)
        return min(deadlines) if deadlines else None

    def _release_stuck(self, dev: Dev, now: float) -> None:
        """A remote that dropped off (or lost a Bluetooth packet) can leave a button down for good, and
        a held key blocks that key for every other remote. A button still held after STUCK_S with the
        device otherwise silent is let go; real holds keep sending key repeats (or other events)."""
        if not dev.held or now - max(min(dev.held.values()), dev.last_seen) < STUCK_S:
            return
        log.warning("%s: %s still held after %.0f s with no events; releasing",
                    dev.id, ", ".join(sorted(dev.held)), STUCK_S)
        outs = dev.mapper.release_all()
        for action in list(dev.held):                  # the mapper may not know it (state lost)
            if not any(isinstance(o, Key) and o.action == action for o in outs):
                outs.append(Key(action, 0))
        self._dispatch(dev, outs)
        dev.held.clear()
        for key in [k for k in self._browser_held if k[0] == dev.id]:
            del self._browser_held[key]

    def _emits(self, dev: Dev, action: str | None = None) -> bool:
        if dev.kind == "keyboard":
            return False                    # real key already reaches apps; avoid doubles
        if dev.kind == "gamepad" and self.mode in PASSTHROUGH_MODES and not self.mouse:
            return action == "home"         # games get the pad; Guide still brings TV home
        return True

    def _dispatch(self, dev: Dev, outs: list) -> None:
        lr = next((o for o in outs if isinstance(o, Learnable)), None)
        if lr and self._learn_press and self._learn_press[1] == dev.id:
            dev.mapper.forget(lr.ev_code)       # another button while one is held for learning
            return
        if self.learning and lr:
            action, want_dev, _ = self.learning
            if not want_dev or want_dev == dev.id:
                dev.mapper.forget(lr.ev_code)
                self.learning = None
                if lr.ev_code:   # a real key: wait for its release (tap) or HOLD_LEARN_S (hold)
                    self._learn_press = [action, dev.id, lr.code, lr.ev_code, self._now]
                else:            # bare IR scancode: no release event, always a tap
                    self._learn_press = [action, dev.id, lr.code, "", self._now]
                    self._finish_learn(hold=False)
                return
        if lr and dev.kind in ("remote", "ir", "media", "gamepad") and not any(
                isinstance(o, (Key, Click)) for o in outs) and not dev.mapper.has_hold(lr.ev_code):
            # a button nothing is bound to: the shell can offer "Program this button?"
            self.signal("Unbound", dev.id, lr.code)
        for o in outs:
            if isinstance(o, Key):
                if o.value == 1:
                    dev.held[o.action] = self._now
                else:
                    dev.held.pop(o.action, None)
                if o.action == "mouse_mode":
                    if o.value == 1:
                        self.signal("Action", o.action, dev.id)
                        self.toggle_mouse(dev.id)
                    continue
                if o.value == 1:
                    if o.action in CONSOLE_RETURN_FROM and self._text_vt():
                        self.signal("Action", "console_return", dev.id)
                    else:
                        self.signal("Action", o.action, dev.id)
                if signal_only(o.action):
                    continue
                if self._emits(dev, o.action):
                    self._emit_action(o.action, o.value, dev.id)
            elif isinstance(o, Button):
                self.signal("Button", o.name, dev.id)
            elif isinstance(o, Swipe):
                self.signal("Action", f"swipe:{o.direction}", dev.id)
            elif not self._emits(dev):
                continue
            elif isinstance(o, Pointer):
                self._move(o.dx, o.dy)
            elif isinstance(o, Scroll):
                self.emitter.rel(0, 0, wheel=o.dy, hwheel=o.dx)
            elif isinstance(o, Click):
                self.emitter.key("BTN_LEFT" if o.button == "left" else "BTN_RIGHT", o.value)

    def _emit_action(self, action: str, value: int, device_id: str) -> None:
        browser = self.mode == "browser"
        if browser and (action == "menu" or (self.mouse and action == "back")):
            if value == 1:              # the browser's own toggle: Menu on, Menu or Back off
                self.toggle_mouse(device_id)
            return
        if self.mouse and action in BROWSER_DIRECTIONS:
            key = (device_id, action)
            if value == 0:
                self._browser_held.pop(key, None)
            elif key not in self._browser_held:
                dx, dy = BROWSER_DIRECTIONS[action]
                self._move(dx * 5, dy * 5)
                self._browser_held[key] = self._now, self._now + BROWSER_POINTER_INTERVAL
            return
        if self.mouse and action == "select":
            self.emitter.key("BTN_LEFT", value)
            return
        if browser and self.mouse and action == "search":
            self.emitter.key("KEY_F11", value)
            return
        if self.mode in ANDROID_MODES and action in ANDROID_SHELL_ACTIONS:
            return                      # the shell sets the system volume; Android must not step it too
        if self.mode == "android_app" and action in ANDROID_APP_SHELL_ACTIONS:
            return                      # Home goes to Faction only; the app stays as it is behind it
        if (browser or self.mode in ANDROID_MODES) and action == "back":
            self.emitter.key("KEY_BACK", value)
            return
        self.emitter.action(action, value)

    def _text_vt(self) -> bool:
        try:
            return bool(self.on_text_vt())
        except Exception:
            return False

    # ------------------------------------------------------------ learn
    def start_learn(self, action: str, device_id: str = "", skip_codes=()) -> bool:
        """The next button pressed is bound to action: a tap as a normal press, held for
        HOLD_LEARN_S as a long press only. In a setup sweep, a tap on a skip_codes button
        (one set earlier in the sweep) binds nothing and signals LearnSkipped instead."""
        if not valid_action(action):
            return False
        if device_id and device_id not in self.devices:
            return False
        self.learning = (action, device_id, self.clock() + LEARN_TIMEOUT)
        self.skip_codes = set(skip_codes or ())
        self._learn_press = None
        return True

    def cancel_learn(self) -> None:
        self.learning = None
        self._learn_press = None
        self.skip_codes = set()

    def _finish_learn(self, hold: bool) -> None:
        action, dev_id, code, _ev_code, _t = self._learn_press
        self._learn_press = None
        skips, self.skip_codes = self.skip_codes, set()
        dev = self.devices.get(dev_id)
        if not dev:
            return
        if not hold and code in skips:
            self.signal("LearnSkipped", action, dev_id, code)
            return
        self.store.bind(dev_id, code, action, hold_ms=HOLD_MS if hold else 0)
        dev.mapper.profile = self.store.resolve(dev.info, dev.kind)
        self.signal("Learned", action, dev_id, ("hold:" + code) if hold else code)

    def reset_device(self, device_id: str) -> None:
        self.store.reset(device_id)
        dev = self.devices.get(device_id)
        if dev:
            dev.mapper.profile = self.store.resolve(dev.info, dev.kind)

    def bindings(self, device_id: str) -> dict[str, Any]:
        """Effective bindings for the remap UI: what each button does now, and what was learned."""
        dev = self.devices.get(device_id)
        if not dev:
            return {}
        p = dev.mapper.profile
        return {"device_id": device_id, "profile": p.get("id"), "keys": p.get("keys") or {},
                "scancodes": p.get("scancodes") or {}, "hold": p.get("hold") or {},
                "learned": self.store.load_learned(device_id)}

    # ------------------------------------------------------------ injection (phone, OSK, apps)
    def inject_action(self, action: str, source: str = "api") -> bool:
        if not valid_action(action) or action == "none":
            return False
        self.signal("Action", action, source)
        if action == "mouse_mode":
            self.toggle_mouse(source)
        elif not signal_only(action):
            self._emit_action(action, 1, source)
            self._emit_action(action, 0, source)
        return True

    def inject_text(self, text: str) -> int:
        return self.emitter.text(text)

    def inject_key(self, name: str) -> bool:
        if name == "BrowserAddress":
            if self.mode != "browser":
                return False
            self.emitter.key("KEY_LEFTCTRL", 1)
            try:
                self.emitter.tap_key("KEY_L")
            finally:
                self.emitter.key("KEY_LEFTCTRL", 0)
            return True
        k = NAMED_KEYS.get(name) or (name if name.startswith("KEY_") else None)
        if not k:
            return False
        self.emitter.tap_key(k)
        return True

    def inject_pointer(self, dx: int, dy: int) -> None:
        self._now = self.clock()
        self._move(dx, dy)

    def inject_click(self, button: str = "left") -> None:
        k = {"right": "BTN_RIGHT", "middle": "BTN_MIDDLE"}.get(button, "BTN_LEFT")
        self.emitter.key(k, 1)
        self.emitter.key(k, 0)

    def inject_scroll(self, dx: int, dy: int) -> None:
        self.emitter.rel(0, 0, wheel=dy, hwheel=dx)
