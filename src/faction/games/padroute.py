"""Who gets the gamepads: the TV UI or the app/game on screen.

faction-inputd grabs every gamepad (EVIOCGRAB) in its default "dpad" mode so the controller
can drive the TV UI. A grabbed pad is invisible to everything else, so Steam and games never saw
the Xbox controller. While an app or game is showing, inputd must run in "gamepad" mode: the pad
is ungrabbed and passed straight through, and only its Guide button still reaches F4CTi0N.
A menu drawn over the app (Guide sidebar, Input switcher) takes the pad back while it is open.
"""
from __future__ import annotations

from typing import Callable

UI = "dpad"
APP = "gamepad"


def wanted(app_in_front: bool, overlay_shown: bool) -> str:
    return APP if app_in_front and not overlay_shown else UI


class PadRouter:
    """Call update() whenever either input may have changed (cheap, deduplicated)."""

    def __init__(self, set_profile: Callable[[str], None]):
        self._set = set_profile
        self.mode: str | None = None     # unknown at start: the first update always sends

    def update(self, app_in_front: bool, overlay_shown: bool) -> str:
        m = wanted(app_in_front, overlay_shown)
        if m != self.mode:
            self.mode = m
            self._set(m)
        return m
