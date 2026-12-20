"""Build and run launch commands. Games need the full tier (gamescope); apps run on both tiers.

Inside the TV session on the full tier the shell already runs under embedded gamescope, so games
are started as plain children and gamescope composites/focuses them. Outside gamescope (desktop
mode, dev machines) games are wrapped in a nested `gamescope -f` so behaviour matches.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..common import paths
from . import heroic, local, lutris

STEAM_FLATPAK = "com.valvesoftware.Steam"


class LaunchError(Exception):
    pass


def tier() -> str:
    """full|lite. Order: $FACTION_TIER, $XDG_RUNTIME_DIR/faction/tier, kernel faction.tier=, /etc/faction/tier."""
    t = os.environ.get("FACTION_TIER")
    if t in ("full", "lite"):
        return t
    for f in (paths.RUNTIME / "tier",):
        try:
            v = f.read_text().strip()
            if v in ("full", "lite"):
                return v
        except OSError:
            pass
    try:
        for tok in Path("/proc/cmdline").read_text().split():
            if tok.startswith("faction.tier=") and tok[11:] in ("full", "lite"):
                return tok[11:]
    except OSError:
        pass
    try:
        v = (paths.SYSTEM_CONFIG / "tier").read_text().strip()
        if v in ("full", "lite"):
            return v
    except OSError:
        pass
    return "full"


def in_gamescope(env: dict | None = None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("GAMESCOPE_WAYLAND_DISPLAY")) or env.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope"


def steam_argv(g: dict) -> list[str]:
    target = g.get("steam_gameid") or g["steam_appid"]
    url = f"steam://rungameid/{target}"
    base = ["flatpak", "run", STEAM_FLATPAK] if g.get("steam_flatpak") else ["steam"]
    # -silent: no Steam window; game appears directly. Big Picture/mode flipping is M2.
    return base + ["-silent", url]


def base_argv(g: dict) -> list[str]:
    src = g.get("source")
    if src == "steam":
        return steam_argv(g)
    if src == "heroic":
        return heroic.launch_argv(g)
    if src == "lutris":
        return lutris.launch_argv(g)
    if src == "local":
        return local.launch_argv(g)
    if g.get("exec"):
        return list(g["exec"]) if isinstance(g["exec"], list) else ["sh", "-c", g["exec"]]
    if g.get("flatpak_id"):
        return ["flatpak", "run", g["flatpak_id"]]
    raise LaunchError(f"don't know how to launch {g.get('id')}")


def build(g: dict, env: dict | None = None, tier_: str | None = None,
          size: tuple[int, int] | None = None) -> list[str]:
    t = tier_ or tier()
    kind = g.get("kind", "game")
    if kind == "game" and t != "full":
        raise LaunchError("Games need the full tier (Vulkan GPU). This device runs F4CTi0N Lite.")
    argv = base_argv(g)
    # Steam/Heroic/Lutris spawn the game themselves; wrapping their client in nested gamescope
    # would trap the launcher, so only direct executables get wrapped.
    if kind == "game" and not in_gamescope(env) and g.get("source") not in ("steam", "heroic", "lutris") \
            and shutil.which("gamescope"):
        w, h = size or (1920, 1080)
        argv = ["gamescope", "-f", "-W", str(w), "-H", str(h), "--"] + argv
    return argv


def launch(g: dict, env: dict | None = None) -> subprocess.Popen:
    argv = build(g, env)
    run_env = dict(os.environ if env is None else env)
    run_env["FACTION_LAUNCHED_ID"] = g.get("id", "")
    try:
        return subprocess.Popen(argv, env=run_env, stdin=subprocess.DEVNULL, start_new_session=True)
    except FileNotFoundError as e:
        raise LaunchError(f"{argv[0]} is not installed") from e
