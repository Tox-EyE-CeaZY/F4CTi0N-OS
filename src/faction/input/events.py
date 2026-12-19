"""Hardware-free event and device model.

Everything above the evdev adapter works on event *names* ("EV_KEY", "KEY_UP", "ABS_X"),
so tests and virtual sources (Siri Remote bridge, phone) never need python3-evdev.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Ev:
    type: str          # EV_KEY | EV_ABS | EV_REL | EV_MSC | EV_SYN
    code: str          # KEY_UP, BTN_SOUTH, ABS_X, MSC_SCAN, SYN_REPORT ...
    value: int
    ts: float = 0.0


@dataclass
class AbsRange:
    min: int
    max: int
    flat: int = 0


@dataclass
class DeviceInfo:
    path: str                      # /dev/input/eventN or virtual:<name>
    name: str
    vendor: int = 0
    product: int = 0
    bus: str = "usb"               # usb | bt | ir | virtual | internal | other
    phys: str = ""
    uniq: str = ""
    keys: frozenset[str] = frozenset()     # EV_KEY codes the device can send
    abs: dict[str, AbsRange] = field(default_factory=dict)
    rels: frozenset[str] = frozenset()
    msc: frozenset[str] = frozenset()

    @property
    def usb_id(self) -> str:
        return f"{self.vendor:04x}:{self.product:04x}"

    @property
    def id(self) -> str:
        """Stable id: same remote gets the same id (and learned bindings) across reboots."""
        tail = self.uniq or self.name
        slug = re.sub(r"[^a-z0-9]+", "-", tail.lower()).strip("-")[:40] or "dev"
        return f"{self.bus}-{self.usb_id}-{slug}"


# Output of the mapper -------------------------------------------------------

@dataclass(frozen=True)
class Key:
    action: str
    value: int          # 1 press, 0 release


@dataclass(frozen=True)
class Pointer:
    dx: int
    dy: int


@dataclass(frozen=True)
class Scroll:
    dx: int
    dy: int


@dataclass(frozen=True)
class Click:
    button: str         # left | right
    value: int


@dataclass(frozen=True)
class Swipe:
    direction: str      # up | down | left | right


@dataclass(frozen=True)
class Learnable:
    """A raw press the learn mode can bind: code is 'KEY_FOO' or 'scan:0x1e3b'."""
    code: str
    ev_code: str = ""   # the EV_KEY code pressed (empty for scancode-only IR presses)


@dataclass(frozen=True)
class Button:
    """Raw gamepad button press (Xbox-style passkey, greeter): a b x y lb rb up down left right
    guide start select. Press-down only, no repeats."""
    name: str
