"""Steam library scan: installed games (appmanifest ACF) + non-Steam shortcuts (shortcuts.vdf)."""
from __future__ import annotations

import json
import os
import time
import urllib.request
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
# appmanifest StateFlags (Steam's EAppState bits)
STATE_UPDATE_REQUIRED = 2
STATE_INSTALLED = 4
STATE_UPDATING = 256 | 512 | 1024 | 1048576   # update running / paused / started / downloading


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
                "steam_buildid": str(st.get("buildid", "") or ""),
                "steam_branch": _branch(st),
            }
            g.update(manifest_update(st))
            g.update(art(root, appid))
            games.append(g)
    return games


def _branch(st: dict) -> str:
    """The branch the game follows: a beta the person opted into, else public."""
    for key in ("userconfig", "mountedconfig"):
        beta = (st.get(key) or {}).get("betakey") if isinstance(st.get(key), dict) else ""
        if beta:
            return str(beta)
    return "public"


def manifest_update(st: dict) -> dict:
    """What Steam itself last wrote about an update for this game. Steam only learns of an
    update while it runs, so with Steam closed this is as fresh as its last run.
    {"update_available": bool, "update_source": "steam", "updating"?: True}"""
    try:
        flags = int(st.get("stateflags", STATE_INSTALLED))
    except ValueError:
        flags = STATE_INSTALLED
    def num(k):
        try:
            return int(st.get(k, 0) or 0)
        except ValueError:
            return 0
    build, target = str(st.get("buildid", "") or ""), str(st.get("targetbuildid", "") or "")
    pending = bool(flags & STATE_UPDATE_REQUIRED) or num("bytestodownload") > num("bytesdownloaded") \
        or (target not in ("", "0") and build not in ("", "0") and target != build)
    out = {"update_available": pending, "update_source": "steam" if pending else ""}
    if flags & STATE_UPDATING:
        out["updating"] = True
    return out


# ---- on-demand check for one game, without Steam running ----
# Steam's own update info comes over its private network protocol, which only the Steam client
# (or steamcmd) speaks. api.steamcmd.net is a public mirror of that same app info (steamcmd's
# app_info_print): the current build id of each branch. A newer build id than the installed one
# means Steam will download an update. Results are kept so the glyph stays until Steam updates.
STEAMCMD_API = "https://api.steamcmd.net/v1/info/{appid}"


def _checks_file() -> Path:
    return paths.DATA / "steam-updates.json"


def _load_checks() -> dict:
    try:
        d = json.loads(_checks_file().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_checks(d: dict) -> None:
    f = _checks_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(f)


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "F4CTi0N/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read(4_000_000))


class CheckError(Exception):
    pass


def latest_build(appid: str, branch: str = "public", get_json=None) -> str:
    try:
        d = (get_json or _get_json)(STEAMCMD_API.format(appid=int(appid)))
    except (OSError, ValueError) as e:
        raise CheckError("Couldn't reach Steam's update info. Check the network.") from e
    info = ((d or {}).get("data") or {}).get(str(appid)) or {}
    branches = (info.get("depots") or {}).get("branches") or {}
    b = branches.get(branch) or {}
    if not b.get("buildid"):
        if branch != "public" and branches:
            raise CheckError("This game is on a private Steam beta. Open Steam to check it.")
        raise CheckError("Steam has no update info for this game")
    return str(b["buildid"])


def check_update(game: dict, get_json=None) -> dict:
    """{"update": bool, "latest": build id}. Raises CheckError when it can't tell."""
    appid, local = game.get("steam_appid"), str(game.get("steam_buildid") or "")
    if not appid:
        raise CheckError("Only Steam store games can be checked. Open Steam for this one.")
    if game.get("update_source") == "steam":
        return {"update": True, "latest": ""}   # Steam already knows; nothing to ask
    latest = latest_build(appid, game.get("steam_branch") or "public", get_json)
    newer = bool(local) and local != "0" and latest != local
    checks = _load_checks()
    checks[str(appid)] = {"local": local, "latest": latest, "checked": int(time.time())}
    _save_checks(checks)
    return {"update": newer, "latest": latest}


def apply_checks(games: list[dict]) -> None:
    """Mark games whose last on-demand check found a newer build that's still not installed."""
    checks = _load_checks()
    for g in games:
        c = checks.get(str(g.get("steam_appid") or ""))
        if c and not g.get("update_available") and c.get("local") == g.get("steam_buildid") \
                and c.get("latest") and c.get("latest") != c.get("local"):
            g["update_available"] = True
            g["update_source"] = "check"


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
    try:
        apply_checks(out)
    except Exception:  # noqa: BLE001 - a bad cache file must never hide the library
        pass
    return out


def is_installed(home: Path = HOME) -> bool:
    return bool(steam_roots(home)) or any(
        os.access(os.path.join(p, "steam"), os.X_OK) for p in os.environ.get("PATH", "").split(":"))
