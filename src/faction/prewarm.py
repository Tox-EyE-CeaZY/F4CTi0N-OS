"""Prewarm: read the files of the apps you open most into the page cache while the TV is idle, so
the next launch loads from RAM instead of the SSD ("opens in a snap" without keeping apps running).

    python3 -m faction.prewarm [--budget-mb N] [--dry-run] [KEY ...]

KEYs are launch keys as the shell uses them (builtin:youtube, builtin:browser, app:<id>); with none,
the most recently opened apps (games.json last_played) are used.

Why this costs nothing that matters: the page cache is the first thing the kernel drops when an app
needs memory, and it counts as available memory. It never starts an app, so no CPU or RAM is held.
It still backs off:
- before and during the run: stops when MemAvailable falls under max(1 GiB, 25 % of RAM), when
  memory or IO pressure (PSI) rises, or when a game is running;
- reads at most RATE_MB_S (NVMe ignores IO priorities, so it limits itself) at nice 19, IO idle;
- reads at most --budget-mb per run, and skips Steam games (too big, and a game is a game).
Setting prewarm.enabled = false turns it off.
"""
from __future__ import annotations

import argparse
import configparser
import ctypes
import logging
import mmap
import os
import re
import shutil
import sys
import time
from pathlib import Path

log = logging.getLogger("faction.prewarm")

CHUNK = 1 << 20
RATE_MB_S = 80
DEFAULT_BUDGET_MB = 1024
RECENT_APPS = 4
MIN_AVAILABLE = 1 << 30            # bytes; and at least MIN_AVAILABLE_FRAC of MemTotal
MIN_AVAILABLE_FRAC = 0.25
PSI_MEMORY_MAX = 1.0               # "some avg10" percent
PSI_IO_MAX = 20.0
CHECK_EVERY = 32 << 20             # re-check the conditions every 32 MiB read

CHROMIUM_DIRS = ("/usr/lib64/chromium-browser", "/usr/lib/chromium-browser", "/usr/lib/chromium")
FLATPAK_ROOTS = (Path("/var/lib/flatpak"),)
SKIP_DIRS = {"swiftshader"}                     # software GL fallback (unused with a GPU)
KEEP_LOCALES = ("en-US.pak",)                  # of locales/, only English (other languages unused)


# ----- conditions -----
def meminfo(path: str = "/proc/meminfo") -> dict[str, int]:
    out = {}
    try:
        for line in open(path):
            k, _, v = line.partition(":")
            parts = v.split()
            if parts:
                out[k] = int(parts[0]) * (1024 if len(parts) > 1 else 1)
    except (OSError, ValueError):
        pass
    return out


def psi_some_avg10(kind: str, root: str = "/proc/pressure") -> float:
    try:
        for line in open(f"{root}/{kind}"):
            if line.startswith("some"):
                m = re.search(r"avg10=([\d.]+)", line)
                return float(m.group(1)) if m else 0.0
    except OSError:
        pass
    return 0.0


def game_running(proc: str = "/proc") -> bool:
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return False
    for p in pids:
        try:
            with open(f"{proc}/{p}/cmdline", "rb") as f:
                argv = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        # Steam starts every game as `reaper SteamLaunch AppId=N -- ...` (the client itself isn't one)
        if argv and (os.path.basename(argv[0]) == "reaper" or "SteamLaunch" in argv):
            return True
    return False


def why_not(mem=meminfo, psi=psi_some_avg10, game=game_running) -> str | None:
    """None when it's fine to read; else the reason to stop."""
    m = mem()
    total, avail = m.get("MemTotal", 0), m.get("MemAvailable", 0)
    if total and avail < max(MIN_AVAILABLE, int(total * MIN_AVAILABLE_FRAC)):
        return f"low memory ({avail >> 20} MiB available)"
    if psi("memory") > PSI_MEMORY_MAX:
        return "memory pressure"
    if psi("io") > PSI_IO_MAX:
        return "disk busy"
    if game():
        return "a game is running"
    return None


