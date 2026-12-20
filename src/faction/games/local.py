"""Games that aren't from a store: folders dropped in ~/Games (or a Games folder on a USB drive).

Each folder directly inside a Games folder is one game, titled after the folder. The scanner picks
the game's own program inside it, skipping installers, uninstallers, redistributables and crash
reporters. Windows games (.exe) run through umu-run (Proton outside Steam, one Wine prefix per
game); Linux games (.x86_64, .AppImage, start.sh/run.sh) run directly. A folder whose only .exe is
an installer isn't listed. If the guess is wrong, drop a `faction-game.json` in the folder:
{"title": "...", "exec": "relative/path/Game.exe", "args": ["-windowed"]}.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from ..common import paths

HOME = Path.home()
MAX_DEPTH = 3
SKIP = re.compile(
    r"(unins|setup|install|redist|vc_?redist|dxsetup|directx|dotnet|netfx|physx|oalinst|"
    r"crash|report|bugsplat|ue4prereq|prereq|easyanticheat|^eac|battleye|helper|updater?$|"
    r"config|settings|launcherpatcher|unitycrashhandler|cefprocess|webhelper|notification)", re.I)
INSTALLER = re.compile(r"^(setup|install)|setup[^/]*\.exe$|installer", re.I)
NATIVE_SCRIPTS = ("start.sh", "run.sh", "launch.sh", "start", "run")
OVERRIDE = "faction-game.json"


def games_dirs(home: Path = HOME) -> list[Path]:
    dirs = [home / "Games", home / "games"]
    for base in (Path("/media"), Path("/run/media") / home.name):
        try:
            for mnt in base.iterdir():
                dirs += [mnt / "Games", mnt / "games"]
        except OSError:
            pass
    out, seen = [], set()
    for d in dirs:
        try:
            r = d.resolve()
        except OSError:
            continue
        if r.is_dir() and r not in seen:
            seen.add(r)
            out.append(r)
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _files(folder: Path):
    """(path, depth) for files up to MAX_DEPTH, skipping Wine prefixes and hidden dirs."""
    stack = [(folder, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith(".") or e.name in ("pfx", "drive_c", "_CommonRedist", "__redist", "redist"):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH:
                        stack.append((Path(e.path), depth + 1))
                elif e.is_file():
                    yield Path(e.path), depth
            except OSError:
                continue


def _score(p: Path, depth: int, folder: Path) -> tuple:
    stem = _norm(p.stem.replace("-Win64-Shipping", "").replace("-Win32-Shipping", ""))
    name = _norm(folder.name)
    match = bool(stem) and (stem == name or stem in name or name in stem)
    try:
        size = p.stat().st_size
    except OSError:
        size = 0
    # name match first, then shallow (the root stub beats Binaries/Win64/*-Shipping.exe), then size
    return (match, -depth, size)


def pick(folder: Path) -> tuple[str, Path] | None:
    """('windows'|'native', program) for the game in `folder`, or None (nothing runnable)."""
    exes, natives = [], []
    for p, depth in _files(folder):
        low = p.name.lower()
        if low.endswith(".exe"):
            if not SKIP.search(p.stem):
                exes.append((p, depth))
        elif low.endswith((".x86_64", ".appimage")) or (
                low in NATIVE_SCRIPTS and depth == 0 and os.access(p, os.X_OK)):
            natives.append((p, depth))
    if natives:
        return "native", max(natives, key=lambda t: _score(t[0], t[1], folder))[0]
    if exes:
        return "windows", max(exes, key=lambda t: _score(t[0], t[1], folder))[0]
    return None


def _override(folder: Path) -> dict:
    try:
        d = json.loads((folder / OVERRIDE).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "game"


def scan(home: Path = HOME) -> list[dict]:
    out, seen = [], set()
    for gd in games_dirs(home):
        try:
            folders = sorted(p for p in gd.iterdir() if p.is_dir() and not p.name.startswith("."))
        except OSError:
            continue
        for folder in folders:
            ov = _override(folder)
            if ov.get("exec"):
                prog = (folder / ov["exec"]).resolve()
                if not prog.is_file():
                    continue
                kind = "windows" if prog.suffix.lower() in (".exe", ".bat", ".msi") else "native"
            else:
                found = pick(folder)
                if not found:
                    continue
                kind, prog = found
            gid = f"local:{_slug(folder.name)}"
            if gid in seen:
                continue
            seen.add(gid)
            cover = next((folder / n for n in ("cover.jpg", "cover.png", "folder.jpg") if (folder / n).is_file()), None)
            out.append({
                "id": gid, "title": ov.get("title") or folder.name,
                "subtitle": "Windows game" if kind == "windows" else "Game",
                "source": "local", "kind": "game", "local_kind": kind,
                "local_program": str(prog), "local_args": [str(a) for a in ov.get("args", [])],
                "image": str(cover) if cover else None,
            })
    return out


def prefix_for(g: dict) -> Path:
    return paths.DATA / "prefixes" / g["id"].split(":", 1)[1]


def launch_argv(g: dict) -> list[str]:
    from .launcher import LaunchError
    prog = Path(g["local_program"])
    args = list(g.get("local_args") or [])
    # games load their data relative to their own folder
    cd = ["env", "-C", str(prog.parent)]
    if g.get("local_kind") == "native":
        if prog.suffix.lower() == ".sh" or not os.access(prog, os.X_OK):
            return cd + ["sh", str(prog)] + args
        return cd + [str(prog)] + args
    umu = shutil.which("umu-run")
    if not umu:
        raise LaunchError("Windows games need umu-launcher, which isn't installed")
    pfx = prefix_for(g)
    pfx.mkdir(parents=True, exist_ok=True)
    # GAMEID lets umu apply per-game protonfixes when it knows the game; umu-default otherwise.
    # PROTONPATH unset: umu fetches and keeps UMU-Proton up to date by itself.
    return cd + [f"WINEPREFIX={pfx}", "GAMEID=umu-default", "STORE=none", umu, str(prog)] + args
