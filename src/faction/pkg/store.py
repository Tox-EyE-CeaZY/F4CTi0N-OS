"""Software center backend: browse, search and install Linux apps from Flathub.

The OS image is read-only, so apps come from Flathub as system-wide Flatpaks (shared by every
profile). Nothing here talks to a web API: the catalog is Flathub's own appstream data, read
with `flatpak remote-ls`, so it works offline once the remote has synced and cannot drift from
what `flatpak install` will actually find.

Installed apps are written to the same registry as every other app (type "flatpak"), so they
show up in Apps and launch through `faction-pkg run` like anything else.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from faction.common import settings

from . import catalog, installer, manifest as mf, registry, system

log = logging.getLogger(__name__)
REMOTE = "flathub"
REMOTE_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
REMOTE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
APP_ID_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_-]+){2,}$")
MAX_RESULTS = 48
TIMEOUT_S = 180

# What a TV box wants first. Names/summaries here are only a fallback for when the remote
# has not synced yet; live appstream data wins.
FEATURED: list[dict[str, str]] = [
    {"id": "tv.kodi.Kodi", "name": "Kodi", "category": "Video", "summary": "Media center for movies, shows, music and live TV"},
    {"id": "com.github.iwalton3.jellyfin-media-player", "name": "Jellyfin Media Player", "category": "Video", "summary": "Desktop client for your Jellyfin server"},
    {"id": "org.videolan.VLC", "name": "VLC", "category": "Video", "summary": "Plays almost any video or audio file"},
    {"id": "tv.plex.PlexHTPC", "name": "Plex HTPC", "category": "Video", "summary": "Plex for the living room"},
    {"id": "com.spotify.Client", "name": "Spotify", "category": "Music", "summary": "Music streaming"},
    {"id": "org.mozilla.firefox", "name": "Firefox", "category": "Web", "summary": "Web browser"},
    {"id": "com.google.Chrome", "name": "Google Chrome", "category": "Web", "summary": "Web browser with DRM streaming support"},
    {"id": "com.heroicgameslauncher.hgl", "name": "Heroic Games Launcher", "category": "Games", "summary": "Epic, GOG and Amazon games"},
    {"id": "net.lutris.Lutris", "name": "Lutris", "category": "Games", "summary": "Game manager for Windows and retro games"},
    {"id": "org.libretro.RetroArch", "name": "RetroArch", "category": "Games", "summary": "Retro game emulation front end"},
    {"id": "com.moonlight_stream.Moonlight", "name": "Moonlight", "category": "Games", "summary": "Stream games from your PC"},
]

_ICON_SIZES = ("scalable", "256x256", "512x512", "128x128", "96x96", "64x64", "48x48", "32x32")


def _flatpak_roots() -> list[Path]:
    return [Path("/var/lib/flatpak")]


def icon_for(app_id: str, remote: str = REMOTE) -> str:
    """Prefer exported artwork, then deployed files and local AppStream caches."""
    if not APP_ID_RE.fullmatch(app_id or ""):
        return ""
    if not REMOTE_RE.fullmatch(remote or ""):
        remote = REMOTE
    for root in _flatpak_roots():
        active = root / "app" / app_id / "current/active"
        for prefix in (root / "exports", active / "export", active / "files"):
            icons = prefix / "share/icons/hicolor"
            for size in _ICON_SIZES:
                ext = "svg" if size == "scalable" else "png"
                path = icons / size / "apps" / f"{app_id}.{ext}"
                if path.is_file():
                    return str(path)
        try:
            for arch in sorted((root / "appstream" / remote).iterdir()):
                for size in _ICON_SIZES[1:]:
                    path = arch / "active/icons" / size / f"{app_id}.png"
                    if path.is_file():
                        return str(path)
        except OSError:
            pass
    return ""


def _flatpak_error(context, result):
    # Preserve whole diagnostic lines. The end of stderr alone can start
    # halfway through a warning and omit the actual reason.
    output = (result.stderr or result.stdout or "").strip()
    logging.getLogger(__name__).error("%s: %s", context, output)
    lines = list(dict.fromkeys(line.strip() for line in output.splitlines() if line.strip()))
    errors = [line for line in lines if line.lower().startswith("error:")]
    detail = "\n".join(errors + [line for line in lines if line not in errors])
    if len(detail) > 8192:
        detail = detail[:4096] + "\n…\n" + detail[-4096:]
    return installer.InstallError(f"{context}: {detail or 'Flatpak did not deploy the app'}")


def ensure_remote() -> None:
    # Existing remotes don't need a network request for the .flatpakrepo file.
    if any(r["name"] == REMOTE for r in _configured_remotes()):
        return
    r = system.runner.run(["flatpak", "remote-add", system.FLATPAK_SCOPE, "--if-not-exists",
                           "--from", REMOTE, REMOTE_URL], timeout=120)
    if r.returncode:
        raise _flatpak_error("Couldn't set up Flathub", r)


def _parse_remote_ls(out: str) -> list[dict[str, str]]:
    apps = []
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or not APP_ID_RE.match(cols[0].strip()):
            continue
        apps.append({"id": cols[0].strip(), "name": cols[1].strip(),
                     "summary": cols[2].strip() if len(cols) > 2 else "",
                     "version": cols[3].strip() if len(cols) > 3 else ""})
    return apps


def _configured_remotes() -> list[dict[str, str]]:
    r = system.runner.run(["flatpak", "remotes", system.FLATPAK_SCOPE, "--columns=name,url"], timeout=60)
    out = []
    for line in (r.stdout.splitlines() if r.returncode == 0 else []):
        cols = line.split("\t")
        if cols and REMOTE_RE.match(cols[0].strip()):
            out.append({"name": cols[0].strip(), "url": cols[1].strip() if len(cols) > 1 else ""})
    return out


def flatpak_remotes() -> list[dict[str, str]]:
    return _configured_remotes() or [{"name": REMOTE, "url": REMOTE_URL}]


def remote_apps() -> list[dict[str, str]]:
    """Apps from every system remote (Flathub first); `remote` says where each one comes from."""
    seen: dict[str, dict[str, str]] = {}
    for rem in sorted(flatpak_remotes(), key=lambda x: x["name"] != REMOTE):
        r = system.runner.run(["flatpak", "remote-ls", system.FLATPAK_SCOPE, "--app",
                               "--columns=application,name,description,version", rem["name"]], timeout=TIMEOUT_S)
        for a in (_parse_remote_ls(r.stdout) if r.returncode == 0 else []):
            seen.setdefault(a["id"], dict(a, remote=rem["name"]))
    return list(seen.values())


def _installed_ids() -> set[str]:
    # Only offer Open when faction-pkg run can resolve the app. Install can
    # repair a missing registry entry without downloading the app again.
    return system.flatpak_apps().intersection(registry.load())


def _decorate(a: dict[str, str], installed: set[str]) -> dict[str, Any]:
    return {**a, "icon": icon_for(a["id"], a.get("remote", REMOTE)), "installed": a["id"] in installed}


def featured(apps: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """Curated list, filled in from live appstream data when it has synced."""
    live = {a["id"]: a for a in (apps if apps is not None else remote_apps())}
    installed = _installed_ids()
    out = []
    for f in FEATURED:
        a = live.get(f["id"])
        if apps is not None or live:
            if a is None:
                continue  # not on Flathub for this arch
        out.append(_decorate({**f, **({"name": a["name"], "summary": a["summary"] or f["summary"],
                                      "version": a.get("version", ""), "remote": a.get("remote", REMOTE)} if a else {})}, installed))
    return out


def search(query: str, apps: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    q = query.strip().lower()
    if not q:
        return featured(apps)
    pool = apps if apps is not None else remote_apps()

    def rank(a: dict[str, str]):
        name, summary, aid = a["name"].lower(), a["summary"].lower(), a["id"].lower()
        if name == q:
            return 0
        if name.startswith(q):
            return 1
        if q in name:
            return 2
        if q in aid:
            return 3
        if q in summary:
            return 4
        return None

    scored = [(r, a["name"].lower(), a) for a in pool if (r := rank(a)) is not None]
    scored.sort(key=lambda t: (t[0], t[1]))
    installed = _installed_ids()
    return [_decorate(a, installed) for _, _, a in scored[:MAX_RESULTS]]


# `flatpak install` with stdout on a pipe prints one plain line per progress update
# (app/flatpak-cli-transaction.c): "Installing 2/3…", then "Installing 2/3… ███▌  45%  1.2 MB/s  00:20".
# A single operation is just "Installing…".
_FP_LINE = re.compile(r"^(Installing|Updating)(?: (\d+)/(\d+))?(?:…|\.\.\.)(?:.*?(\d{1,3})%)?(?:\s+([\d.,]+\s?[kMGT]?B/s))?")
# Errors a retry can't fix. Anything else (dropped Wi-Fi, a stalled mirror, a server hiccup while
# another app streams video) gets another attempt; finished runtimes stay installed between tries.
_PERMANENT = re.compile(r"no space|not enough space|nothing matches|no remote refs|not found|"
                        r"unable to find|permission denied|not authorized|invalid", re.I)
INSTALL_ATTEMPTS = 3
RETRY_DELAYS_S = (5, 20)
PROGRESS_START, PROGRESS_END = 3, 94


class _FlatpakProgress:
    """Turns flatpak's plain progress lines into one overall 0-100 figure and a short message."""

    def __init__(self, progress):
        self.progress = progress
        self.last = (-1, "")

    def __call__(self, line: str) -> None:
        m = _FP_LINE.match(line.strip())
        if not m:
            return
        op, ops = int(m.group(2) or 1), max(1, int(m.group(3) or 1))
        pct = min(100, int(m.group(4) or 0))
        done = (min(op, ops) - 1 + pct / 100) / ops
        overall = PROGRESS_START + int(done * (PROGRESS_END - PROGRESS_START))
        msg = "Downloading" if ops == 1 else f"Downloading {min(op, ops)} of {ops}"
        if m.group(5):
            msg += f" · {m.group(5)}"
        if (overall, msg) != self.last:
            self.last = (overall, msg)
            self.progress(overall, msg)


