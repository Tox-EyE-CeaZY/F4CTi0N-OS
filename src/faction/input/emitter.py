"""The "F4CTi0N Remote" virtual device: every action becomes a standard key on uinput,
so Chromium, mpv, Jellyfin Media Player, Kodi... work with any remote (REMOTE-API.md §1).
"""
from __future__ import annotations

import logging
import string

from faction.common.actions import ACTION_TO_KEY

log = logging.getLogger(__name__)

DEVICE_NAME = "F4CTi0N Remote"
VENDOR, PRODUCT = 0x1D6B, 0x4C4D        # Linux Foundation vendor id, "LM"

# US layout text injection: char -> (key, shift)
_SHIFTED = dict(zip('!@#$%^&*()_+{}|:"~<>?', "1234567890-=[]\\;'`,./"))
_PUNCT = {"-": "MINUS", "=": "EQUAL", "[": "LEFTBRACE", "]": "RIGHTBRACE", "\\": "BACKSLASH",
          ";": "SEMICOLON", "'": "APOSTROPHE", "`": "GRAVE", ",": "COMMA", ".": "DOT",
          "/": "SLASH", " ": "SPACE", "\n": "ENTER", "\r": "ENTER", "\t": "TAB",
          "\b": "BACKSPACE", "\x1b": "ESC", "\x7f": "DELETE"}

# names usable in WebSocket {"t":"key","k":...} (X keysym style) -> evdev key
NAMED_KEYS = {"BackSpace": "KEY_BACKSPACE", "Return": "KEY_ENTER", "Enter": "KEY_ENTER",
              "Escape": "KEY_ESC", "Tab": "KEY_TAB", "Delete": "KEY_DELETE", "Left": "KEY_LEFT",
              "Right": "KEY_RIGHT", "Up": "KEY_UP", "Down": "KEY_DOWN", "Home": "KEY_HOME",
              "End": "KEY_END", "Page_Up": "KEY_PAGEUP", "Page_Down": "KEY_PAGEDOWN",
              "PageUp": "KEY_PAGEUP", "PageDown": "KEY_PAGEDOWN",
              "space": "KEY_SPACE", "F11": "KEY_F11", "F5": "KEY_F5"}


def char_to_key(ch: str) -> tuple[str, bool] | None:
    if ch in string.ascii_lowercase or ch in string.digits:
        return f"KEY_{ch.upper()}", False
    if ch in string.ascii_uppercase:
        return f"KEY_{ch}", True
    if ch in _PUNCT:
        return f"KEY_{_PUNCT[ch]}", False
    if ch in _SHIFTED:
        return f"KEY_{_PUNCT[_SHIFTED[ch]]}" if _SHIFTED[ch] in _PUNCT else f"KEY_{_SHIFTED[ch]}", True
    return None


def all_keys() -> set[str]:
    keys = set(ACTION_TO_KEY.values()) | set(NAMED_KEYS.values())
    keys |= {f"KEY_{c}" for c in string.ascii_uppercase + string.digits}
    keys |= {f"KEY_{v}" for v in _PUNCT.values()}
    keys |= {"KEY_LEFTSHIFT", "KEY_LEFTCTRL", "BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "KEY_BACK"}
    return keys


class Emitter:
    """Interface; RecordingEmitter for tests, UInputEmitter for real."""
    def key(self, keyname: str, value: int) -> None: ...
    def rel(self, dx: int, dy: int, wheel: int = 0, hwheel: int = 0) -> None: ...
    def close(self) -> None: ...

    # helpers built on the two primitives
    def action(self, action: str, value: int) -> bool:
        k = ACTION_TO_KEY.get(action)
        if not k:
            return False
        self.key(k, value)
        return True

    def tap_key(self, keyname: str, shift: bool = False) -> None:
        if shift:
            self.key("KEY_LEFTSHIFT", 1)
        self.key(keyname, 1)
        self.key(keyname, 0)
        if shift:
            self.key("KEY_LEFTSHIFT", 0)

    def text(self, s: str) -> int:
        """Type ASCII text. Returns count of characters that could not be typed."""
        missed = 0
        for ch in s:
            k = char_to_key(ch)
            if k:
                self.tap_key(*k)
            else:
                missed += 1
        return missed


class RecordingEmitter(Emitter):
    def __init__(self):
        self.log: list[tuple] = []

    def key(self, keyname, value):
        self.log.append(("key", keyname, value))

    def rel(self, dx, dy, wheel=0, hwheel=0):
        self.log.append(("rel", dx, dy, wheel, hwheel))

    def keys_pressed(self) -> list[str]:
        return [e[1] for e in self.log if e[0] == "key" and e[2] == 1]


class UInputEmitter(Emitter):
    def __init__(self):
        from evdev import UInput, ecodes   # python3-evdev
        self.ec = ecodes
        keycodes = []
        for name in sorted(all_keys()):
            code = getattr(ecodes, name, None)
            if code is not None:
                keycodes.append(code)
        caps = {
            ecodes.EV_KEY: keycodes,
            ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y, ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
        }
        # EV_REP (no codes) makes the input core soft-repeat held keys, so a held d-pad scrolls
        try:
            self.ui = UInput({**caps, ecodes.EV_REP: []}, name=DEVICE_NAME,
                             vendor=VENDOR, product=PRODUCT, version=1)
        except (TypeError, ValueError, OSError):      # python-evdev without enable_type
            self.ui = UInput(caps, name=DEVICE_NAME, vendor=VENDOR, product=PRODUCT, version=1)
        log.info("uinput %r at %s", DEVICE_NAME, getattr(self.ui, "devnode", "?"))

    def key(self, keyname, value):
        code = getattr(self.ec, keyname, None)
        if code is None:
            return
        self.ui.write(self.ec.EV_KEY, code, value)
        self.ui.syn()

    def rel(self, dx, dy, wheel=0, hwheel=0):
        ec = self.ec
        for code, v in ((ec.REL_X, dx), (ec.REL_Y, dy), (ec.REL_WHEEL, wheel), (ec.REL_HWHEEL, hwheel)):
            if v:
                self.ui.write(ec.EV_REL, code, v)
        self.ui.syn()

    def close(self):
        self.ui.close()
