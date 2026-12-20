"""Games/apps library: merges all scanners, user-added entries, hidden list, play history.

State: ~/.local/share/faction/games.json
{"custom": [entry...], "hidden": [id...], "last_played": {id: unix_ts}}
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..common import paths
from . import art, desktop, heroic, local, lutris, steam

SCANNERS = {"steam": steam.scan, "heroic": heroic.scan, "lutris": lutris.scan, "local": local.scan,
            "desktop": lambda home=None: desktop.scan(**({"home": home} if home else {}), include_apps=False)}


def state_file() -> Path:
    return paths.DATA / "games.json"


def load_state() -> dict:
    try:
        s = json.loads(state_file().read_text())
    except (OSError, ValueError):
        s = {}
    s.setdefault("custom", [])
    s.setdefault("hidden", [])
    s.setdefault("last_played", {})
    return s


def save_state(s: dict) -> None:
    f = state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(f)


def _with_action(e: dict) -> dict:
    e.setdefault("subtitle", "")
    e.setdefault("image", None)
    e.setdefault("banner", None)
    e["action"] = {"type": "game", "id": e["id"]}
    return e


def detected(home: Path | None = None) -> list[dict]:
    out, seen = [], set()
    for name, fn in SCANNERS.items():
        try:
            items = fn(home) if home else fn()
        except Exception:  # one broken launcher must never hide the others
            continue
        for g in items:
            if g["id"] not in seen:
                seen.add(g["id"])
                out.append(g)
    return out


def scan(home: Path | None = None, include_hidden: bool = False) -> list[dict]:
    """Everything for the Games row: detected games + user-added entries, most recently played first."""
    s = load_state()
    items = detected(home)
    ids = {g["id"] for g in items}
    for c in s["custom"]:
        if c["id"] not in ids:
            items.append(dict(c, custom=True))
            ids.add(c["id"])
    hidden = set(s["hidden"])
    lp = s["last_played"]
    res = [_with_action(art.apply(dict(g))) for g in items if include_hidden or g["id"] not in hidden]
    for g in res:
        g["last_played"] = max(int(g.get("last_played") or 0), int(lp.get(g["id"], 0)))
        g["hidden"] = g["id"] in hidden
    res.sort(key=lambda g: (-g["last_played"], g["title"].lower()))
    return res


def candidates(home: Path | None = None) -> list[dict]:
    """Every launchable app on the system not already in the library (for 'Add to Games / Home')."""
    have = {g["id"] for g in scan(home, include_hidden=True)}
    apps = desktop.scan(home) if home else desktop.scan()
    return sorted((_with_action(art.apply(dict(a))) for a in apps if a["id"] not in have),
                  key=lambda a: a["title"].lower())


def refresh_art(entries: list[dict] | None = None, fetcher=None) -> int:
    """Download missing covers/heroes/logos/icons (Steam CDN, SteamGridDB). Blocking; run in a
    worker after scan(), then call scan() again. Returns number of images fetched."""
    n = 0
    for e in entries if entries is not None else scan(include_hidden=True):
        try:
            n += len(art.fetch(e, fetcher))
        except Exception:
            continue
    return n


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "entry"


def add_custom(title: str | None = None, exec: list[str] | str | None = None, *, entry: dict | None = None,
               image: str | None = None, banner: str | None = None, kind: str = "game") -> dict:
    """Pin anything: either an existing entry (e.g. from candidates()) or a raw command."""
    s = load_state()
    if entry:
        e = {k: v for k, v in entry.items()
             if k not in ("action", "hidden", "custom", "art_generated") and not str(v).endswith(".gen.svg")}
        e["kind"] = kind or e.get("kind", "app")
        if image:
            e["image"], e["custom_image"] = image, True
        if banner:
            e["banner"] = banner
    else:
        if not title or not exec:
            raise ValueError("title and exec are required")
        e = {"id": f"custom:{_slug(title)}", "title": title, "subtitle": "Added by you",
             "source": "custom", "kind": kind, "exec": exec, "image": image, "banner": banner,
             "custom_image": bool(image)}
        n, base = 2, e["id"]
        while any(c["id"] == e["id"] for c in s["custom"]):
            e["id"] = f"{base}-{n}"
            n += 1
    s["custom"] = [c for c in s["custom"] if c["id"] != e["id"]] + [e]
    if e["id"] in s["hidden"]:
        s["hidden"].remove(e["id"])
    save_state(s)
    return _with_action(dict(e, custom=True))


def remove_custom(entry_id: str) -> None:
    s = load_state()
    s["custom"] = [c for c in s["custom"] if c["id"] != entry_id]
    save_state(s)


def hide(entry_id: str, hidden: bool = True) -> None:
    s = load_state()
    h = set(s["hidden"])
    (h.add if hidden else h.discard)(entry_id)
    s["hidden"] = sorted(h)
    save_state(s)


def mark_played(entry_id: str, when: float | None = None) -> None:
    s = load_state()
    s["last_played"][entry_id] = int(when or time.time())
    save_state(s)


def find(entry_id: str, home: Path | None = None) -> dict | None:
    for g in scan(home, include_hidden=True):
        if g["id"] == entry_id:
            return g
    for a in candidates(home):
        if a["id"] == entry_id:
            return a
    return None
