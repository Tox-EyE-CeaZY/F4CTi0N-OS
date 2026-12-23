"""Per-device mapper: raw events in, F4CTi0N outputs out. Pure logic, clock passed in.

Modes (set by the shell via SetProfile on app focus):
  dpad      sticks/hat/touch -> arrow actions (shell, TV apps)
  pointer   stick or touch surface -> mouse pointer, select -> left click (browser)
  keyboard  as dpad
  gamepad / passthrough   core stops re-emitting gamepads; mapper still runs for home
"""
from __future__ import annotations

import math
from typing import Any

from .events import (AbsRange, Button, Click, DeviceInfo, Ev, Key, Learnable, Pointer,
                     Scroll, Swipe)
from .touchsmooth import OUT_HZ, TouchResampler

PRESS_T, RELEASE_T = 0.6, 0.4          # stick hysteresis
TRIG_PRESS, TRIG_RELEASE = 0.6, 0.3
DEADZONE = 0.15
POINTER_HZ = 60.0
TOUCH_SETTLE_FRAMES = 2     # landing frames are noisy: the gesture origin starts after them
TOUCH_LIFT_FRAMES = 2       # ... and so are the frames before the lift: the end point is older
TAP_MAX_S, TAP_MAX_MOVE = 0.30, 0.04      # a tap: short touch, barely moved (fractions of the pad)
DEFAULT_STEP, DEFAULT_FLICK, DEFAULT_EDGE = 0.10, 0.05, 0.5
OPP = {"left": "right", "right": "left", "up": "down", "down": "up"}
PAD_BUTTONS = {"BTN_SOUTH": "a", "BTN_EAST": "b", "BTN_WEST": "x", "BTN_NORTH": "y",
               "BTN_TL": "lb", "BTN_TR": "rb", "BTN_MODE": "guide", "BTN_START": "start",
               "BTN_SELECT": "select", "BTN_DPAD_UP": "up", "BTN_DPAD_DOWN": "down",
               "BTN_DPAD_LEFT": "left", "BTN_DPAD_RIGHT": "right"}


def tap(action: str) -> list:
    return [Key(action, 1), Key(action, 0)]


def _norm(value: int, r: AbsRange) -> float:
    half = (r.max - r.min) / 2 or 1
    return max(-1.0, min(1.0, (value - (r.max + r.min) / 2) / half))