def _flatpak_install(remote: str, app_id: str, name: str, progress) -> None:
    cmd = ["flatpak", "install", system.FLATPAK_SCOPE, "-y", "--noninteractive", "--app", remote, app_id]
    stream = getattr(system.runner, "stream", None)
    if stream and system.runner.which("stdbuf"):
        cmd = ["stdbuf", "-oL", *cmd]  # flatpak's stdout is block-buffered on a pipe: get lines as they're printed
    env = {**os.environ, "LC_ALL": "C.UTF-8", "FLATPAK_FANCY_OUTPUT": "0"}
    for attempt in range(1, INSTALL_ATTEMPTS + 1):
        progress(PROGRESS_START, "Installing app and runtimes…")
        if stream:
            r = stream(cmd, _FlatpakProgress(progress), timeout=3600, env=env)
        else:
            r = system.runner.run(cmd, timeout=3600)
        if r.returncode == 0 and app_id in system.flatpak_apps():
            return
        output = f"{r.stderr}\n{r.stdout}"
        if r.returncode == 0 or attempt == INSTALL_ATTEMPTS or _PERMANENT.search(output):
            raise _flatpak_error(f"Couldn't install {name}", r)
        log.warning("install %s attempt %d failed, retrying: %s", app_id, attempt, output.strip()[-2000:])
        delay = RETRY_DELAYS_S[min(attempt, len(RETRY_DELAYS_S)) - 1]
        progress(PROGRESS_START, f"Connection dropped. Retrying ({attempt + 1} of {INSTALL_ATTEMPTS})…")
        time.sleep(delay)


