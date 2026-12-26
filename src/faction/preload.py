"""Preload: start Steam (and Android) in the background once Home is up, so they open without a
loading wait. The shell calls tick() from a worker: first PRELOAD_FIRST_MS after Home's first
frame, then every PRELOAD_EVERY_MS (see backend.Shell._preload).

Steam (setting steam.preload, default on): the client starts with `-silent` (no window, no Big
Picture), the same state a game launched from Faction leaves it in. It runs in its own user scope
with a low CPU/IO weight while it starts up, so Home stays smooth, and gets normal weight after
STEAM_SETTLE_S, because the games it starts later run in that scope too. It is not frozen: idle
Steam uses almost no CPU and keeps downloading updates. Games and Big Picture then skip Steam's
own start-up and sign-in. Skipped when: Lite tier, Steam not installed, nobody signed in with a
remembered password (a hidden sign-in window would just sit there), Steam already running, an app
in front, or memory is short.

Android (setting android.preload, default off until the post-boot crash is fixed): booted hidden
through faction.games.preload(), so its window is never shown and it isn't in the recents or
counted as open for updates; it is frozen (games/freeze.py) as soon as it reaches its home screen,
and opening Android or an Android app just thaws it. Needs freezing on (apps.freeze_on_home),
Android already set up, enough RAM, and nothing in front. A frozen Android still holds its memory,
so one that was never opened is shut down again when memory runs low (should_drop_android).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("faction.preload")

GIB = 1 << 30
STEAM_MIN_TOTAL = 4 * GIB             # below this, Steam idling in RAM costs more than it saves
STEAM_MIN_AVAILABLE = 3 * GIB // 2
STEAM_SETTLE_S = 120.0                # low priority this long after it starts
STEAM_START_WEIGHT = 10               # CPUWeight/IOWeight while starting (default is 100)
STEAM_SCOPE = "faction-steam-preload"

ANDROID_MIN_TOTAL = 15 * GIB // 2     # ~8 GB machines (7.6 GiB usable) and up
ANDROID_MIN_AVAILABLE = 3 * GIB
ANDROID_DELAY_S = 150.0               # after Home's first frame (and after Steam has settled in)
ANDROID_DROP_AVAILABLE = 3 * GIB // 4  # a never-opened Android goes when available memory falls under
ANDROID_DROP_FRAC = 0.08               # max(this, this share of RAM)
ANDROID_ID = "builtin:waydroid"
ANDROID_TITLE = "Android Apps"         # BUILTINS name, so the recents read the same as a tile launch
WAYDROID_LAUNCH = "/usr/libexec/faction/waydroid-launch"
WAYDROID_LIB = Path("/var/lib/waydroid")


def _off(v) -> bool:
    return v in (False, "false", "off", 0, "0")


def _settings() -> dict:
    try:
        from faction.common import settings
        return settings.load()
    except Exception:  # noqa: BLE001
        return {}


def meminfo(path: str = "/proc/meminfo") -> dict[str, int]:
    from faction.prewarm import meminfo as _m
    return _m(path)


# ----- Steam -----
def steam_signed_in(roots: list[Path]) -> bool:
    """Someone signed in to Steam before and let it remember them (config/loginusers.vdf), so a
    silent start signs in by itself instead of waiting on a hidden sign-in window."""
    from faction.games import vdf
    for root in roots:
        try:
            data = vdf.loads((root / "config/loginusers.vdf").read_text(errors="replace"))
        except OSError:
            continue
        users = data.get("users", data)
        for u in users.values() if isinstance(users, dict) else []:
            if isinstance(u, dict) and "1" in (str(u.get("rememberpassword", "")), str(u.get("allowautologin", ""))):
                return True
    return False


def steam_reason(settings: dict, mem: dict[str, int], tier: str, roots: list[Path],
                 client_running: bool, app_in_front: bool) -> str | None:
    """None = start Steam now; else why not."""
    if _off(settings.get("steam.preload", True)):
        return "off (steam.preload)"
    if tier != "full":
        return "Lite tier"
    if not roots:
        return "Steam isn't installed"
    if client_running:
        return "already running"
    if app_in_front:
        return "an app is open"
    total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    if total and total < STEAM_MIN_TOTAL:
        return f"only {total >> 20} MiB of RAM"
    if total and avail < STEAM_MIN_AVAILABLE:
        return f"low memory ({avail >> 20} MiB available)"
    if not steam_signed_in(roots):
        return "nobody is signed in to Steam"
    return None


def steam_argv(flatpak: bool) -> list[str]:
    return (["flatpak", "run", "com.valvesoftware.Steam"] if flatpak else ["steam"]) + ["-silent"]


def scoped(argv: list[str], unit: str, weight: int) -> list[str]:
    """Run argv in its own transient user scope with this CPU/IO weight (systemd-run keeps our
    environment: DISPLAY and gamescope's variables)."""
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}",
            "-p", f"CPUWeight={weight}", "-p", f"IOWeight={weight}", "--"] + argv


