"""Who gets the gamepads: the TV UI or the app/game on screen.

faction-inputd grabs every gamepad (EVIOCGRAB) in its default "dpad" mode so the controller
can drive the TV UI. A grabbed pad is invisible to everything else, so Steam and games never saw
the Xbox controller. While an app or game is showing, inputd must run in "gamepad" mode: the pad
is ungrabbed and passed straight through, and only its Guide button still reaches F4CTi0N.
The TV browser uses the same d-pad events as the shell. A menu drawn over an app
(Guide sidebar, Input switcher) also takes the pad back while it is open.
"""
from __future__ import annotations

from typing import Callable

UI = "dpad"
APP = "gamepad"
# Apps that are navigated with a mouse: the Siri Remote's touch surface becomes a trackpad in them.
POINTER_APPS = frozenset({"builtin:pluto-web", "builtin:paramount"})
# Websites in their own Chrome/Chromium window, driven like the TV browser: arrows/OK as keys,
# Menu toggles the pointer, Back = browser Back. Chrome may run without the TV overlay
# (its policy install is unverified), so the pointer is how the remote clicks there.
BROWSER_APPS = frozenset({"builtin:browser", "builtin:paramount"})
ANDROID = "builtin:waydroid"      # inputd's "android" mode: pads pass through, Back is Android's Back


def wanted(front_id: str | None, overlay_shown: bool, android_app: bool = False) -> str:
    """android_app: Android shows an app opened from its own Faction tile (not Android's home
    screen), so Home stays Faction's ("android_app" mode) instead of also reaching Android."""
    if front_id is None or overlay_shown:
        return UI
    if front_id in BROWSER_APPS:
        return "browser"
    if front_id == ANDROID:
        return "android_app" if android_app else "android"
    return APP


def wants_touch_pointer(front_id: str | None, overlay_shown: bool) -> bool:
    return front_id in POINTER_APPS and not overlay_shown


class PadRouter:
    """Call update() whenever either input may have changed (cheap, deduplicated)."""

    def __init__(self, set_profile: Callable[[str], None],
                 set_touch_pointer: Callable[[bool], None] | None = None):
        self._set = set_profile
        self._set_touch = set_touch_pointer
        self.mode: str | None = None     # unknown at start: the first update always sends
        self.touch: bool | None = None

    def resync(self) -> None:
        """inputd may have restarted and forgotten both: send the next update again."""
        self.mode = self.touch = None

    def update_touch(self, front_id: str | None, overlay_shown: bool) -> bool:
        t = wants_touch_pointer(front_id, overlay_shown)
        if t != self.touch:
            self.touch = t
            if self._set_touch:
                self._set_touch(t)
        return t

    def update(self, front_id: str | None, overlay_shown: bool, android_app: bool = False) -> str:
        m = wanted(front_id, overlay_shown, android_app)
        if m != self.mode:
            self.mode = m
            self._set(m)
        return m