def install(app_id: str, progress=None, name: str = "", remote: str = "") -> dict[str, Any]:
    """Install a Flathub app system-wide and register it so it appears in Apps."""
    progress = progress or (lambda p, m: None)
    if not APP_ID_RE.fullmatch(app_id or ""):
        raise installer.InstallError("not a valid app id")
    ok, why = system.flatpak_available()
    if not ok:
        raise installer.InstallError(why)
    meta = next((f for f in FEATURED if f["id"] == app_id), None)
    name = name or (meta["name"] if meta else app_id.rsplit(".", 1)[-1])
    if remote and not REMOTE_RE.fullmatch(remote):
        raise installer.InstallError("not a valid repository name")
    try:
        if app_id not in system.flatpak_apps():
            # The curated apps have a known source. Don't wait for a full
            # remote-ls of every repository before starting Kodi's download.
            if not remote and not meta:
                remote = next((a.get("remote") for a in remote_apps() if a["id"] == app_id), "")
            remote = remote or REMOTE
            if not REMOTE_RE.fullmatch(remote):
                raise installer.InstallError("not a valid repository name")
            progress(0, "Connecting to Flathub" if remote == REMOTE else f"Connecting to {remote}")
            if remote == REMOTE:
                ensure_remote()
            _flatpak_install(remote, app_id, name, progress)
    except subprocess.TimeoutExpired as exc:
        raise installer.InstallError(f"{name}: Flatpak {exc.cmd[1]} timed out. Check the network and retry.") from exc
    progress(95, f"Adding {name} to Apps")
    old = registry.get(app_id)
    registry.put({
        "id": app_id, "name": name, "version": "flatpak", "type": "flatpak", "kind": "flathub",
        "addon_kind": "app", "entry": app_id, "flatpak_ref": app_id, "input": ["dpad"],
        "category": (meta or {}).get("category", "other").lower(), "icon": icon_for(app_id, remote or REMOTE) or None,
        "risk": "low", "official": False, "update": None,  # flatpak updates are faction-updater's job
        "source": f"flathub:{app_id}",
        **({"installed_at": old["installed_at"]} if old and old.get("installed_at") else {}),
    })
    progress(100, f"{name} installed")
    return {"id": app_id, "name": name}