def be_gentle() -> None:
    try:
        os.nice(19)
    except OSError:
        pass
    nr = {"x86_64": 251, "aarch64": 30}.get(os.uname().machine)
    if nr:
        try:   # ioprio_set(IOPRIO_WHO_PROCESS, self, IOPRIO_CLASS_IDLE)
            ctypes.CDLL(None, use_errno=True).syscall(nr, 1, 0, 3 << 13)
        except (OSError, AttributeError):
            pass


# ----- what to read -----
def _settings() -> dict:
    try:
        from faction.common import settings
        return settings.load()
    except Exception:  # noqa: BLE001
        return {}


def recent_keys(n: int = RECENT_APPS) -> list[str]:
    try:
        from faction.games import library
        played = library.load_state().get("last_played", {})
    except Exception:  # noqa: BLE001
        played = {}
    keys = [k for k, _t in sorted(played.items(), key=lambda kv: -float(kv[1] or 0))
            if k.startswith(("builtin:", "app:"))]
    return keys[:n] or ["builtin:youtube"]


def flatpak_deploy(app_id: str) -> Path | None:
    homes = [Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "flatpak"]
    for root in (*FLATPAK_ROOTS, *homes):
        d = root / "app" / app_id / "current" / "active"
        if d.is_dir():
            return d
    return None


def flatpak_runtime(deploy: Path) -> Path | None:
    """The runtime an app runs on ([Application] runtime=name/arch/branch in its metadata)."""
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read(deploy / "metadata")
        ref = cp.get("Application", "runtime")
    except (configparser.Error, OSError):
        return None
    base = deploy.parents[3]          # <root>/app/<id>/current/active -> <root>
    d = base / "runtime" / ref / "active" / "files"
    return d if d.is_dir() else None


def _flatpak_id(ref: str) -> str:
    parts = [p for p in ref.split("/") if p]
    if len(parts) >= 2 and parts[0] in ("app", "runtime"):
        return parts[1]
    return parts[0] if parts else ref


def chromium_files() -> list[Path]:
    for d in CHROMIUM_DIRS:
        p = Path(d)
        if p.is_dir():
            return [p]
    exe = shutil.which("chromium-browser") or shutil.which("chromium")
    return [Path(os.path.realpath(exe))] if exe else []


def flatpak_files(app_id: str) -> list[Path]:
    d = flatpak_deploy(app_id)
    if d is None:
        return []
    out = [d / "files"]
    rt = flatpak_runtime(d)
    if rt is not None:
        out += [rt / "lib", rt / "lib64", rt / "bin"]     # libraries it loads at start, not its docs/data
    return out


def paths_for(key: str, settings: dict | None = None) -> list[Path]:
    s = _settings() if settings is None else settings
    kind, _, rest = key.partition(":")
    if kind == "builtin":
        if rest == "youtube":
            engine = s.get("youtube.engine", "auto")
            if engine in ("auto", "vacuumtube") and flatpak_deploy("rocks.shy.VacuumTube"):
                return flatpak_files("rocks.shy.VacuumTube")
            return chromium_files()
        if rest in ("browser", "pluto-web"):
            engine = s.get("browser.engine", "auto")
            if engine in ("auto", "chrome") and flatpak_deploy("com.google.Chrome"):
                return flatpak_files("com.google.Chrome")
            return chromium_files()
        return []                     # steam (a game launcher), waydroid, jellyfin (in the shell)
    if kind == "app":
        try:
            from faction.pkg import registry
            e = registry.get(rest)
        except Exception:  # noqa: BLE001
            e = None
        if not e:
            return []
        t = e.get("type")
        if t == "flatpak":
            return flatpak_files(_flatpak_id(e.get("flatpak_ref") or e.get("entry", "")))
        if t == "web":
            return chromium_files()
        if t == "native" and e.get("path"):
            return [Path(e["path"])]
    return []


