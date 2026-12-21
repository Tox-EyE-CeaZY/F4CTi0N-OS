"""Steam library scan: installed games (appmanifest ACF) + non-Steam shortcuts (shortcuts.vdf)."""
from __future__ import annotations

import os
from pathlib import Path

from ..common import paths
from . import desktop, vdf


def shared_library() -> Path:
    """Device-wide Steam library shared by all profiles (docs/USERS.md §2)."""
    return Path(getattr(paths, "STEAM_LIBRARY", paths.STATE / "steam-library"))

HOME = Path.home()

# Runtimes/tools that show up as "installed apps" but are not games.
TOOL_APPIDS = {
    "228980",   # Steamworks Common Redistributables
    "1070560", "1391110", "1628350", "1826330", "2180100",  # Steam Linux Runtime (1.0/soldier/sniper/...)
    "961940", "1054830", "1113280", "1245040", "1420170", "1493710", "1580130", "1887720",
    "2348590", "2805730", "3658110",  # Proton versions / Experimental / EasyAntiCheat / BattlEye
}
TOOL_PREFIXES = ("proton", "steam linux runtime", "steamworks", "steamvr")
# StateFlags bit 4 = fully installed
STATE_INSTALLED = 4


def steam_roots(home: Path = HOME) -> list[Path]:
    cands = [home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root",
             home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
             home / ".var/app/com.valvesoftware.Steam/data/Steam"]
    out, seen = [], set()
    for c in cands:
        try:
            r = c.resolve()
        except OSError:
            continue
        if (r / "steamapps").is_dir() and r not in seen:
            seen.add(r)
            out.append(r)
    return out


def is_flatpak_root(root: Path) -> bool:
    return "/.var/app/com.valvesoftware.Steam/" in str(root)


def library_folders(root: Path, shared: Path | None = None) -> list[Path]:
    libs = [root]
    shared = shared_library() if shared is None else shared
    f = root / "steamapps/libraryfolders.vdf"
    try:
        data = vdf.loads(f.read_text(errors="replace"))
    except OSError:
        data = {}
    lf = data.get("libraryfolders", data)
    for k, v in lf.items():
        if not k.isdigit():
            continue
        p = v.get("path") if isinstance(v, dict) else v
        if p:
            pp = Path(p)
            if pp not in libs and (pp / "steamapps").is_dir():
                libs.append(pp)
    # Always include the shared library, even before Steam has registered it.
    if shared not in libs and (shared / "steamapps").is_dir():
        libs.append(shared)
    return libs


def steam_running(root: Path) -> bool:
    for pidfile in (root.parent / "steam.pid", Path.home() / ".steam/steam.pid"):
        try:
            pid = int(pidfile.read_text().strip())
        except (OSError, ValueError):
            continue
        if Path(f"/proc/{pid}").exists():
            return True
    return False


def ensure_shared_library(root: Path, shared: Path | None = None) -> bool:
    """Register the shared library folder in this profile's libraryfolders.vdf.

    Idempotent; returns True if the file was changed. Skipped while Steam runs (it would overwrite
    the file on exit) and before Steam's first run (no libraryfolders.vdf yet); call again later.
    """
    shared = shared_library() if shared is None else shared
    f = root / "steamapps/libraryfolders.vdf"
    if not shared.is_dir() or not f.is_file() or steam_running(root):
        return False
    try:
        (shared / "steamapps").mkdir(exist_ok=True)
    except OSError:
        pass
    try:
        data = vdf.loads(f.read_text(errors="replace"))
    except OSError:
        return False
    lf = data.setdefault("libraryfolders", {})
    known = {str(v.get("path", "")).rstrip("/") for k, v in lf.items() if isinstance(v, dict)}
    if str(shared).rstrip("/") in known:
        return False
    idx = max((int(k) for k in lf if k.isdigit()), default=-1) + 1
    lf[str(idx)] = {"path": str(shared), "label": "F4CTi0N shared", "contentid": "0",
                    "totalsize": "0", "update_clean_bytes_tally": "0",
                    "time_last_update_verified": "0", "apps": {}}
    tmp = f.with_suffix(".faction-tmp")
    tmp.write_text(vdf.dumps(data))
    tmp.replace(f)
    return True


def _is_tool(appid: str, name: str) -> bool:
    return appid in TOOL_APPIDS or name.lower().startswith(TOOL_PREFIXES)