# ---------------------------------------------------------------- Faction add-ons
def addons() -> list[dict[str, Any]]:
    """Faction add-ons (the add-on catalog) in the same shape as Flathub apps."""
    out = []
    for e in catalog.entries():
        out.append({"id": e["id"], "name": e["name"], "summary": e.get("summary", ""), "icon": "",
                    "installed": bool(e.get("installed_version")), "update": bool(e.get("update_available")),
                    "kind": "faction", "version": e.get("version", ""), "official": bool(e.get("official")),
                    "category": ", ".join(e.get("kinds") or [])})
    return out


# ---------------------------------------------------------------- repositories
def _indexes() -> list[str]:
    return [u for u in (settings.load().get("store.indexes") or []) if isinstance(u, str)]


def sources() -> list[dict[str, Any]]:
    """Where apps come from: Flatpak repositories and Faction add-on indexes."""
    out = [{"kind": "flatpak", "name": r["name"], "url": r["url"], "builtin": r["name"] == REMOTE}
           for r in flatpak_remotes()]
    out += [{"kind": "addons", "name": u.rsplit("/", 2)[-2] if u.count("/") > 3 else u, "url": u,
             "builtin": u == catalog.OFFICIAL_INDEX} for u in catalog.index_urls()]
    return out


def _https(url: str) -> str:
    url = (url or "").strip()
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or " " in url:
        raise installer.InstallError("a repository address must be an https:// link")
    return url


def add_source(url: str, name: str = "") -> dict[str, str]:
    """`*.flatpakrepo` → Flatpak repository; `*.json` → Faction add-on index."""
    url = _https(url)
    path = urlparse(url).path
    if path.endswith(".json"):
        cur = _indexes() or [catalog.OFFICIAL_INDEX]
        if url not in cur:
            settings.save({"store.indexes": cur + [url]})
        catalog.refresh()
        return {"kind": "addons", "url": url}
    if not path.endswith(".flatpakrepo"):
        raise installer.InstallError("use a .flatpakrepo link (Flatpak) or a .json add-on index")
    name = name or re.sub(r"[^A-Za-z0-9_.-]", "-", (urlparse(url).hostname or "repo")).strip("-.")
    if name == REMOTE or not REMOTE_RE.match(name):
        raise installer.InstallError("that repository name is reserved or invalid")
    r = system.runner.run(["flatpak", "remote-add", system.FLATPAK_SCOPE, "--if-not-exists", name, url], timeout=120)
    if r.returncode != 0:
        raise installer.InstallError(f"couldn't add the repository: {(r.stderr or r.stdout).strip()[-200:]}")
    return {"kind": "flatpak", "name": name, "url": url}


def remove_source(kind: str, key: str) -> bool:
    """key = remote name (flatpak) or index URL (addons). The built-in sources can't be removed."""
    if kind == "flatpak":
        if key == REMOTE or not REMOTE_RE.match(key):
            raise installer.InstallError("Flathub can't be removed")
        r = system.runner.run(["flatpak", "remote-delete", system.FLATPAK_SCOPE, "--force", key], timeout=120)
        if r.returncode != 0:
            raise installer.InstallError(f"couldn't remove it: {(r.stderr or r.stdout).strip()[-200:]}")
        return True
    if kind == "addons":
        if key == catalog.OFFICIAL_INDEX:
            raise installer.InstallError("the official add-on list can't be removed")
        settings.save({"store.indexes": [u for u in (_indexes() or [catalog.OFFICIAL_INDEX]) if u != key]})
        catalog.refresh()
        return True
    raise installer.InstallError("unknown repository type")
