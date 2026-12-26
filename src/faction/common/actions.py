"""Normalized F4CTi0N actions and their standard Linux key mapping (docs/REMOTE-API.md)."""
ACTIONS = (
    "up", "down", "left", "right", "select", "back", "home", "menu",
    "play_pause", "next", "prev", "vol_up", "vol_down", "mute", "power",
    "search", "keyboard",
)

# action -> evdev key name emitted on the "F4CTi0N Remote" uinput device
ACTION_TO_KEY = {
    "up": "KEY_UP", "down": "KEY_DOWN", "left": "KEY_LEFT", "right": "KEY_RIGHT",
    "select": "KEY_ENTER", "back": "KEY_ESC", "home": "KEY_HOMEPAGE",
    "menu": "KEY_COMPOSE", "play_pause": "KEY_PLAYPAUSE", "next": "KEY_NEXTSONG",
    "prev": "KEY_PREVIOUSSONG", "vol_up": "KEY_VOLUMEUP", "vol_down": "KEY_VOLUMEDOWN",
    "mute": "KEY_MUTE", "power": "KEY_POWER", "search": "KEY_SEARCH",
    "keyboard": "KEY_KEYBOARD",
}

PROFILES = ("dpad", "browser", "pointer", "gamepad", "android", "android_app", "keyboard", "passthrough")
