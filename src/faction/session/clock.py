"""org.faction.Clock (system bus, faction-system, root): time zone and automatic time (NTP).

A fresh install runs on UTC, so the TV clock is hours off until a zone is chosen. Settings > System
> Time zone calls SetTimezone; network time is kept on (SetNtp) so the clock itself stays right.
Both go through timedatectl, which validates the zone name.
"""
from __future__ import annotations

import json
import subprocess

from dbus_fast.service import ServiceInterface, method

# What the Settings row cycles through: the zones people actually live in, west to east.
ZONES = [
    "Pacific/Honolulu", "America/Anchorage", "America/Los_Angeles", "America/Phoenix", "America/Denver",
    "America/Chicago", "America/New_York", "America/Halifax", "America/Sao_Paulo", "UTC",
    "Europe/London", "Europe/Paris", "Europe/Athens", "Europe/Moscow", "Asia/Dubai", "Asia/Kolkata",
    "Asia/Bangkok", "Asia/Shanghai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland",
]


def _timedatectl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["timedatectl", *args], capture_output=True, text=True, check=False)


def info() -> dict:
    """{"timezone": "America/Chicago", "ntp": true, "synced": true, "zones": [...]}"""
    r = _timedatectl("show", "-p", "Timezone", "-p", "NTP", "-p", "NTPSynchronized")
    props = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
    return {"timezone": props.get("Timezone", "UTC"), "ntp": props.get("NTP") == "yes",
            "synced": props.get("NTPSynchronized") == "yes", "zones": ZONES}


def set_timezone(zone: str) -> bool:
    return _timedatectl("set-timezone", zone).returncode == 0


def set_ntp(on: bool) -> bool:
    return _timedatectl("set-ntp", "true" if on else "false").returncode == 0


class ClockInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Clock")

    @method()
    def Info(self) -> "s":
        return json.dumps(info())

    @method()
    def SetTimezone(self, zone: "s") -> "b":
        return set_timezone(zone)

    @method()
    def SetNtp(self, on: "b") -> "b":
        return set_ntp(on)
