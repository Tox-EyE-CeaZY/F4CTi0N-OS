"""Pure logic for faction-tvird (no D-Bus): IR code encoding and what each remote holds.

Google reference remotes (the onn remote included) have an IR table programmed over GATT
(service d343bfc0-..., docs/TV-POWER.md). Their Power key fires the stored IR code the instant it
is pressed, before the laptop hears about it, and there is no "send IR now" command. So:

- Power always holds a *discrete* code (LG NEC 04:C4 On / 04:C5 Off), never a toggle.
- Each press is reported with what it actually sent (tv_on / tv_off), and the shell reconciles.
- What Power should hold next comes from the shell (tv-power --next) and is written while the remote
  is awake, i.e. right after one of its presses. A rewrite that can't happen now waits for the next.
- If we don't know what the remote holds (never written by us, re-paired, table lost), a press is
  reported as a plain "power" and the table is rewritten at once.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("faction.tvird")

U = lambda b: f"d343bf{b}-5a21-4f05-bc7d-af01f617b664"  # noqa: E731
SERVICE, CONTROL, KEY_ID, CODE, SUPPRESS, EVENT = (U(x) for x in ("c0", "c1", "c2", "c3", "c4", "c5"))
POWER_KEY = 0x001A
# NEC address:command per TV brand. Only LG is verified (Maven's plasma, 2026-12-23).
CODES = {"lg": {"on": (0x04, 0xC4), "off": (0x04, 0xC5)}}
STATES = ("on", "off")


def nec(addr: int, cmd: int, ptype: int = 3) -> bytes:
    """NEC frame in the layout Google's own LG setup writes (38 kHz, 33 % duty). Type 3 = frame + repeat."""
    bits = addr | ((addr ^ 0xFF) << 8) | (cmd << 16) | ((cmd ^ 0xFF) << 24)
    frame = [343, 171] + [x for i in range(32) for x in (22, 65 if bits >> i & 1 else 22)] + [22, 1525]
    repeat = [343, 86, 22, 3680]
    if ptype == 3:
        hdr, data = [0x0321, 380, len(frame) // 2, len(repeat) // 2], frame + repeat
    else:
        hdr, data = [0x0221, 380, len(frame) // 2, min(sum(frame), 0xFFFF)], frame
    return b"".join(w.to_bytes(2, "big") for w in hdr + data)


def table_writes(power: str, brand: str = "lg") -> list[tuple[str, bytes, float]]:
    """The whole IR table, Power only (start clears it, so everything is written every time; the other
    keys stay Bluetooth). -> [(characteristic uuid, value, pause after)]."""
    code = nec(*CODES[brand][power])
    return [(CONTROL, b"\x01", 0.15),
            (KEY_ID, POWER_KEY.to_bytes(2, "big"), 0.0),
            (CODE, code, 0.06),
            (CONTROL, b"\x00", 0.0)]


def parse_event(value: bytes) -> tuple[bool, int] | None:
    """c5 notify [0 down | 1 up, idHi, idLo] -> (down?, key id)."""
    if len(value) < 3:
        return None
    return value[0] == 0, value[1] << 8 | value[2]


def input_slug(addr: str) -> str:
    """How faction-inputd's device ids end for a Bluetooth device (events.InputDeviceInfo.id)."""
    return addr.lower().replace(":", "-")


class Remote:
    """One remote. stored = what its Power key holds now (None = unknown); desired = what it should hold."""

    def __init__(self, addr: str, stored: str | None = None, desired: str | None = None):
        self.addr = addr
        self.stored = stored if stored in STATES else None
        self.desired = desired if desired in STATES else None

    def press(self) -> str:
        """Power went down: what the remote just sent, as an Input action."""
        return {"on": "tv_on", "off": "tv_off"}.get(self.stored or "", "power")

    def needs_write(self) -> str | None:
        """The code to write now, if any. Unknown + nothing asked yet: assume awake (Off next)."""
        want = self.desired or "off"
        return want if want != self.stored else None

    def written(self, value: str) -> None:
        self.stored = value

    def lost(self) -> None:
        """The table is gone or unknown (re-paired, Power arrived as a Bluetooth key)."""
        self.stored = None


class Store:
    """{addr: {"stored": .., "desired": ..}} in StateDirectory, so a restart of the daemon or the laptop
    still knows what each remote's Power holds."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Remote]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        out = {}
        for addr, d in (data.get("remotes") or {}).items() if isinstance(data, dict) else ():
            if isinstance(d, dict):
                out[addr] = Remote(addr, d.get("stored"), d.get("desired"))
        return out

    def save(self, remotes: dict[str, Remote], desired: str | None) -> None:
        data = {"desired": desired,
                "remotes": {a: {"stored": r.stored, "desired": r.desired} for a, r in remotes.items()}}
        tmp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data))
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("can't save %s: %s", self.path, e)

    def desired(self) -> str | None:
        try:
            v = json.loads(self.path.read_text()).get("desired")
        except (OSError, ValueError, AttributeError):
            return None
        return v if v in STATES else None
