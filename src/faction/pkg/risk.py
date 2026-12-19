"""Risk assessment shown before install. Computed by F4CTi0N, never trusted from the manifest:
an add-on can ADD warnings ("warnings": [...]) but cannot lower its risk."""
from __future__ import annotations

from . import manifest as mf

LEVELS = ("low", "medium", "high")

CUSTOM_RISK = {
    "theme": ("low", "Changes how the system looks (colors, wallpaper, fonts)."),
    "provider": ("medium", "Adds content rows and search results from outside services."),
    "hook": ("medium", "Runs its own code when things happen (apps opening, media playing)."),
    "shell-plugin": ("high", "Adds code to the TV interface itself. A broken plugin can break Home "
                             "or menus until it is disabled (Safe Mode turns it off)."),
    "service": ("high", "Runs in the background all the time. It can slow the system down or "
                        "change how it behaves."),
}
APP_RISK = {
    "web": ("low", None),
    "flatpak": ("low", None),
    "android": ("low", None),
    "native": ("medium", "Runs its own program on this device, outside a sandbox."),
}


def _max(a: str, b: str) -> str:
    return a if LEVELS.index(a) >= LEVELS.index(b) else b


def assess(m: mf.Manifest, official: bool = False) -> dict:
    level, warnings = "low", []
    if m.has_app:
        lv, w = APP_RISK.get(m.type or "", ("medium", None))
        level = _max(level, lv)
        if w:
            warnings.append(w)
    seen = set()
    for c in m.customizations:
        lv, w = CUSTOM_RISK[c["type"]]
        level = _max(level, lv)
        if c["type"] not in seen:
            warnings.append(w)
            seen.add(c["type"])
    if m.customizations:
        warnings.append("This is a Customization: it changes how the system works from stock. "
                        "If something breaks, hold Back while starting up (or let Safe Mode "
                        "kick in) to turn customizations off.")
    if "network" in m.permissions and any(c["type"] in ("hook", "service", "provider") for c in m.customizations):
        warnings.append("Can send information about what you watch to outside services.")
    if not official:
        level = _max(level, "medium") if m.customizations or m.type == "native" else level
        warnings.append("Not from the official add-on list. Only install it if you trust where it came from.")
    warnings += [f"From the author: {w}" for w in m.warnings]
    return {"risk": level, "warnings": warnings, "official": official,
            "needs_confirmation": level != "low" or not official or bool(m.customizations)}
