"""Lutris installed games (pga.db)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

HOME = Path.home()
FLATPAK_ID = "net.lutris.Lutris"


def data_dirs(home: Path = HOME) -> list[tuple[Path, bool]]:
    return [(p, flat) for p, flat in (
        (home / ".local/share/lutris", False),
        (home / f".var/app/{FLATPAK_ID}/data/lutris", True)) if (p / "pga.db").is_file()]


def scan(home: Path = HOME) -> list[dict]:
    out = []
    for d, flat in data_dirs(home):
        try:
            con = sqlite3.connect(f"file:{d / 'pga.db'}?mode=ro", uri=True)
            rows = con.execute("SELECT id, slug, name, runner FROM games WHERE installed = 1").fetchall()
            con.close()
        except sqlite3.Error:
            continue
        for gid, slug, name, runner in rows:
            if runner == "steam":  # covered by the Steam scanner
                continue
            g = {"id": f"lutris:{gid}", "title": name or slug, "subtitle": f"Lutris · {runner or ''}".rstrip(" ·"),
                 "source": "lutris", "kind": "game", "lutris_id": gid, "lutris_flatpak": flat}
            for key, sub in (("image", "coverart"), ("banner", "banners")):
                for ext in (".jpg", ".png"):
                    p = d / sub / f"{slug}{ext}"
                    if p.is_file():
                        g[key] = str(p)
                        break
            out.append(g)
    return out


def launch_argv(g: dict) -> list[str]:
    url = f"lutris:rungameid/{g['lutris_id']}"
    return ["flatpak", "run", FLATPAK_ID, url] if g.get("lutris_flatpak") else ["lutris", url]
