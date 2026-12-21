"""Classify Bluetooth devices from BlueZ Device1 properties.

Pure functions, no D-Bus. Signals used, strongest first:
BlueZ ``Icon`` -> BR/EDR Class of Device -> BLE ``Appearance`` -> service UUIDs -> name patterns.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

GAMEPAD = "gamepad"
REMOTE = "remote"
KEYBOARD = "keyboard"
MOUSE = "mouse"
AUDIO = "audio"
PHONE = "phone"
COMPUTER = "computer"
OTHER = "other"

# Kinds paird may pair without the user choosing the device.
AUTO_KINDS = frozenset({GAMEPAD, REMOTE, KEYBOARD, MOUSE})
# Kinds paird must never auto-pair (ARCHITECTURE.md §8).
NEVER_AUTO = frozenset({AUDIO, PHONE, COMPUTER})

_HID_UUIDS = {"00001124", "00001812"}          # HID (classic), HID over GATT
_AUDIO_UUIDS = {"0000110a", "0000110b", "0000110d", "0000111e", "0000111f",
                "00001108", "00001112", "0000184e", "0000184f"}  # A2DP/HFP/HSP/LE audio
_PHONE_UUIDS = {"0000112f", "00001132", "0000112d"}             # PBAP, MAP, SIM access

_ICONS = {
    "input-gaming": GAMEPAD, "input-keyboard": KEYBOARD, "input-mouse": MOUSE,
    "input-tablet": MOUSE, "phone": PHONE, "computer": COMPUTER,
    "audio-card": AUDIO, "audio-headset": AUDIO, "audio-headphones": AUDIO,
    "audio-speakers": AUDIO, "multimedia-player": AUDIO,
}

# Name patterns for devices whose class/appearance is missing or generic.
_NAME_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), k) for p, k in [
        (r"xbox (wireless )?controller|xbox elite|wireless controller|dualsense|dualshock"
         r"|pro controller|joy-?con|8bitdo|gamepad|stadia|steam controller|shield controller"
         r"|backbone|gamesir|nimbus|razer (kishi|wolverine|raiju)", GAMEPAD),
        (r"siri remote|apple tv remote|\bonn\b.*remote|google tv remote|chromecast remote"
         r"|fire ?tv remote|\bremote\b|\brcu\b|\bG20S?\b|voice remote|smart remote", REMOTE),
        (r"keyboard|k380|k400|keys-to-go", KEYBOARD),
        (r"mouse|trackpad|magic trackpad|mx (master|anywhere)", MOUSE),
        (r"airpods|buds|headphone|headset|speaker|soundbar|\bwh-|\bwf-|beats|jbl|bose", AUDIO),
        (r"iphone|ipad|galaxy|pixel|phone", PHONE),
    ]
]


def _short_uuid(u: str) -> str:
    return u.lower()[:8]


def from_class(cod: int) -> str | None:
    """Classic Bluetooth Class of Device -> kind."""
    major = (cod >> 8) & 0x1F
    minor = (cod >> 2) & 0x3F
    if major == 0x05:  # Peripheral
        low = minor & 0x0F
        if low in (0x01, 0x02):
            return GAMEPAD
        if low == 0x03:
            return REMOTE
        if minor & 0x10:   # keyboard bit (combo keyboard/pointing counts as keyboard)
            return KEYBOARD
        if minor & 0x20:
            return MOUSE
        return None
    if major == 0x04:
        return AUDIO
    if major == 0x02:
        return PHONE
    if major == 0x01:
        return COMPUTER
    return None


def from_appearance(app: int) -> str | None:
    """BLE GAP Appearance -> kind (Bluetooth Assigned Numbers §2.6)."""
    category = app >> 6
    if category == 0x0F:  # Human Interface Device
        sub = app & 0x3F
        return {1: KEYBOARD, 2: MOUSE, 3: GAMEPAD, 4: GAMEPAD, 5: MOUSE}.get(sub)
    if category == 0x06:          # Remote Control
        return REMOTE
    if category == 0x01:
        return PHONE
    if category == 0x02:          # Computer
        return COMPUTER
    if 0x21 <= category <= 0x25 or category == 0x29:  # audio sink/source, hearing aid
        return AUDIO
    return None


def classify(props: Mapping[str, Any]) -> str:
    """Return one of the kind constants for a Device1 property dict."""
    if is_siri_remote(props):
        return REMOTE
    icon = props.get("Icon")
    if icon in _ICONS:
        return _ICONS[icon]
    cod = props.get("Class")
    if isinstance(cod, int) and cod:
        k = from_class(cod)
        if k:
            return k
    app = props.get("Appearance")
    if isinstance(app, int) and app:
        k = from_appearance(app)
        if k:
            return k
    name = props.get("Name") or props.get("Alias") or ""
    for pat, kind in _NAME_PATTERNS:
        if pat.search(name):
            return kind
    uuids = {_short_uuid(u) for u in props.get("UUIDs") or ()}
    if uuids & _AUDIO_UUIDS:
        return AUDIO
    if uuids & _PHONE_UUIDS:
        return PHONE
    if uuids & _HID_UUIDS:
        return REMOTE  # unknown HID: treat as a remote (d-pad style); inputd maps it
    return OTHER


APPLE_COMPANY_ID = 0x004C


def is_siri_remote(props: Mapping[str, Any]) -> bool:
    """Apple manufacturer data plus the HID service: an Apple TV remote. It advertises its serial
    number as its name, so the name alone doesn't say what it is (iPhones carry Apple data too,
    but never the HID service)."""
    mfr = props.get("ManufacturerData") or {}
    uuids = {_short_uuid(u) for u in props.get("UUIDs") or ()}
    return APPLE_COMPANY_ID in mfr and bool(uuids & _HID_UUIDS)


def display_name(props: Mapping[str, Any]) -> str:
    name = props.get("Name") or props.get("Alias") or ""
    if is_siri_remote(props) and not re.search(r"remote", name, re.I):
        return "Apple TV Remote"
    return name


def in_pairing_mode(props: Mapping[str, Any]) -> bool:
    """Best effort: is the device advertising as discoverable?

    BR/EDR devices only appear in inquiry when discoverable, so they count as yes.
    BLE devices expose ``AdvertisingFlags`` (BlueZ >= 5.49); if present, require the
    LE Limited (0x01) or General (0x02) Discoverable bit. Absent flags -> assume yes.
    """
    flags = props.get("AdvertisingFlags")
    if not flags:
        return True
    b = flags[0] if isinstance(flags, (bytes, bytearray, list, tuple)) else int(flags)
    return bool(b & 0x03)
