"""faction_remote: remote/controller helpers for native F4CTi0N apps (Python).

Zero effort: every remote, controller and phone arrives as normal keys on the "F4CTi0N Remote"
device (arrows, Enter, Esc, media keys). Use your toolkit's key events and you're done.

Extras:
  KEY_TO_ACTION / QT_KEY_TO_ACTION   map key names to F4CTi0N actions
  set_profile("pointer")             ask the input daemon for pointer/d-pad/gamepad mode
  show_keyboard("Search")            open the on-screen keyboard (phones pop theirs too)
  subscribe(callback)                raw actions incl. touchpad swipes (needs dbus-fast)
Docs: docs/REMOTE-API.md
"""
from __future__ import annotations

import os
import shutil
import subprocess

ACTIONS = ("up", "down", "left", "right", "select", "back", "home", "menu", "play_pause",
           "next", "prev", "vol_up", "vol_down", "mute", "power", "search", "keyboard")

KEY_TO_ACTION = {  # evdev names
    "KEY_UP": "up", "KEY_DOWN": "down", "KEY_LEFT": "left", "KEY_RIGHT": "right",
    "KEY_ENTER": "select", "KEY_ESC": "back", "KEY_BACK": "back", "KEY_HOMEPAGE": "home",
    "KEY_COMPOSE": "menu", "KEY_PLAYPAUSE": "play_pause", "KEY_NEXTSONG": "next",
    "KEY_PREVIOUSSONG": "prev", "KEY_VOLUMEUP": "vol_up", "KEY_VOLUMEDOWN": "vol_down",
    "KEY_MUTE": "mute", "KEY_POWER": "power", "KEY_SEARCH": "search", "KEY_KEYBOARD": "keyboard",
}

QT_KEY_TO_ACTION = {  # Qt.Key names (PySide6: Qt.Key.Key_Up.name)
    "Key_Up": "up", "Key_Down": "down", "Key_Left": "left", "Key_Right": "right",
    "Key_Return": "select", "Key_Enter": "select", "Key_Escape": "back", "Key_Back": "back",
    "Key_HomePage": "home", "Key_Menu": "menu", "Key_MediaTogglePlayPause": "play_pause",
    "Key_MediaPlay": "play_pause", "Key_MediaNext": "next", "Key_MediaPrevious": "prev",
    "Key_VolumeUp": "vol_up", "Key_VolumeDown": "vol_down", "Key_VolumeMute": "mute",
    "Key_Search": "search",
}

REMOTE_API = os.environ.get("FACTION_REMOTE_API", "ws://127.0.0.1:7381/api")
APP_DATA = os.environ.get("FACTION_APP_DATA", os.path.expanduser("~/.local/share/faction/appdata/dev"))


def _gdbus(bus: str, dest: str, method: str, *args: str) -> bool:
    if not shutil.which("gdbus"):
        return False
    obj = "/" + dest.replace(".", "/")
    r = subprocess.run(["gdbus", "call", f"--{bus}", "--dest", dest, "--object-path", obj,
                        "--method", f"{dest}.{method}", *args], capture_output=True, timeout=3)
    return r.returncode == 0


def set_profile(profile: str) -> bool:
    """dpad | pointer | gamepad | keyboard | passthrough."""
    return _gdbus("system", "org.faction.Input", "SetProfile", profile)


def show_keyboard(hint: str = "") -> bool:
    return _gdbus("session", "org.faction.Shell", "ShowOSK", hint)


def hide_keyboard() -> bool:
    return _gdbus("session", "org.faction.Shell", "HideOSK")


async def subscribe(callback) -> None:
    """Call callback(action, device_id) for every action (needs python3-dbus-fast)."""
    from dbus_fast import BusType
    from dbus_fast.aio import MessageBus
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    intro = await bus.introspect("org.faction.Input", "/org/faction/Input")
    iface = bus.get_proxy_object("org.faction.Input", "/org/faction/Input", intro).get_interface("org.faction.Input")
    iface.on_action(callback)
    await bus.wait_for_disconnect()