class Mapper:
    def __init__(self, info: DeviceInfo, kind: str, profile: dict[str, Any],
                 pointer_speed: float = 1400.0, scroll_speed: float = 12.0):
        self.info, self.kind, self.profile = info, kind, profile
        self.mode = "dpad"
        self.pointer_speed, self.scroll_speed = pointer_speed, scroll_speed
        self._scan: int | None = None
        self._scan_used = False
        self._down: dict[str, str | None] = {}            # code -> action bound at press time
        self._hold: dict[str, list] = {}                   # code -> [action, deadline, rule, fired]
        self._axis_dir: dict[str, str | None] = {}         # axis code -> currently pressed action
        self._stick: dict[str, list[float]] = {}           # stick name -> [x, y]
        self._acc = [0.0, 0.0, 0.0, 0.0]                   # fractional pointer/scroll accumulators
        self._last_poll: float | None = None
        # touch surface
        self._touching = False
        self._t_xy: list[int | None] = [None, None]
        self._t_origin: list[int] | None = None
        self._t_start: list[int] | None = None
        self._t_last: list[int] | None = None
        self._t_time = 0.0
        self._t_n = 0                                      # frames since the finger landed
        self._t_hist: list[list[int]] = []                 # recent positions (lift guard)
        self._t_steps = 0                                  # d-pad steps emitted during this touch
        self._t_clicked = False                            # the surface was clicked during it
        self.touch_pointer = False                         # shell: the app in front wants a mouse
        self._t_ts: float | None = None                    # device timestamp of this frame (s)
        self._rs = TouchResampler()                        # touch -> steady pointer motion
        self._t_acc = [0.0, 0.0]                           # sub-pixel remainder of touch motion

    # ---------------------------------------------------------------- config
    @property
    def keys(self) -> dict[str, str]:
        return self.profile.get("keys") or {}

    @property
    def scancodes(self) -> dict[str, str]:
        return self.profile.get("scancodes") or {}

    @property
    def axes(self) -> dict[str, dict]:
        return self.profile.get("axes") or {}

    def _pointer_cfg(self) -> dict[str, str]:
        return self.profile.get("pointer") or {}

    # ---------------------------------------------------------------- events
    def feed(self, ev: Ev, now: float) -> list:
        if ev.type == "EV_MSC" and ev.code == "MSC_SCAN":
            self._scan, self._scan_used = ev.value, False
            return []
        if ev.type == "EV_MSC" and ev.code == "MSC_TIMESTAMP":
            self._t_ts = ev.value / 1e6
            return []
        if ev.type == "EV_KEY":
            return self._key(ev, now)
        if ev.type == "EV_ABS":
            return self._abs(ev, now)
        if ev.type == "EV_SYN" and ev.code == "SYN_REPORT":
            out = []
            if self._scan is not None and not self._scan_used:
                out += self._scan_only(self._scan, now)
            self._scan = None
            out += self._touch_frame(now)
            return out
        return []

    def _lookup(self, code: str, scan: int | None) -> str | None:
        if scan is not None:
            a = self.scancodes.get(hex(scan))
            if a:
                return a
        return self.keys.get(code)

    def _key(self, ev: Ev, now: float) -> list:
        if ev.value == 2:                       # kernel autorepeat; uinput soft-repeats for us
            return []
        if ev.code == "BTN_TOUCH" and self._is_touch():
            return self._touch_state(ev.value == 1, now)
        scan = self._scan
        self._scan_used = True
        if ev.value == 1:
            raw = [Button(PAD_BUTTONS[ev.code])] if self.kind == "gamepad" and ev.code in PAD_BUTTONS else []
            learn = Learnable(f"scan:{hex(scan)}" if scan is not None and not ev.code.startswith("BTN_")
                              else ev.code, ev.code)
            action = self._lookup(ev.code, scan)
            if action == "select" and self._is_touch():
                self._t_clicked = True
                if not self._pointer_on():
                    action = self._zone() or action        # click on an edge = that arrow
            self._down[ev.code] = action
            rule = self._button_hold(ev.code, scan)
            if action or rule:
                return raw + [learn] + self._press(ev.code, action, now, rule)
            return raw + [learn]
        action = self._down.pop(ev.code, None)
        if action or ev.code in self._hold:
            return self._release(ev.code, action)
        return []

    def _button_hold(self, code: str, scan: int | None) -> dict | None:
        """Per-button long-press binding ("hold": {"KEY_X" | "scan:0x..": {"ms", "action"}}).
        Action-keyed rules ("hold": {"back": ...}) are handled in _press."""
        hold = self.profile.get("hold") or {}
        rule = hold.get(f"scan:{hex(scan)}") if scan is not None else None
        rule = rule or hold.get(code)
        return rule if isinstance(rule, dict) and rule.get("action") else None

    def _scan_only(self, scan: int, now: float) -> list:
        """IR scancode without a keymap entry: learnable, and a tap if bound."""
        out: list = [Learnable(f"scan:{hex(scan)}")]
        a = self.scancodes.get(hex(scan))
        if a:
            out += self._out_tap(a)
        return out

    # press / release with long-press rules and pointer-mode clicks
    def _press(self, code: str, action: str | None, now: float, rule: dict | None = None) -> list:
        rule = rule or (self.profile.get("hold") or {}).get(action or "")
        if rule:
            self._hold[code] = [action, now + rule.get("ms", 700) / 1000.0, rule, False]
            return []
        return self._out(action, 1) if action else []

    def _release(self, code: str, action: str | None) -> list:
        h = self._hold.pop(code, None)
        if h:   # released before the hold fired: a tap (nothing, for a hold-only button)
            return [] if h[3] or not h[0] else self._out_tap(h[0])
        return self._out(action, 0) if action else []

    def _pointer_on(self) -> bool:
        """Pointer behaviour: the whole mode, or just this touch surface (browser in front)."""
        return self.mode == "pointer" or (self.touch_pointer and self._is_touch())

    def _out(self, action: str, value: int) -> list:
        if self._pointer_on() and action == "select":
            # the cursor trails the finger by a few ms: catch up so the click lands under it
            return self._t_flush() + [Click("left", value)]
        return [Key(action, value)]

    def _out_tap(self, action: str) -> list:
        return self._out(action, 1) + self._out(action, 0)

    # ---------------------------------------------------------------- axes
    def _abs(self, ev: Ev, now: float) -> list:
        if self._is_touch() and ev.code in ("ABS_X", "ABS_Y"):
            self._t_xy[0 if ev.code == "ABS_X" else 1] = ev.value
            return []
        cfg = self.axes.get(ev.code)
        r = self.info.abs.get(ev.code)
        if not cfg:
            return []
        t = cfg.get("type", "stick")
        if t == "hat":
            d = cfg["neg"] if ev.value < 0 else cfg["pos"] if ev.value > 0 else None
            return self._set_dir(ev.code, d)
        if r is None:
            return []
        if t == "trigger":
            n = (ev.value - r.min) / ((r.max - r.min) or 1)
            cur = self._axis_dir.get(ev.code)
            if cur is None and n > TRIG_PRESS:
                return self._set_dir(ev.code, cfg["action"])
            if cur is not None and n < TRIG_RELEASE:
                return self._set_dir(ev.code, None)
            return []
        # stick
        v = _norm(ev.value, r)
        stick = cfg.get("stick", "left")
        axis = cfg.get("axis") or ("x" if ev.code.endswith("X") else "y")
        vec = self._stick.setdefault(stick, [0.0, 0.0])
        vec[0 if axis == "x" else 1] = v
        if self.mode == "pointer" and stick in (self._pointer_cfg().get("move"),
                                                self._pointer_cfg().get("scroll")):
            return self._set_dir(ev.code, None)   # release any nav held from dpad mode
        cur = self._axis_dir.get(ev.code)
        if abs(v) > PRESS_T:
            want = cfg["neg"] if v < 0 else cfg["pos"]
            if want != cur:
                return self._set_dir(ev.code, want)
        elif abs(v) < RELEASE_T and cur:
            return self._set_dir(ev.code, None)
        return []

    def _set_dir(self, code: str, action: str | None) -> list:
        cur = self._axis_dir.get(code)
        if cur == action:
            return []
        out: list = []
        if cur:
            out += self._out(cur, 0)
        self._axis_dir[code] = action
        if action:
            if self.kind == "gamepad" and action in OPP:
                out.append(Button(action))
            out += self._out(action, 1)
        return out

    # ---------------------------------------------------------------- touch surface
    def _is_touch(self) -> bool:
        return "BTN_TOUCH" in self.info.keys and "ABS_X" in self.info.abs and self.kind != "mouse"

    def _touch_cfg(self, key: str, default: float) -> float:
        try:
            return float((self.profile.get("touch") or {}).get(key, default))
        except (TypeError, ValueError):
            return default

    def _t_ranges(self) -> tuple[float, float]:
        rx = self.info.abs["ABS_X"]
        ry = self.info.abs.get("ABS_Y", rx)
        return float((rx.max - rx.min) or 1), float((ry.max - ry.min) or 1)

    def _zone(self, xy=None) -> str | None:
        """Where on the surface: "select" for the middle, else the nearest edge as an arrow.
        None when the position isn't known or edge zones are off (touch.edge = 0)."""
        xy = xy or (self._t_xy if None not in self._t_xy else self._t_last)
        edge = self._touch_cfg("edge", DEFAULT_EDGE)
        if not xy or edge <= 0:
            return None
        rx, ry = self._t_ranges()
        ax, ay = self.info.abs["ABS_X"], self.info.abs.get("ABS_Y", self.info.abs["ABS_X"])
        nx = (xy[0] - (ax.min + ax.max) / 2) / (rx / 2)
        ny = (xy[1] - (ay.min + ay.max) / 2) / (ry / 2)
        if max(abs(nx), abs(ny)) < edge:
            return "select"
        if abs(nx) >= abs(ny):
            return "right" if nx > 0 else "left"
        return "down" if ny > 0 else "up"

    def _touch_state(self, down: bool, now: float) -> list:
        out: list = []
        if down and not self._touching:
            out += self._t_flush()                     # finish the last touch's trailing motion
            self._rs.clear()
            self._touching, self._t_origin, self._t_start, self._t_last = True, None, None, None
            self._t_time, self._t_n, self._t_hist = now, 0, []
            self._t_steps, self._t_clicked = 0, False
        elif not down and self._touching:
            self._touching = False
            out += self._touch_end(now)
            self._t_xy, self._t_last = [None, None], None
        return out

    def _touch_end(self, now: float) -> list:
        """Finger lifted: a short drag that was too small for a step still counts as a flick, and
        a short light touch is a tap (an edge = one arrow press, a mouse click in pointer mode)."""
        if self._t_start is None or not self._t_hist:
            return []
        # the last frames before the lift are noisy: end the gesture where the finger was before them
        end = self._t_hist[max(0, len(self._t_hist) - 1 - TOUCH_LIFT_FRAMES)]
        rx, ry = self._t_ranges()
        dx, dy = end[0] - self._t_start[0], end[1] - self._t_start[1]
        fx, fy = abs(dx) / rx, abs(dy) / ry
        quick = now - self._t_time < 0.6
        out: list = []
        if self._pointer_on():
            if (now - self._t_time < TAP_MAX_S and max(fx, fy) < TAP_MAX_MOVE
                    and not self._t_clicked and self._touch_cfg("tap_to_click", 1)):
                out += self._t_flush() + [Click("left", 1), Click("left", 0)]
            return out
        if quick and max(fx, fy) > self._touch_cfg("flick", DEFAULT_FLICK):
            direction = ("right" if dx > 0 else "left") if fx >= fy else ("down" if dy > 0 else "up")
            if max(fx, fy) > 0.3:
                out.append(Swipe(direction))
            if not self._t_steps:
                out += self._out_tap(direction)
        elif (now - self._t_time < TAP_MAX_S and max(fx, fy) < TAP_MAX_MOVE
              and not self._t_clicked and not self._t_steps):
            zone = self._zone(self._t_start)
            if zone and zone != "select":
                out += self._out_tap(zone)
        return out

    def _touch_frame(self, now: float) -> list:
        if not self._touching or None in self._t_xy:
            return []
        xy = [int(self._t_xy[0]), int(self._t_xy[1])]  # type: ignore[arg-type]
        self._t_n += 1
        self._t_hist = (self._t_hist + [xy])[-(TOUCH_LIFT_FRAMES + 1):]
        if self._t_n <= TOUCH_SETTLE_FRAMES:
            return []
        if self._t_origin is None:
            self._t_origin, self._t_start, self._t_last = list(xy), list(xy), list(xy)
            if self._pointer_on():
                self._rs.add(xy[0], xy[1], now, self._t_ts)
            return []
        rx, ry = self._t_ranges()
        out: list = []
        if self._pointer_on():
            # not moved here: poll() plays the path back at a steady rate (touchsmooth.py)
            self._rs.add(xy[0], xy[1], now, self._t_ts)
        else:
            step = self._touch_cfg("step", DEFAULT_STEP)
            dx, dy = xy[0] - self._t_origin[0], xy[1] - self._t_origin[1]
            if abs(dx) / rx >= step and abs(dx) / rx >= abs(dy) / ry:
                out += self._out_tap("right" if dx > 0 else "left")
                self._t_origin, self._t_steps = list(xy), self._t_steps + 1
            elif abs(dy) / ry >= step:
                out += self._out_tap("down" if dy > 0 else "up")
                self._t_origin, self._t_steps = list(xy), self._t_steps + 1
        self._t_last = xy
        return out

    def _t_motion(self, d: tuple[float, float]) -> list:
        """Surface units -> whole pixels, keeping the remainder so slow moves aren't lost."""
        rx, _ = self._t_ranges()
        scale = 1920 * 1.4 / rx * (self.pointer_speed / 1400.0)
        self._t_acc[0] += d[0] * scale
        self._t_acc[1] += d[1] * scale
        px, py = int(self._t_acc[0]), int(self._t_acc[1])
        self._t_acc[0] -= px
        self._t_acc[1] -= py
        return [Pointer(px, py)] if px or py else []

    def _t_flush(self) -> list:
        if not self._is_touch() or not self._rs.pending():
            return []
        return self._t_motion(self._rs.flush())

    def _t_playing(self) -> bool:
        if not self._is_touch():
            return False
        if not self._pointer_on():
            self._rs.clear()
            return False
        return self._rs.pending()

    # ---------------------------------------------------------------- timers
    def next_deadline(self, now: float) -> float | None:
        ds = [h[1] for h in self._hold.values() if not h[3]]
        if self.mode == "pointer" and self._stick_active():
            ds.append(now + 1.0 / POINTER_HZ)
        if self._t_playing():
            ds.append(now + 1.0 / OUT_HZ)
        return min(ds) if ds else None

    def _stick_active(self) -> bool:
        pc = self._pointer_cfg()
        for s in (pc.get("move"), pc.get("scroll")):
            v = self._stick.get(s or "")
            if v and math.hypot(*v) > DEADZONE:
                return True
        return False

    def poll(self, now: float) -> list:
        out: list = []
        for code, h in self._hold.items():
            if not h[3] and now >= h[1]:
                h[3] = True
                out += self._out_tap(h[2]["action"])
        if self._t_playing():
            out += self._t_motion(self._rs.step(now))
        if self.mode == "pointer" and self._stick_active():
            dt = min(0.1, now - self._last_poll) if self._last_poll else 1.0 / POINTER_HZ
            pc = self._pointer_cfg()
            mv = self._stick.get(pc.get("move") or "")
            if mv:
                for i in (0, 1):
                    v = mv[i] if abs(mv[i]) > DEADZONE else 0.0
                    self._acc[i] += math.copysign(abs(v) ** 1.7, v) * self.pointer_speed * dt
                dx, dy = int(self._acc[0]), int(self._acc[1])
                self._acc[0] -= dx
                self._acc[1] -= dy
                if dx or dy:
                    out.append(Pointer(dx, dy))
            sc = self._stick.get(pc.get("scroll") or "")
            if sc:
                for i in (0, 1):
                    v = sc[i] if abs(sc[i]) > DEADZONE else 0.0
                    self._acc[2 + i] += v * self.scroll_speed * dt
                sx, sy = int(self._acc[2]), int(self._acc[3])
                self._acc[2] -= sx
                self._acc[3] -= sy
                if sx or sy:
                    out.append(Scroll(sx, -sy))      # stick up = wheel up
            self._last_poll = now
        else:
            self._last_poll = None
        return out

    def has_hold(self, ev_code: str) -> bool:
        return ev_code in self._hold

    def forget(self, ev_code: str) -> None:
        """Learn mode consumed this press: its release must not emit anything."""
        if ev_code:
            self._down[ev_code] = None
            self._hold.pop(ev_code, None)

    def release_all(self) -> list:
        """On mode switch or device loss: release everything held so nothing sticks."""
        out: list = []
        for code, a in list(self._down.items()):
            if a and code not in self._hold:
                out += self._out(a, 0)
        for code, a in list(self._axis_dir.items()):
            if a:
                out += self._out(a, 0)
        self._down.clear()
        self._hold.clear()
        self._axis_dir.clear()
        return out