def art(root: Path, appid: str) -> dict:
    """Local artwork from Steam's library cache (old flat layout and new per-app dirs)."""
    cache = root / "appcache/librarycache"
    out = {}
    for key, names in (("image", ("library_600x900.jpg", "library_capsule.jpg")),
                       ("banner", ("library_hero.jpg", "header.jpg")),
                       ("logo", ("logo.png",))):
        for n in names:
            for p in (cache / appid / n, cache / f"{appid}_{n}"):
                if p.is_file():
                    out[key] = str(p)
                    break
            else:
                # new layout may nest files in a hash subdir
                d = cache / appid
                if d.is_dir():
                    hits = sorted(d.glob(f"*/{n}"))
                    if hits:
                        out[key] = str(hits[0])
            if key in out:
                break
    return out


def installed_games(root: Path, shared: Path | None = None) -> list[dict]:
    games, seen = [], set()
    flat = is_flatpak_root(root)
    for lib in library_folders(root, shared):
        for acf in sorted((lib / "steamapps").glob("appmanifest_*.acf")):
            try:
                st = vdf.loads(acf.read_text(errors="replace")).get("appstate", {})
            except OSError:
                continue
            appid, name = str(st.get("appid", "")), st.get("name", "")
            if not appid or appid in seen or _is_tool(appid, name):
                continue
            try:
                flags = int(st.get("stateflags", STATE_INSTALLED))
            except ValueError:
                flags = STATE_INSTALLED
            if not flags & STATE_INSTALLED:
                continue
            seen.add(appid)
            g = {
                "id": f"steam:{appid}",
                "title": name or f"Steam app {appid}",
                "subtitle": "Steam",
                "source": "steam",
                "kind": "game",
                "steam_appid": appid,
                "steam_flatpak": flat,
                "install_dir": str(lib / "steamapps/common" / st.get("installdir", "")),
                "size": int(st.get("sizeondisk", 0) or 0),
                "last_played": int(st.get("lastplayed", 0) or 0),
            }
            g.update(art(root, appid))
            games.append(g)
    return games


def shortcut_gameid(appid: int) -> int:
    """64-bit game id used by steam://rungameid/ for non-Steam shortcuts."""
    return ((appid & 0xFFFFFFFF) << 32) | 0x02000000


def shortcuts(root: Path) -> list[dict]:
    out = []
    flat = is_flatpak_root(root)
    for f in sorted((root / "userdata").glob("*/config/shortcuts.vdf")):
        try:
            data = vdf.binary_loads(f.read_bytes())
        except (OSError, ValueError, IndexError):
            continue
        grid = f.parent / "grid"
        for sc in (data.get("shortcuts") or {}).values():
            if not isinstance(sc, dict) or sc.get("ishidden"):
                continue
            name = sc.get("appname", "")
            appid = sc.get("appid")
            if not name or appid is None:
                continue
            if desktop.is_launcher(name, sc.get("exe", "")):    # Lutris etc. added as a shortcut
                continue
            uid = appid & 0xFFFFFFFF
            g = {
                "id": f"steam-shortcut:{uid}",
                "title": name,
                "subtitle": "Steam (non-Steam game)",
                "source": "steam",
                "kind": "game",
                "steam_gameid": str(shortcut_gameid(appid)),
                "steam_flatpak": flat,
                "exe": sc.get("exe", "").strip('"'),
                "last_played": sc.get("lastplaytime", 0),
            }
            for key, pat in (("image", f"{uid}p.*"), ("banner", f"{uid}_hero.*")):
                hits = sorted(grid.glob(pat)) if grid.is_dir() else []
                if hits:
                    g[key] = str(hits[0])
            out.append(g)
    return out


def scan(home: Path = HOME, shared: Path | None = None) -> list[dict]:
    out, seen = [], set()
    for root in steam_roots(home):
        try:
            ensure_shared_library(root, shared)
        except Exception:  # never let registration break the scan
            pass
        for g in installed_games(root, shared) + shortcuts(root):
            if g["id"] not in seen:
                seen.add(g["id"])
                out.append(g)
    return out


def is_installed(home: Path = HOME) -> bool:
    return bool(steam_roots(home)) or any(
        os.access(os.path.join(p, "steam"), os.X_OK) for p in os.environ.get("PATH", "").split(":"))
