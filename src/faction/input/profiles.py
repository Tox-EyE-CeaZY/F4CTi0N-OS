"""Remote profiles. Remotes are device-wide (docs/USERS.md §2), so nothing lives in $HOME:
  /usr/share/faction/remotes/*.json          built-in profiles (image)
  /etc/faction/remotes/*.json                admin/community profiles
  /var/lib/faction/remotes/profiles/*.json   profiles added from the UI / packages
  /var/lib/faction/remotes/<device id>.json  learned buttons for one physical remote

Profile schema (all sections optional):
{
  "id": "xbox", "name": "Xbox Wireless Controller", "extends": "generic-gamepad",
  "match": {"usb_ids": ["045e:0b13"], "name": "regex", "kinds": ["gamepad"]},
  "keys":      {"BTN_SOUTH": "select"},            # evdev key name -> action (null = unbind)
  "scancodes": {"0x87ee0102": "up"},               # rc-core MSC_SCAN value -> action
  "axes":      {"ABS_HAT0X": {"type": "hat", "neg": "left", "pos": "right"},
                "ABS_X": {"type": "stick", "stick": "left", "neg": "left", "pos": "right"},
                "ABS_Z": {"type": "trigger", "action": "prev"}},
  "hold":      {"back": {"ms": 700, "action": "home"}},   # long-press turns one action into another
  "pointer":   {"move": "left", "scroll": "right"},        # sticks (or "touch") used in pointer mode
  "grab": true
}
Actions: docs/REMOTE-API.md list, plus signal-only system actions (core.SYSTEM_ACTIONS):
"mode_switch", "switch:tv|steam|desktop", "quick_menu", "launch:<app id>"; null/"none" unbinds.
The learned bindings file has the same keys/scancodes/hold
sections and is layered on top of the matched profile.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from faction.common import paths
from .events import DeviceInfo

log = logging.getLogger(__name__)

MERGED_SECTIONS = ("keys", "scancodes", "axes", "hold", "pointer")
FALLBACK = {"gamepad": "generic-gamepad", "keyboard": "generic-keyboard"}
DEFAULT_FALLBACK = "generic-remote"


def default_learned_dir() -> Path:
    return Path(os.environ.get("FACTION_REMOTES_DIR", paths.STATE / "remotes"))


def profile_dirs() -> list[Path]:
    return [paths.SYSTEM_SHARE / "remotes", paths.SYSTEM_CONFIG / "remotes", default_learned_dir() / "profiles"]


def _merge(base: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in top.items():
        if k in MERGED_SECTIONS and isinstance(v, dict):
            sec = dict(out.get(k) or {})
            for sk, sv in v.items():
                if sv is None:
                    sec.pop(sk, None)
                else:
                    sec[sk] = sv
            out[k] = sec
        elif k not in ("extends",):
            out[k] = v
    return out


def normalize_scan(code: str | int) -> str:
    if isinstance(code, int):
        return hex(code)
    s = str(code).lower()
    return hex(int(s, 16)) if s.startswith("0x") else hex(int(s))


class ProfileStore:
    def __init__(self, dirs: list[Path] | None = None, learned_dir: Path | None = None):
        self.dirs = dirs if dirs is not None else profile_dirs()
        self.learned_dir = learned_dir if learned_dir is not None else default_learned_dir()
        self.raw: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        self.raw = {}
        for d in self.dirs:
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.json")):
                try:
                    p = json.loads(f.read_text())
                    self.raw[p.get("id") or f.stem] = p
                except (OSError, ValueError) as e:
                    log.warning("bad remote profile %s: %s", f, e)

    # --- resolution ---------------------------------------------------------
    def flatten(self, pid: str, _seen: tuple[str, ...] = ()) -> dict[str, Any]:
        p = self.raw.get(pid)
        if p is None or pid in _seen:
            return {"id": pid}
        parent = p.get("extends")
        base = self.flatten(parent, _seen + (pid,)) if parent else {}
        out = _merge(base, p)
        out["id"] = pid
        return out

    def match(self, info: DeviceInfo, kind: str) -> str:
        best, best_score = None, 0
        for pid, p in self.raw.items():
            m = p.get("match") or {}
            if not m:
                continue
            score = 0
            if info.usb_id in [u.lower() for u in m.get("usb_ids", [])]:
                score += 4
            if m.get("name") and re.search(m["name"], info.name, re.I):
                score += 2
            if score and m.get("kinds") and kind not in m["kinds"]:
                score = 0
            score += p.get("priority", 0) if score else 0
            if score > best_score:
                best, best_score = pid, score
        if best:
            return best
        fb = FALLBACK.get(kind, DEFAULT_FALLBACK)
        return fb if fb in self.raw else next(iter(self.raw), fb)

    def resolve(self, info: DeviceInfo, kind: str) -> dict[str, Any]:
        prof = self.flatten(self.match(info, kind))
        learned = self.load_learned(info.id)
        if learned:
            prof = _merge(prof, learned)
        prof.setdefault("keys", {})
        prof["scancodes"] = {normalize_scan(k): v for k, v in (prof.get("scancodes") or {}).items()}
        return prof

    # --- learned bindings ---------------------------------------------------
    def learned_path(self, device_id: str) -> Path:
        return self.learned_dir / f"{device_id}.json"

    def load_learned(self, device_id: str) -> dict[str, Any]:
        try:
            return json.loads(self.learned_path(device_id).read_text())
        except (OSError, ValueError):
            return {}

    def bind(self, device_id: str, code: str, action: str, hold_ms: int = 0) -> None:
        """Bind a button (evdev key name or "scan:<hex>") to action. hold_ms > 0 binds the
        button's long press instead ("hold": {code: {"ms", "action"}}); its tap is unchanged."""
        data = self.load_learned(device_id)
        if hold_ms:
            key = "scan:" + normalize_scan(code[5:]) if code.startswith("scan:") else code
            data.setdefault("hold", {})[key] = None if action == "none" else {"ms": hold_ms, "action": action}
        else:
            if code.startswith("scan:"):
                sec, key = "scancodes", normalize_scan(code[5:])
            else:
                sec, key = "keys", code
            data.setdefault(sec, {})[key] = None if action == "none" else action
        self._write(device_id, data)

    def reset(self, device_id: str) -> None:
        try:
            self.learned_path(device_id).unlink()
        except FileNotFoundError:
            pass

    def _write(self, device_id: str, data: dict[str, Any]) -> None:
        self.learned_dir.mkdir(parents=True, exist_ok=True)
        p = self.learned_path(device_id)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
        tmp.replace(p)
