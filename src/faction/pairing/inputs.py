"""Detect whether the TV has a usable input device, without evdev.

Parses /proc/bus/input/devices. Excludes things that are not something a person holds:
power/lid buttons, video bus, speakers, webcams, our own virtual "F4CTi0N Remote", and IR
receivers (an IR receiver exists even with no remote; IR counts once a key is seen).
Internal laptop keyboards/trackpads are ignored by default (the target MacBook's are broken);
setting ``pairing.count_internal`` = true changes that.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

PROC_DEVICES = Path("/proc/bus/input/devices")
RC_CLASS = Path("/sys/class/rc")

BUS_USB, BUS_I8042, BUS_BT, BUS_VIRTUAL, BUS_HOST = 0x03, 0x11, 0x05, 0x06, 0x19

_JUNK = re.compile(
    r"power button|sleep button|lid switch|video bus|pc speaker|\bhda\b|hdmi|headphone|"
    r"webcam|camera|facetime|accelerometer|applesmc|\bwmi\b|intel hid|\bacpi\b|gpio|"
    r"faction remote|ydotool|uinput", re.I)
_INTERNAL = re.compile(r"internal keyboard|at translated set|bcm5974|apple internal|"
                       r"touchpad|synaptics|\belan\b|\balps\b|(?<!magic )trackpad", re.I)


@dataclass
class InputDevice:
    name: str
    bus: int
    handlers: list[str]
    sysfs: str

    @property
    def is_ir(self) -> bool:
        return "/rc/rc" in self.sysfs or self.name.lower().endswith(("ir receiver", "ir remote")) \
            or "appleir" in self.name.lower() or "apple ir" in self.name.lower()

    @property
    def is_internal(self) -> bool:
        if self.bus == BUS_BT:
            return False
        return self.bus in (BUS_I8042, BUS_HOST) or bool(_INTERNAL.search(self.name))


def parse(text: str) -> list[InputDevice]:
    devs = []
    for block in text.strip().split("\n\n"):
        name, bus, handlers, sysfs = "", 0, [], ""
        for line in block.splitlines():
            if line.startswith("I:"):
                m = re.search(r"Bus=([0-9a-fA-F]+)", line)
                bus = int(m.group(1), 16) if m else 0
            elif line.startswith("N:"):
                m = re.search(r'Name="(.*)"', line)
                name = m.group(1) if m else ""
            elif line.startswith("H:"):
                handlers = line.split("=", 1)[1].split()
            elif line.startswith("S:"):
                sysfs = line.split("=", 1)[1].strip()
        if name or handlers:
            devs.append(InputDevice(name, bus, handlers, sysfs))
    return devs


def usable(devs: list[InputDevice], count_internal: bool = False) -> list[InputDevice]:
    out = []
    for d in devs:
        if d.bus == BUS_VIRTUAL or _JUNK.search(d.name) or d.is_ir:
            continue
        if not count_internal and d.is_internal:
            continue
        if not any(h == "kbd" or h.startswith("js") or h.startswith("mouse") for h in d.handlers):
            continue
        out.append(d)
    return out


def has_ir_receiver(rc_class: Path = RC_CLASS) -> bool:
    try:
        return any(rc_class.iterdir())
    except OSError:
        return False


def scan(count_internal: bool = False, proc: Path = PROC_DEVICES) -> list[InputDevice]:
    try:
        return usable(parse(proc.read_text()), count_internal)
    except OSError:
        return []
