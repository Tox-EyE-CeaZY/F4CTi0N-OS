"""Tiny JSON settings store shared by all components."""
import json
from typing import Any
from . import paths

DEFAULTS: dict[str, Any] = {
    "device_name": "F4CTi0N OS",
    "ui.sounds": True,
    "ui.reduce_motion": False,
    "ui.wallpaper": "",                 # file:// URL of a picture behind the UI; "" = animated default
    "apps.freeze_on_home": True,        # freeze apps/games behind Faction (games/freeze.py)
    "steam.preload": True,              # start Steam hidden after Home is up (preload.py)
    "android.preload": False,           # boot Android hidden and freeze it (preload.py); on once stable
    "sound.leveling": "normal",         # system-wide volume leveling: normal | night | off
    "pairing.rssi_threshold": -60,
    "pairing.auto": True,
    "updates.auto": True,
    "updates.interval_hours": 6,
    "updates.show_changelog": True,
    "downloads.auto_sort": True,
    "media.automount": True,
    "profiles.auto_signin": True,
    "remote.phone_enabled": True,
    "remote.port": 7380,
}


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    for f in (paths.SYSTEM_CONFIG / "settings.json", paths.SETTINGS):
        try:
            data.update(json.loads(f.read_text()))
        except (OSError, ValueError):
            pass
    return data


def save(changes: dict[str, Any]) -> None:
    paths.ensure()
    try:
        cur = json.loads(paths.SETTINGS.read_text())
    except (OSError, ValueError):
        cur = {}
    cur.update(changes)
    tmp = paths.SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=2))
    tmp.replace(paths.SETTINGS)
