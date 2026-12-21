"""Freedesktop .desktop scan (native + Flatpak exports): games and launchable apps."""
from __future__ import annotations

import configparser
import os
import re
import shlex
from pathlib import Path

HOME = Path.home()
FIELD_CODES = re.compile(r"%[fFuUdDnNickvm%]")
# Exec targets already covered by dedicated scanners → skip to avoid duplicates
LAUNCHER_URLS = ("steam://rungameid", "heroic://launch", "lutris:rungameid", "lutris:rungame")
SKIP_IDS = {"steam.desktop", "com.valvesoftware.Steam.desktop"}
# Game-store clients: they are apps with their own tile, not entries for the Games row.
LAUNCHER_NAME = re.compile(
    r"^(steam(\s+(big\s*picture|game\s*mode|gaming\s*mode|deck(\s+ui)?))?(\s+\(.*\))?|lutris|"
    r"heroic(\s+games\s+launcher)?|bottles|itch|minigalaxy|gog\s+galaxy)$", re.I)
LAUNCHER_EXEC = re.compile(r"(-gamepadui|-bigpicture|steam://open/bigpicture|\blutris\b|net\.lutris\.Lutris|"
                           r"com\.heroicgameslauncher\.hgl|\bheroic\b|com\.valvesoftware\.Steam)", re.I)


def is_launcher(name: str, exec_line: str, did: str = "") -> bool:
    if did in SKIP_IDS or LAUNCHER_NAME.match(name.strip()):
        return True
    return bool(LAUNCHER_EXEC.search(exec_line)) and not re.search(r"(rungame|launch\?appName)", exec_line)


def app_dirs(home: Path = HOME) -> list[Path]:
    data_home = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    dirs = [data_home / "applications",
            data_home / "flatpak/exports/share/applications",
            Path("/var/lib/flatpak/exports/share/applications")]
    for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if d:
            dirs.append(Path(d) / "applications")
    out, seen = [], set()
    for d in dirs:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def icon_dirs(home: Path = HOME) -> list[Path]:
    data_home = Path(os.environ.get("XDG_DATA_HOME", home / ".local/share"))
    bases = [data_home, data_home / "flatpak/exports/share", Path("/var/lib/flatpak/exports/share")]
    bases += [Path(d) for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if d]
    return [b / "icons" for b in bases] + [Path("/usr/share/pixmaps")]


def resolve_icon(name: str, dirs: list[Path] | None = None) -> str | None:
    if not name:
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    for d in dirs or icon_dirs():
        if d.name == "pixmaps":
            for ext in (".png", ".svg"):
                if (d / (name + ext)).is_file():
                    return str(d / (name + ext))
            continue
        for size in ("512x512", "256x256", "scalable", "192x192", "128x128", "96x96", "64x64", "48x48"):
            for ext in (".png", ".svg"):
                p = d / "hicolor" / size / "apps" / (name + ext)
                if p.is_file():
                    return str(p)
    return None


def parse(path: Path) -> dict | None:
    cp = configparser.RawConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        cp.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError, OSError):
        return None
    if not cp.has_section("Desktop Entry"):
        return None
    e = dict(cp.items("Desktop Entry"))
    if e.get("Type", "Application") != "Application":
        return None
    if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true":
        return None
    if e.get("Terminal", "").lower() == "true" or not e.get("Exec") or not e.get("Name"):
        return None
    return e


def exec_argv(exec_line: str) -> list[str]:
    try:
        argv = shlex.split(exec_line)
    except ValueError:
        argv = exec_line.split()
    return [FIELD_CODES.sub("", a) for a in argv if FIELD_CODES.sub("", a)]


def scan(home: Path = HOME, include_apps: bool = True) -> list[dict]:
    out: dict[str, dict] = {}
    idirs = icon_dirs(home)
    for d in app_dirs(home):
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*.desktop")):
            did = str(f.relative_to(d)).replace("/", "-")
            if did in out or did in SKIP_IDS:  # earlier dirs (user) override later (system)
                continue
            e = parse(f)
            if not e:
                out.setdefault(did, None)  # hidden user override masks system entry
                continue
            if any(u in e["Exec"] for u in LAUNCHER_URLS):
                out[did] = None
                continue
            cats = [c for c in e.get("Categories", "").split(";") if c]
            is_game = "Game" in cats and not is_launcher(e["Name"], e["Exec"], did)
            if not is_game and not include_apps:
                continue
            out[did] = {
                "id": f"desktop:{did[:-8]}",
                "title": e["Name"],
                "subtitle": e.get("GenericName") or e.get("Comment", ""),
                "source": "flatpak" if e.get("X-Flatpak") else "desktop",
                "kind": "game" if is_game else "app",
                "desktop_file": str(f),
                "exec": exec_argv(e["Exec"]),
                "flatpak_id": e.get("X-Flatpak"),
                "image": resolve_icon(e.get("Icon", ""), idirs),
                "categories": cats,
            }
    return [v for v in out.values() if v]