def start_steam(flatpak: bool, popen=subprocess.Popen, which=shutil.which, sleep=time.sleep,
                clock=time.time) -> str | None:
    """Start the Steam client hidden. Returns the scope unit to settle later, or None (no
    systemd-run: started without a scope, at normal priority)."""
    argv = steam_argv(flatpak)
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              start_new_session=True)
    if which("systemd-run"):
        unit = f"{STEAM_SCOPE}-{int(clock())}"
        p = popen(scoped(argv, unit, STEAM_START_WEIGHT), **kw)
        sleep(2.0)
        if p.poll() in (None, 0):
            return unit
        log.warning("systemd-run failed (%s); starting Steam without a scope", p.returncode)
    popen(argv, **kw)
    return None


def settle_steam(unit: str, run=subprocess.run) -> None:
    """Back to normal weight: games Steam starts run in this scope."""
    try:
        run(["systemctl", "--user", "set-property", "--runtime", f"{unit}.scope",
             "CPUWeight=100", "IOWeight=100"], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


# ----- Android -----
def android_flavor(lib: Path = WAYDROID_LIB) -> str:
    try:
        return "".join(c for c in (lib / "faction-flavor").read_text() if c.isalpha())
    except OSError:
        return ""


def android_initialized(lib: Path = WAYDROID_LIB) -> bool:
    try:
        return (lib / "waydroid.cfg").stat().st_size > 0
    except OSError:
        return False


def android_reason(settings: dict, mem: dict[str, int], tier: str, since_home_s: float,
                   initialized: bool, flavor: str, freeze_on: bool, tracked: bool,
                   app_in_front: bool) -> str | None:
    """None = boot Android hidden now; else why not."""
    if not settings.get("android.preload", False) or _off(settings.get("android.preload")):
        return "off (android.preload)"
    if tier != "full":
        return "Lite tier"
    if tracked:
        return "already running"
    if not initialized or not flavor:
        return "Android isn't set up"
    if flavor == "tablet" and not settings.get("android.tv_offered"):
        return "Android TV switch not offered yet"      # the tile asks first
    if not freeze_on:
        return "pausing apps on Home is off (it would run the whole time)"
    if since_home_s < ANDROID_DELAY_S:
        return "too soon after start-up"
    if app_in_front:
        return "an app is open"
    total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    if total and total < ANDROID_MIN_TOTAL:
        return f"only {total >> 20} MiB of RAM"
    if total and avail < ANDROID_MIN_AVAILABLE:
        return f"low memory ({avail >> 20} MiB available)"
    return None


def should_drop_android(mem: dict[str, int]) -> bool:
    """A preloaded, never-opened Android holds ~1.5-2 GB even frozen: give it back when memory is short."""
    total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    if not total:
        return False
    return avail < max(ANDROID_DROP_AVAILABLE, int(total * ANDROID_DROP_FRAC))


def android_entry() -> dict:
    return {"id": ANDROID_ID, "title": ANDROID_TITLE, "kind": "app", "source": "custom",
            "exec": [WAYDROID_LAUNCH]}


# ----- one pass -----
def tick(since_home_s: float, settings: dict | None = None, mem: Callable[[], dict] = meminfo,
         settle: Callable[[str], None] | None = None) -> dict:
    """One look: drop a never-opened Android on low memory, start Steam, boot Android. Blocking
    (call from a worker). settle(unit) is called later to give Steam normal priority; default is
    a timer thread. Returns what it did: {"steam": reason|"started", "android": ...}."""
    import faction.games as g
    from faction.games import ingame, launcher, steam

    s = _settings() if settings is None else settings
    m = mem()
    out: dict[str, str] = {}
    hidden = g.hidden_ids()
    if ANDROID_ID in hidden and should_drop_android(m):
        log.info("memory is short (%d MiB available): closing preloaded Android", m.get("MemAvailable", 0) >> 20)
        g.quit_game(ANDROID_ID)
        out["android"] = "dropped"
        return out
    open_ = [a for a in g.running_apps()]
    in_front = any(a.get("front") for a in open_)
    tier = launcher.tier()
    roots = steam.steam_roots()
    client = bool(ingame.steam_client_pids(ingame._proc_cmdlines()))
    why = steam_reason(s, m, tier, roots, client, in_front)
    if why is None:
        flat = any(steam.is_flatpak_root(r) for r in roots)     # same choice as the shell's Big Picture
        unit = start_steam(flat)
        log.info("started Steam in the background%s", f" ({unit})" if unit else "")
        out["steam"] = "started"
        if unit:
            if settle is None:
                import threading
                t = threading.Timer(STEAM_SETTLE_S, settle_steam, args=(unit,))
                t.daemon = True
                t.start()
            else:
                settle(unit)
    else:
        out["steam"] = why
    ses = ingame.session()
    why = android_reason(s, m, tier, since_home_s, android_initialized(), android_flavor(),
                         ses.available() and ses.freeze_enabled(), g.is_running(ANDROID_ID), in_front)
    if why is None and not ses.available():
        why = "not in the TV session"
    if why is None and not os.access(WAYDROID_LAUNCH, os.X_OK):
        why = "waydroid-launch missing"
    if why is None:
        g.preload(android_entry())
        log.info("booting Android in the background")
        out["android"] = "started"
    else:
        out["android"] = why
    return out