def files_under(roots: list[Path]):
    seen: set[tuple[int, int]] = set()
    for root in roots:
        if root.is_file():
            yield root
            continue
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
            if Path(dirpath).name == "locales":
                filenames = [f for f in filenames if f in KEEP_LOCALES]
            for f in sorted(filenames):
                p = Path(dirpath, f)
                try:
                    st = p.stat()
                except OSError:
                    continue
                if not p.is_file() or (st.st_dev, st.st_ino) in seen:
                    continue
                seen.add((st.st_dev, st.st_ino))
                yield p


# ----- reading -----
_libc = None


def resident(fd: int, size: int) -> float:
    """Fraction of the file already in the page cache (mincore), so a re-run skips what is still warm.
    -1.0 when it can't tell."""
    global _libc
    if size <= 0:
        return 1.0
    try:
        if _libc is None:
            _libc = ctypes.CDLL(None, use_errno=True)
            _libc.mincore.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)
        page = mmap.PAGESIZE
        pages = (size + page - 1) // page
        with mmap.mmap(fd, size, access=mmap.ACCESS_COPY) as mm:   # private mapping: never written
            buf = (ctypes.c_char * size).from_buffer(mm)
            try:
                vec = (ctypes.c_ubyte * pages)()
                if _libc.mincore(ctypes.addressof(buf), size, vec) != 0:
                    return -1.0
                return sum(b & 1 for b in vec) / pages
            finally:
                del buf
    except (OSError, ValueError, AttributeError, TypeError, BufferError):
        return -1.0


def warm(files, budget: int, check=why_not, sleep=time.sleep, clock=time.monotonic,
         rate: int = RATE_MB_S << 20) -> tuple[int, str]:
    """Read files until the budget is spent or a check fails. Returns (bytes read, reason stopped)."""
    done, since_check, t0 = 0, 0, clock()
    for p in files:
        try:
            fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOATIME", 0))
        except OSError:
            try:
                fd = os.open(p, os.O_RDONLY)
            except OSError:
                continue
        try:
            try:
                size = os.fstat(fd).st_size
            except OSError:
                size = 0
            if resident(fd, size) >= 0.9:
                continue              # still warm from last time
            while True:
                if done >= budget:
                    return done, "budget"
                if since_check >= CHECK_EVERY:
                    since_check = 0
                    reason = check()
                    if reason:
                        return done, reason
                try:
                    n = len(os.read(fd, CHUNK))
                except OSError:
                    break
                if not n:
                    break
                done += n
                since_check += n
                ahead = done / rate - (clock() - t0)
                if ahead > 0:
                    sleep(ahead)
        finally:
            os.close(fd)
    return done, "done"


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="faction-prewarm: %(message)s", stream=sys.stderr)
    ap = argparse.ArgumentParser(prog="faction-prewarm")
    ap.add_argument("keys", nargs="*")
    ap.add_argument("--budget-mb", type=int, default=DEFAULT_BUDGET_MB)
    ap.add_argument("--dry-run", action="store_true", help="list what would be read")
    a = ap.parse_args(argv)
    s = _settings()
    if s.get("prewarm.enabled", True) in (False, "false", "off", 0):
        log.info("off (prewarm.enabled = false)")
        return 0
    keys = a.keys or recent_keys()
    roots: list[Path] = []
    for k in keys:
        for p in paths_for(k, s):
            if p not in roots:
                roots.append(p)
    if a.dry_run:
        for f in files_under(roots):
            print(f)
        return 0
    be_gentle()
    reason = why_not()
    if reason:
        log.info("skipped: %s", reason)
        return 0
    t = time.monotonic()
    n, reason = warm(files_under(roots), a.budget_mb << 20)
    log.info("read %d MiB for %s in %.1f s (%s)", n >> 20, ", ".join(keys), time.monotonic() - t, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
