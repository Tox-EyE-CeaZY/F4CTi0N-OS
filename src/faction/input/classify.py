"""Decide what an input device is, and whether it counts as a usable TV input.

"Usable" drives auto-pairing (NoInputDevices): a remote with navigation keys, a gamepad, an IR
receiver or an external keyboard. Built-in laptop keyboards/trackpads, power buttons, lid
switches and media-key-only nodes do not count (the target MacBook has a broken keyboard).
"""
from __future__ import annotations

import re

from .events import DeviceInfo

VIRTUAL_NAMES = {"F4CTi0N Remote"}

_IGNORE = re.compile(
    r"(Power Button|Sleep Button|Lid Switch|Video Bus|PC Speaker|HDA |HDMI|Headphone|"
    r"Motion Sensors|Accelerometer|ACPI|Intel HID|WMI|FaceTime|Camera|ydotool)",
    re.I,
)
_INTERNAL = re.compile(
    r"(Internal Keyboard|Apple Internal|AT Translated Set 2|bcm5974|Synaptics|"
    r"ELAN|TouchPad|Trackpad|applespi)",
    re.I,
)
_IR = re.compile(r"(Infrared|IR Receiver|\bIR\b|ir-keytable|rc-core|MCE IR|cec)", re.I)

GAMEPAD_KEYS = {"BTN_SOUTH", "BTN_A", "BTN_GAMEPAD", "BTN_EAST", "BTN_START"}
NAV_KEYS = {"KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_SELECT", "KEY_OK", "KEY_ENTER"}
LETTERS = {f"KEY_{c}" for c in "QWERTYUIOPASDFGHJKLZXCVBNM"}


def classify(info: DeviceInfo) -> str:
    """remote | ir | gamepad | keyboard | mouse | media | touch | other | self"""
    if info.name in VIRTUAL_NAMES:
        return "self"
    if _IGNORE.search(info.name):
        return "other"
    keys = info.keys
    if keys & GAMEPAD_KEYS and ({"ABS_X", "ABS_Y"} <= info.abs.keys() or "ABS_HAT0X" in info.abs):
        return "gamepad"
    if info.bus == "ir" or _IR.search(info.name):
        return "ir"
    if len(keys & LETTERS) >= 20:
        return "keyboard"
    if "REL_X" in info.rels or "ABS_MT_POSITION_X" in info.abs:
        return "mouse"
    if keys & NAV_KEYS or (keys & {"KEY_MENU", "KEY_HOMEPAGE"} and "BTN_TOUCH" in keys):
        return "remote"                      # includes remotes with a touch surface
    if "BTN_TOUCH" in keys and {"ABS_X", "ABS_Y"} <= info.abs.keys():
        return "touch"
    if keys & {"KEY_VOLUMEUP", "KEY_PLAYPAUSE", "KEY_MUTE", "KEY_HOMEPAGE", "KEY_BACK"}:
        return "media"
    if "MSC_SCAN" in info.msc and keys:
        return "remote"
    return "other"


def is_internal(info: DeviceInfo) -> bool:
    return info.bus == "internal" or bool(_INTERNAL.search(info.name))


def is_usable(info: DeviceInfo, kind: str) -> bool:
    if kind == "ir":
        return True
    if is_internal(info):
        return False      # the laptop's own keyboard/trackpad (any node of it) is not a TV input
    return kind in ("gamepad", "remote", "keyboard")


def kind_for_api(kind: str) -> str:
    """Map internal kinds onto the IPC.md vocabulary remote|gamepad|keyboard|mouse|ir|phone."""
    return {"media": "remote", "touch": "remote", "other": "remote"}.get(kind, kind)
