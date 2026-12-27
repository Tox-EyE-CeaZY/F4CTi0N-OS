"""QObjects exposed to QML. Each talks to its daemon over D-Bus (faction_shell.bus)."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot, Property, QProcess, QTimer, QCoreApplication

from . import mock

log = logging.getLogger("faction.shell")

try:
    from faction.common import paths, settings as settings_store
except ImportError:  # pragma: no cover - src/ not on path
    paths = settings_store = None


def _prop(typ, attr, sig):
    return Property(typ, lambda s: getattr(s, attr), notify=sig)


def _run(argv: list[str]) -> bool:
    return bool(_start(argv))




def _start(argv: list[str]) -> int:
    """Start detached; returns the pid (0 = not started)."""
    exe = shutil.which(argv[0])
    if not exe:
        return 0
    ok, pid = QProcess.startDetached(exe, argv[1:])
    return (pid or -1) if ok else 0


def _short(err: str) -> str:
    """D-Bus errors read 'org.freedesktop.DBus.Error.X: detail'; people need only the detail."""
    err = (err or "").strip()
    if ": " in err and err.split(": ", 1)[0].count(".") >= 2:
        err = err.split(": ", 1)[1] or err
    return err[:120]


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:   # a detached child that exited can linger as a zombie until reaped
        return Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1][0] != "Z"
    except (OSError, IndexError):
        return True


WAYDROID_LAUNCH = "/usr/libexec/faction/waydroid-launch"
WAYDROID_CFG = Path("/var/lib/waydroid/waydroid.cfg")


def android_initialized(cfg: Path = WAYDROID_CFG) -> bool:
    """`waydroid init` has run (images downloaded). The cfg is world-readable."""
    try:
        return cfg.stat().st_size > 0
    except OSError:
        return False


WAYDROID_FLAVOR = Path("/var/lib/waydroid/faction-flavor")
# Written by waydroid-setup while Android runs: its launcher package, and the app it shows now.
ANDROID_HOME_PKG = Path("/var/lib/waydroid/faction-android-home")
ANDROID_TOP_PKG = Path("/var/lib/waydroid/faction-android-top")


def android_in_app(home_file: Path = ANDROID_HOME_PKG, top_file: Path = ANDROID_TOP_PKG) -> bool:
    """Android shows one of its apps, not its home screen. False when unknown, so Home never
    gets stuck inside Android."""
    try:
        home, top = home_file.read_text().strip(), top_file.read_text().strip()
    except OSError:
        return False
    return bool(home and top) and top != home


# Android apps as their own tiles in Apps (so Android's own home screen is never needed).
# android-apps.json: written by /usr/libexec/faction/android-apps while Android runs (includes
# TV-only apps). Waydroid's own desktop files: phone apps, kept current as apps come and go.
ANDROID_APPS_TOOL = "/usr/libexec/faction/android-apps"
ANDROID_RECS_TOOL = "/usr/libexec/faction/android-recs"     # Watch Next / app rows (androidrecs.py)
_XDG_STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
_XDG_DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
ANDROID_APPS_FILE = _XDG_STATE / "faction" / "android-apps.json"
ANDROID_DESKTOP_DIR = _XDG_DATA / "applications"
ANDROID_ICONS_DIR = _XDG_DATA / "waydroid" / "data" / "icons"
ANDROID_TILE = "android:"
# Parts of Android that have a launcher entry but aren't apps to open from a TV menu.
ANDROID_HIDDEN = {"com.google.android.tv.remote.service", "com.google.android.gms",
                  "com.google.android.tvlauncher", "com.google.android.apps.tv.launcherx"}


def _desktop_entry(f: Path) -> dict:
    """[Desktop Entry] keys of a Waydroid desktop file (plain key=value lines)."""
    out, group = {}, ""
    try:
        for line in f.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("["):
                group = line
            elif group == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return out


def android_apps(listing: Path = ANDROID_APPS_FILE, desktop_dir: Path = ANDROID_DESKTOP_DIR,
                 icons: Path = ANDROID_ICONS_DIR, skip: frozenset | set = frozenset()) -> list[dict]:
    """Apps tiles for this profile's Android apps, sorted by name. skip: packages that are already
    tiles (installed as F4CTi0N packages)."""
    found: dict[str, str] = {}
    banners: dict[str, str] = {}     # Android TV's own wide tile for the app (from its APK)
    try:
        for a in json.loads(listing.read_text()):
            if isinstance(a, dict) and a.get("package"):
                found[a["package"]] = a.get("name") or a["package"]
                if isinstance(a.get("banner"), str) and a["banner"].startswith("/"):
                    banners[a["package"]] = a["banner"]
    except (OSError, ValueError, TypeError):
        pass
    try:
        desktop = sorted(desktop_dir.glob("waydroid.*.desktop"))
    except OSError:
        desktop = []
    for f in desktop:
        pkg = f.name[len("waydroid."):-len(".desktop")]
        e = _desktop_entry(f)
        if pkg in found or e.get("NoDisplay", "").lower() == "true":
            continue
        if pkg in ANDROID_HIDDEN or pkg.startswith(("com.android.", "org.lineageos.")):   # Android's own parts
            continue
        found[pkg] = e.get("Name") or pkg
    out = []
    for pkg, name in found.items():
        if pkg in skip:
            continue
        icon = icons / f"{pkg}.png"
        banner = banners.get(pkg, "")
        out.append({"id": ANDROID_TILE + pkg, "name": name,
                    "icon": str(icon) if icon.is_file() else "android",
                    "banner": banner if banner and Path(banner).is_file() else "", "color": mock.color_for(pkg), "type": "android", "kind": "android",
                    "version": "", "builtin": False, "android": True,
                    "action": {"type": "android", "package": pkg}})
    return sorted(out, key=lambda a: a["name"].lower())


ANDROID_NAMES = {"tv": "Android TV", "tablet": "Tablet Android"}
# Shown before the third-party Android TV image is ever downloaded (docs/ANDROID.md).
ANDROID_TV_NOTICE = ("Android TV is built by an independent developer, not by F4CTi0N or Google, "
                     "and its files can't be verified. If you sign in to Google, use a spare account. "
                     "Streaming apps play at up to about 720p, and some, like Netflix, may not work.")


def android_flavor(cfg: Path = WAYDROID_CFG, mark: Path = WAYDROID_FLAVOR) -> str:
    """Installed Android flavor: "tv", "tablet", or "" before setup. Before flavors existed the
    stock (tablet) image was the only one, so an install with no mark is "tablet"."""
    if not android_initialized(cfg):
        return ""
    try:
        name = mark.read_text().strip()
    except OSError:
        return "tablet"
    return name if name in ANDROID_NAMES else "tablet"


def android_failure(stderr: str) -> str:
    """One line for the toast from `systemctl start faction-waydroid.service`."""
    e = (stderr or "").lower()
    if "access denied" in e or "interactive authentication" in e:
        return "This profile isn't allowed to set up Android"
    if "timeout" in e or "timed out" in e:
        return "The download took too long. Check the network and try again"
    return "Setup failed. Check the network and try again (journalctl -u faction-waydroid)"


class Launches:
    """Ignore repeat presses while an app is still starting. Old hardware takes 10-20 s to show
    Chromium; every extra press used to start another copy and slowed the TV to a crawl."""
    STARTING_S = 25.0

    def __init__(self, clock=time.monotonic, alive=_alive):
        self._clock, self._alive, self._started = clock, alive, {}

    def busy(self, key: str) -> bool:
        pid, at = self._started.get(key, (0, -1e9))
        if self._clock() - at < self.STARTING_S and (pid == -1 or self._alive(pid)):
            return True
        self._started.pop(key, None)
        return False

    def started(self, key: str, pid: int) -> None:
        self._started[key] = (pid, self._clock())


# --------------------------------------------------------------------------- Settings
class Settings(QObject):
    valuesChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._values = settings_store.load() if settings_store else {}

    values = _prop("QVariantMap", "_values", valuesChanged)

    @Slot(str, "QVariant")
    def set(self, key, value):
        self._values[key] = value
        self.valuesChanged.emit()
        if settings_store:
            try:
                settings_store.save({key: value})
            except OSError as e:
                log.warning("settings save failed: %s", e)
        if key.startswith("sound."):   # leveling/EQ apply live (src/faction/sound)
            _start(["faction-sound", "apply"])

    @Slot(str, result="QVariant")
    def get(self, key):
        return self._values.get(key)


# --------------------------------------------------------------------------- Apps
BUILTINS = [
    {"id": "faction.browser", "name": "Browser", "icon": "chromium", "color": "#2a3140",
     "action": {"type": "builtin", "id": "browser"}},
    {"id": "faction.youtube", "name": "YouTube", "icon": "youtube", "color": "#ffffff",
     "action": {"type": "builtin", "id": "youtube"}},
    {"id": "faction.paramount", "name": "Paramount+", "icon": "play", "color": "#0064ff",
     "action": {"type": "builtin", "id": "paramount"}},
    {"id": "faction.pluto", "name": "Pluto TV", "icon": "livetv", "color": "#ffd800",
     "action": {"type": "navigate", "page": "livetv"}},
    {"id": "faction.store", "name": "Store", "icon": "store", "color": "#1d3b53",
     "action": {"type": "navigate", "page": "store"}},
    {"id": "faction.media", "name": "Media", "icon": "media", "color": "#25c7a8",
     "action": {"type": "navigate", "page": "media"}},
    {"id": "faction.jellyfin", "name": "Jellyfin", "icon": "jellyfin", "color": "#14273d",
     "action": {"type": "builtin", "id": "jellyfin"}},
    {"id": "faction.steam", "name": "Steam", "icon": "steam", "color": "#1b2838", "tier": "full",
     "action": {"type": "builtin", "id": "steam"}},
    {"id": "faction.android", "name": "Android Apps", "icon": "android", "color": "#1f2a24", "tier": "full",
     "action": {"type": "builtin", "id": "waydroid"}},
    {"id": "faction.settings", "name": "Settings", "icon": "settings", "color": "#6b7280",
     "action": {"type": "navigate", "page": "settings"}},
]
DEFAULT_PINS = ["faction.youtube", "faction.pluto", "faction.browser", "faction.media", "faction.jellyfin", "faction.steam"]


class Apps(QObject):
    appsChanged = Signal()
    pinsChanged = Signal()

    def __init__(self, bus, tier, pins_file: Path | None, parent=None):
        super().__init__(parent)
        self.bus, self.tier = bus, tier
        self.pins_file = pins_file
        self._unavailable = False
        self._installed: list[dict] = []
        self._apps: list[dict] = []
        self._pins: list[str] = self._load_pins()
        self._installs: dict[str, dict] = {}   # job id (or "failed:<id>") -> installing card
        self._install_progress: dict[str, dict] = {}  # same key -> {percent, message}
        self._jobs_pending = False
        self._other_jobs: set[str] = set()     # updates/removals: no card, don't ask about them again
        self.retry_install = None              # set by Shell: Store.install(item)
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(self._availability)
        self._android: list[dict] = []
        self._android_watch = None
        if tier == "full" and not getattr(bus, "mock_enabled", False):
            self._watch_android()
        self._rebuild()

    unavailable = _prop(bool, "_unavailable", appsChanged)
    apps = _prop("QVariantList", "_apps", appsChanged)
    pins = _prop("QVariantList", "_pins", pinsChanged)
    installsChanged = Signal()
    installProgressChanged = Signal()

    @Property("QVariantList", notify=installsChanged)
    def installs(self):
        """Cards for apps being installed (or that just failed), shown at the end of Apps.
        Progress is separate (installProgress) so the grid isn't rebuilt on every update."""
        return list(self._installs.values())

    @Property("QVariantMap", notify=installProgressChanged)
    def installProgress(self):
        return dict(self._install_progress)

    def _availability(self, comp, up):
        if comp != "Packages":
            return
        if up:
            self.refresh()
            self.sync_jobs()
            return
        # The package service went away mid-install: its jobs are gone with it.
        for key, card in list(self._installs.items()):
            if not card.get("failed"):
                self._fail(key, "The install was interrupted.")

    def sync_jobs(self, asking: str = ""):
        """Ask the package service what it's installing (after a shell restart, or a job we
        haven't seen yet). Keeps progress visible whichever screen started the install."""
        if self._jobs_pending:
            return
        self._jobs_pending = True

        def done(res, err):
            self._jobs_pending = False
            if not isinstance(res, list):
                return
            added = False
            listed = set()
            for j in res:
                job = j.get("job")
                if not job or j.get("kind") != "install":
                    continue
                listed.add(job)
                if job not in self._installs:
                    self._installs.pop("failed:" + j.get("id", ""), None)
                    self._installs[job] = _install_card(job, j)
                    added = True
                self._install_progress[job] = _install_step(j.get("percent"), j.get("message"))
            if asking and asking not in listed:
                self._other_jobs.add(asking)
            if added:
                self.installsChanged.emit()
            self.installProgressChanged.emit()
        self.bus.call_json("Packages", "Jobs", cb=done, default=None)

    def _fail(self, key, reason):
        card = self._installs.pop(key, None)
        self._install_progress.pop(key, None)
        if card is None:
            return
        card = dict(card, key="failed:" + card["id"], failed=True, message=reason or "Installation failed")
        self._installs[card["key"]] = card
        self.installsChanged.emit()
        self.installProgressChanged.emit()

    @Slot("QVariant")
    def installAction(self, item):
        """Select on an installing card: retry a failed Store install, else say what's happening."""
        item = dict(item or {})
        if item.get("failed"):
            self._installs.pop("failed:" + item.get("id", ""), None)
            self.installsChanged.emit()
            if item.get("store") and self.retry_install:
                self.retry_install({"id": item["id"], "name": item.get("name", "")})

    @Slot()
    def devDemoInstalls(self):
        """--page installing (dev/screenshots): one install downloading, one that failed."""
        self._installs["demo"] = _install_card("demo", {"id": "org.videolan.VLC", "name": "VLC", "store": True})
        self._install_progress["demo"] = _install_step(46, "Downloading 2 of 3 · 2.4 MB/s")
        failed = _install_card("failed:tv.plex.PlexHTPC", {"id": "tv.plex.PlexHTPC", "name": "Plex HTPC", "store": True})
        self._installs[failed["key"]] = dict(failed, failed=True, message="Timeout was reached")
        self.installsChanged.emit()
        self.installProgressChanged.emit()

    @Slot("QVariant")
    def dismissInstall(self, item):
        if self._installs.pop("failed:" + (item or {}).get("id", ""), None) is not None:
            self.installsChanged.emit()

    def _load_pins(self):
        try:
            data = json.loads(self.pins_file.read_text())
            return [p for p in data.get("pins", []) if isinstance(p, str)]
        except (OSError, ValueError, AttributeError):
            return list(DEFAULT_PINS)

    def _save_pins(self):
        if not self.pins_file:
            return
        try:
            self.pins_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.pins_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"pins": self._pins}, indent=2))
            tmp.replace(self.pins_file)
        except OSError as e:
            log.warning("pins save failed: %s", e)

    @Slot()
    def refresh(self):
        def done(res, err):
            self._unavailable = bool(err) or not isinstance(res, list)
            if self._unavailable:
                self.appsChanged.emit()
            else:
                self._installed = res
                self._rebuild()
        self.bus.call_json("Packages", "List", cb=done, default=[])

    def _watch_android(self):
        """Rebuild when this profile's Android app list changes (Android running, or apps
        installed/removed in it). Directory watches: the list is replaced by rename."""
        from PySide6.QtCore import QFileSystemWatcher
        dirs = [ANDROID_APPS_FILE.parent, ANDROID_DESKTOP_DIR]
        for d in dirs:
            try:
                d.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        # Icons: Android rewrites them on every start, possibly after the list was read.
        watch = [str(d) for d in dirs + [ANDROID_ICONS_DIR] if d.is_dir()]
        self._android_watch = QFileSystemWatcher(watch, self)
        self._android_timer = QTimer(self, singleShot=True, interval=1000)   # one rebuild per burst
        self._android_timer.timeout.connect(self._android_changed)
        self._android_watch.directoryChanged.connect(lambda _d: self._android_timer.start())

    def _android_tiles(self) -> list[dict]:
        if self.tier != "full" or self._android_watch is None or not android_initialized():
            return []
        skip = {a.get("android_package") for a in self._installed if a.get("android_package")}
        return android_apps(skip=skip)

    def _android_changed(self):
        tiles = self._android_tiles()
        if tiles != self._android:
            self._rebuild()

    def _rebuild(self):
        apps = [dict(b, builtin=True) for b in BUILTINS if b.get("tier", self.tier) == self.tier]
        for a in self._installed:
            apps.append({"id": a["id"], "name": a.get("name", a["id"]), "icon": a.get("icon", ""),
                         "banner": a.get("banner", ""), "color": mock.color_for(a["id"]),
                         "type": a.get("type", ""), "kind": a.get("kind", ""), "version": a.get("version", ""), "builtin": False,
                         "action": {"type": "app", "id": a["id"]}})
        self._android = self._android_tiles()
        apps.extend(self._android)
        self._apps = apps
        self.appsChanged.emit()
        self.pinsChanged.emit()

    def pinned_items(self):
        by_id = {a["id"]: a for a in self._apps}
        return [by_id[p] for p in self._pins if p in by_id]

    @Slot(str)
    def pin(self, app_id):
        if app_id not in self._pins:
            self._pins.append(app_id)
            self._save_pins()
            self.pinsChanged.emit()

    @Slot(str)
    def unpin(self, app_id):
        if app_id in self._pins:
            self._pins.remove(app_id)
            self._save_pins()
            self.pinsChanged.emit()

    @Slot(str, int)
    def movePin(self, app_id, delta):
        if app_id in self._pins:
            i = self._pins.index(app_id)
            j = max(0, min(len(self._pins) - 1, i + delta))
            self._pins.insert(j, self._pins.pop(i))
            self._save_pins()
            self.pinsChanged.emit()

    @Slot(str, result=bool)
    def isPinned(self, app_id):
        return app_id in self._pins

    @Slot(str)
    def remove(self, app_id):
        self.unpin(app_id)
        self.bus.call("Packages", "Remove", app_id)

    def _on_signal(self, comp, member, args):
        if comp != "Packages":
            return
        if member == "AppsChanged":
            self.refresh()
        elif member == "JobProgress" and args:
            if args[0] not in self._installs:
                if args[0] not in self._other_jobs:
                    self.sync_jobs(args[0])  # an install we haven't seen: learn its name and app
                return
            self._install_progress[args[0]] = _install_step(args[1], args[2])
            self.installProgressChanged.emit()
        elif member == "JobFinished" and args and args[0] in self._installs:
            msg = args[2] if len(args) > 2 else ""
            # A JSON answer means the install prompt is asking something (pick one, confirm risks):
            # that's not a failure, and the prompt carries on from there.
            if args[1] or (msg or "").lstrip().startswith("{"):
                self._installs.pop(args[0], None)
                self._install_progress.pop(args[0], None)
                self.installsChanged.emit()
                self.installProgressChanged.emit()
            else:
                self._fail(args[0], _install_reason(msg))


def prompt_risk(level) -> str:
    """The package service's risk (low|medium|high) as the install prompt's (safe|caution|unsafe)."""
    level = level if isinstance(level, str) else ""
    return {"low": "safe", "medium": "caution", "high": "unsafe"}.get(
        level, level if level in ("safe", "caution", "unsafe") else "caution")


def _json_obj(msg) -> dict | None:
    if isinstance(msg, str) and msg.lstrip().startswith("{"):
        try:
            d = json.loads(msg)
            return d if isinstance(d, dict) else None
        except ValueError:
            return None
    return None


def _install_card(key: str, j: dict) -> dict:
    return {"key": key, "id": j.get("id", ""), "name": j.get("name") or "App", "icon": j.get("icon") or "",
            "color": mock.color_for(j.get("id") or j.get("name") or "app"),
            "store": bool(j.get("store")), "installing": True, "failed": False, "message": ""}


def _install_step(percent, message) -> dict:
    return {"percent": max(0, min(100, int(percent or 0))), "message": message or ""}


def _install_reason(msg: str) -> str:
    """One readable line from an install error: flatpak's own "error: …" line when there is one."""
    msg = (msg or "").strip()
    m = re.search(r"error:\s*(.+)", msg, re.I)
    if m:
        return m.group(1).strip()[:120]
    first = _short(msg.splitlines()[0]) if msg else ""
    if first.startswith("Couldn't install") and ": " in first:
        first = first.split(": ", 1)[1]
    return first[:120] or "Installation failed"


# --------------------------------------------------------------------------- Live TV (Pluto)
class LiveTv(QObject):
    """Pluto TV guide for LiveGuide.qml. Channels carry their programs; times are Unix seconds."""
    guideChanged = Signal()
    loadingChanged = Signal()
    toast = Signal(str, str, str)
    WEB_URL = "https://pluto.tv/live-tv"

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self._channels, self._categories = [], []
        self._error, self._loading, self._fetched = "", False, 0.0
        self._loaded_at = -1e9

    channels = _prop("QVariantList", "_channels", guideChanged)
    categories = _prop("QVariantList", "_categories", guideChanged)
    error = _prop(str, "_error", guideChanged)
    loading = _prop(bool, "_loading", loadingChanged)
    fetched = Property(float, lambda s: s._fetched, notify=guideChanged)

    @Slot()
    def open(self):
        """Guide shown: load it, or refresh a copy older than 5 minutes (shows drift past 'now')."""
        if not self._channels or time.monotonic() - self._loaded_at > 300:
            self.refresh(False)

    @Slot(bool)
    def refresh(self, force=False):
        if self._loading:
            return
        self._loading = True
        self.loadingChanged.emit()
        self.shell.providers.livetv_guide(self._got, force=bool(force))

    def _got(self, data):
        self._loading = False
        self.loadingChanged.emit()
        data = data or {}
        if data.get("channels") or not self._channels:
            self._channels = data.get("channels") or []
            self._categories = data.get("categories") or []
            self._fetched = float(data.get("fetched") or 0)
            self._loaded_at = time.monotonic()
        self._error = data.get("error") or ""
        self.guideChanged.emit()
        self.shell.refreshLiveRow()

    @Slot(str, "QVariantList")
    def watch(self, channel_id, channel_ids=None):
        """Play a channel; channel_ids (the guide's current list) is what CH+/CH- step through."""
        name = next((c["name"] for c in self._channels if c.get("id") == channel_id), "Pluto TV")
        key = "livetv"
        if self.shell._opening(key, name):
            return
        if self.shell._mock:
            self.toast.emit("Mock", f"Would play {name}", "tv")
            return
        ids = [str(i) for i in (channel_ids or []) if i] or [c["id"] for c in self._channels] or [channel_id]

        def done(res):
            if isinstance(res, list):
                self.shell.runPlayer(key, name, res)
            else:
                self.toast.emit("Can't play", res or "Pluto TV didn't answer", "warning")
        self.shell.providers.livetv_argv(channel_id, ids, done)

    @Slot()
    def openWeb(self):
        """Pluto's own web player in the TV browser (fallback when a stream won't play in mpv)."""
        self.shell._builtin("pluto-web", {"name": "Pluto TV"})


# --------------------------------------------------------------------------- Media
class Media(QObject):
    volumesChanged = Signal()
    itemsChanged = Signal()
    filterChanged = Signal()
    toast = Signal(str, str, str)
    problem = Signal(str, str)            # title, body: USB drive failed to mount / opened read-only

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._problems = set()
        self._volumes, self._items, self._recent = [], [], []
        self._kind, self._volume = "all", ""
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(lambda c, up: c == "Media" and up and self.refresh())

    volumes = _prop("QVariantList", "_volumes", volumesChanged)
    items = _prop("QVariantList", "_items", itemsChanged)
    recent = _prop("QVariantList", "_recent", itemsChanged)
    kind = _prop(str, "_kind", filterChanged)
    volume = _prop(str, "_volume", filterChanged)

    @Slot()
    def refresh(self):
        self.bus.call_json("Media", "ListVolumes", cb=self._got_volumes, default=[])
        self.query(self._kind, self._volume)
        self.bus.call_json("Media", "Query", "all", "", 0, 16, cb=self._got_recent, default=[])

    def _got_volumes(self, res, err):
        self._volumes = res or []
        self.volumesChanged.emit()

    def _got_recent(self, res, err):
        self._recent = sorted(res or [], key=lambda i: -(i.get("mtime") or 0))
        self.itemsChanged.emit()

    @Slot(str, str)
    def query(self, kind, volume_id):
        self._kind, self._volume = kind or "all", volume_id or ""
        self.filterChanged.emit()

        def done(res, err):
            self._items = res or []
            self.itemsChanged.emit()
        self.bus.call_json("Media", "Query", self._kind, self._volume, 0, 500, cb=done, default=[])

    @Slot(str)
    def eject(self, volume_id):
        def done(ok, err):
            self.toast.emit("Safe to remove" if ok else "Couldn't eject", err or "", "usb")
            self.refresh()
        self.bus.call("Media", "Eject", volume_id, cb=done)

    @staticmethod
    def player_argv(path: str, ipc: str = "", input_conf: str = "") -> list[str]:
        """Full-screen mpv for videos (music plays in Faction's own player). input_conf: Player's
        video bindings (include the volume-key ignores); else the shipped volume-only conf."""
        argv = ["mpv", "--fs", "--force-window=yes", "--input-default-bindings=yes", "--title=F4CTi0N Player"]
        if ipc:
            argv.append(f"--input-ipc-server={ipc}")
        conf = input_conf or (paths.MPV_INPUT_CONF if paths else None)
        if conf and (input_conf or conf.is_file()):
            argv.append(f"--input-conf={conf}")   # volume buttons: system volume only (shell Volume)
        return argv + ["--", path]

    def audio_queue(self, item) -> tuple[list, int]:
        """Songs to play after this one: the list it was picked from (Media page, else Home's row)."""
        path = item.get("path")
        for src in (self._items, self._recent):
            songs = [i for i in src if i.get("kind") == "audio"]
            idx = next((n for n, i in enumerate(songs) if i.get("path") == path), -1)
            if idx >= 0:
                return songs, idx
        return [item], 0

    def _on_signal(self, comp, member, args):
        if comp == "Downloads" and member == "DownloadSorted":
            self.toast.emit("Download saved", f"{Path(args[1]).name} → {args[2]}", "download")
            return
        if comp != "Media":
            return
        if member == "VolumeAdded":
            try:
                vol = json.loads(args[0])
            except (ValueError, IndexError):
                vol = {}
            self.toast.emit("USB drive connected", f"{vol.get('label', 'Drive')} — finding media…", "usb")
            self.refresh()
        elif member == "VolumeProblem":
            try:
                p = json.loads(args[0])
            except (ValueError, IndexError, TypeError):
                return
            key = (p.get("volume_id", ""), p.get("kind", ""))
            if key in self._problems:
                return
            self._problems.add(key)
            self.problem.emit(p.get("title") or "Drive problem", p.get("body") or "")
            self.refresh()
        elif member == "VolumeRemoved":
            if args:
                self._problems = {k for k in self._problems if k[0] != args[0]}
            self.refresh()
        elif member == "ScanFinished":
            try:
                c = json.loads(args[1])
                total = sum(int(v) for v in c.values())
                if total:
                    self.toast.emit("Media found", ", ".join(f"{v} {k}" for k, v in c.items() if v), "media")
            except (ValueError, IndexError, TypeError):
                pass
            self.refresh()
        elif member == "DownloadSorted":
            self.toast.emit("Download saved", f"{Path(args[1]).name} → {args[2]}", "download")


# --------------------------------------------------------------------------- Devices / pairing / learn
def build_remap_rows(catalog, bindings, app_actions=()):
    """Catalog [{action,label}] + Bindings {keys,scancodes,hold,learned:{keys,scancodes,hold}} ->
    [{action,label,buttons:str,system:bool}]. Learned bindings override the profile; null/none unbinds."""
    cur: dict = {}
    for sec in ("keys", "scancodes"):
        merged = dict(bindings.get(sec) or {})
        merged.update((bindings.get("learned") or {}).get(sec) or {})
        for code, act in merged.items():
            if act:
                cur.setdefault(act, []).append(("scan " if sec == "scancodes" else "") + _pretty_code(code))
    hold = dict(bindings.get("hold") or {})
    hold.update((bindings.get("learned") or {}).get("hold") or {})
    labels = {c.get("action"): c.get("label") for c in catalog}
    for src, h in hold.items():
        act = h.get("action") if isinstance(h, dict) else h
        if act:   # an action-keyed rule ("play_pause": ...) holds whatever button does that action
            cur.setdefault(act, []).append("hold " + (labels.get(src) or _pretty_code(src)))
    rows = []
    for c in list(catalog) + list(app_actions):
        a = c.get("action")
        if not a:
            continue
        rows.append({"action": a, "label": c.get("label", a), "buttons": ", ".join(cur.get(a, [])),
                     "system": a in ("mode_switch", "switch:tv", "switch:steam", "switch:desktop", "quick_menu",
                                     "mouse_mode")})
    return rows


_PAD = {"BTN_SOUTH": "A", "BTN_EAST": "B", "BTN_WEST": "X", "BTN_NORTH": "Y", "BTN_TL": "LB", "BTN_TR": "RB",
        "BTN_MODE": "Guide", "BTN_START": "Menu", "BTN_SELECT": "View", "BTN_THUMBL": "Left stick click",
        "BTN_THUMBR": "Right stick click"}


def mouse_toast(on: bool, hint: str) -> tuple[str, str, str]:
    """(title, body, icon) for the mouse-mode toast. hint: "hold Play/Pause" from inputd, or ""."""
    how = (hint[:1].upper() + hint[1:]) if hint else ""
    if on:
        body = "Move with the touchpad, arrows or stick. OK clicks. " + (
            f"{how} to turn it off." if how else "Turn it off in the quick menu.")
        return "Mouse mode on", body, "mouse"
    return "Mouse mode off", (f"{how} to turn it back on." if how else ""), "mouse"


def parse_learned_code(code: str) -> tuple[str, bool]:
    """Learned reports a long-press binding as "hold:<code>"."""
    code = str(code or "")
    return (code[5:], True) if code.startswith("hold:") else (code, False)


# Setup sweep ("Set up all buttons"): the functions a remote is walked through, in this order.
SWEEP_ORDER = ("up", "down", "left", "right", "select", "back", "home", "menu", "play_pause",
               "vol_up", "vol_down", "mute", "next", "prev", "search", "keyboard", "power",
               "mode_switch", "quick_menu", "mouse_mode")


def sweep_steps(rows) -> list:
    """Remap rows -> [{action,label}] for the sweep, in SWEEP_ORDER, skipping what isn't offered."""
    by = {r.get("action"): r for r in rows or []}
    return [{"action": a, "label": by[a].get("label", a)} for a in SWEEP_ORDER if a in by]


def _pretty_code(code: str) -> str:
    if code in _PAD:
        return _PAD[code]
    c = str(code)
    for pre in ("BTN_", "KEY_"):
        if c.startswith(pre):
            c = c[len(pre):]
    return c.replace("_", " ").title() if c.isupper() else c


class Devices(QObject):
    devicesChanged = Signal()
    pairingChanged = Signal()
    learnChanged = Signal()
    overlayRequested = Signal(str)        # reason: boot|lost|user
    overlayDismissed = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._devices, self._pairing = [], {"state": "idle", "candidates": []}
        self._learn = {"active": False, "action": "", "device": "", "code": ""}
        self._passkey = {}
        self._remap = {"device": "", "rows": []}
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(lambda c, up: up and c in ("Input", "Pairing") and self.refresh())

    passkeyChanged = Signal()
    remapChanged = Signal()
    unbound = Signal(str, str, str)       # device_id, code, device name
    learned = Signal(str, str, str, bool)  # action, device_id, code, hold (long press)
    learnSkipped = Signal(str, str, str)   # action, device_id, code (setup sweep)
    devices = _prop("QVariantList", "_devices", devicesChanged)
    passkey = _prop("QVariantMap", "_passkey", passkeyChanged)
    pairing = _prop("QVariantMap", "_pairing", pairingChanged)
    learn = _prop("QVariantMap", "_learn", learnChanged)
    remap = _prop("QVariantMap", "_remap", remapChanged)

    # --- mouse mode (org.faction.Input SetMouseMode / MouseModeChanged): any app, any screen ---
    mouseModeChanged = Signal()
    mouseMode = Property(bool, lambda s: getattr(s, "_mouse", False), notify=mouseModeChanged)

    @Slot()
    def toggleMouseMode(self):
        self.bus.call("Input", "ToggleMouseMode")

    @Slot(bool)
    def setMouseMode(self, on):
        self.bus.call("Input", "SetMouseMode", bool(on))

    def _mouse_changed(self, on, source, hint):
        self._mouse = bool(on)
        self.mouseModeChanged.emit()
        if source != "auto":
            self.toast.emit(*mouse_toast(self._mouse, hint))

    # --- button remap (org.faction.Input ListActions / Bindings / StartLearn) ---
    @Slot(str)
    def loadRemap(self, device_id):
        """Build {device, name, rows:[{action,label,buttons}]} for the remap screen."""
        # same device (refresh after a button was learned): keep the rows on screen until the new
        # ones arrive, so the list doesn't empty out and lose its place
        rows = self._remap.get("rows", []) if self._remap.get("device") == device_id else []
        st = {"device": device_id, "name": self._name_of(device_id), "rows": rows, "loading": True}
        self._remap = st
        self.remapChanged.emit()
        box = {}

        def have():
            if "cat" in box and "bind" in box:
                rows = build_remap_rows(box["cat"], box["bind"], self._app_actions())
                self._remap = {"device": device_id, "name": st["name"], "loading": False,
                               "rows": rows, "sweep": sweep_steps(rows)}
                self.remapChanged.emit()
        self.bus.call_json("Input", "ListActions", cb=lambda r, e: (box.update(cat=r or []), have()), default=[])
        self.bus.call_json("Input", "Bindings", device_id, cb=lambda r, e: (box.update(bind=r or {}), have()), default={})

    def _app_actions(self):
        return getattr(self, "app_actions", [])

    def _name_of(self, device_id):
        for d in self._devices:
            if d.get("id") == device_id:
                return d.get("name", device_id)
        return device_id

    @Slot(str)
    def unbindNext(self, device_id):
        """The next button pressed on this device is set to do nothing."""
        self.startLearn("none", device_id)

    @Slot()
    def refresh(self):
        self.bus.call_json("Input", "ListDevices", cb=self._got_devices, default=[])
        self.bus.call_json("Pairing", "State", cb=self._got_state, default=None)
        self._send_screen_size()

    def _send_screen_size(self):
        """inputd tracks the cursor for edge scrolling in mouse mode; under gamescope our screen
        is the size apps get, which is what the cursor is clamped to."""
        try:
            from PySide6.QtGui import QGuiApplication
            size = QGuiApplication.primaryScreen().size()
            w, h = size.width(), size.height()
        except Exception:
            return
        if w > 0 and h > 0:
            self.bus.call("Input", "SetScreenSize", int(w), int(h))

    def _got_devices(self, res, err):
        self._devices = res or []
        self.devicesChanged.emit()

    def _got_state(self, res, err):
        if isinstance(res, dict):
            prev = self._pairing.get("state")
            self._pairing = res
            self.pairingChanged.emit()
            st = res.get("state")
            if st == "seeking" and prev != "seeking" and res.get("reason") in ("boot", "lost"):
                self.overlayRequested.emit(res["reason"])

    @Slot(str)
    def startSeeking(self, reason="user"):
        self.bus.call("Pairing", "StartSeeking", reason or "user")

    @Slot()
    def stopSeeking(self):
        self.bus.call("Pairing", "StopSeeking")

    @Slot(str)
    def pair(self, address):
        self.bus.call("Pairing", "Pair", address)

    @Slot(str)
    def forget(self, address):
        self.bus.call("Pairing", "Forget", address, cb=lambda r, e: self.refresh())

    @Slot(str, str)
    def startLearn(self, action, device_id):
        self._learn = {"active": True, "action": action, "device": device_id, "code": "", "hold": False}
        self.learnChanged.emit()
        self.bus.call("Input", "StartLearn", action, device_id or "")

    @Slot(str, str, "QVariantList")
    def startSweepLearn(self, action, device_id, skip_codes):
        """One step of "Set up all buttons": like startLearn, but a tap on a button set earlier in
        the sweep skips this function (LearnSkipped) instead of moving that button."""
        self._learn = {"active": True, "action": action, "device": device_id, "code": "", "hold": False}
        self.learnChanged.emit()
        self.bus.call("Input", "StartLearnSkipping", action, device_id or "",
                      json.dumps([str(c) for c in (skip_codes or [])]))

    @Slot()
    def cancelLearn(self):
        self._learn = {"active": False, "action": "", "device": "", "code": "", "hold": False}
        self.learnChanged.emit()
        self.bus.call("Input", "CancelLearn")

    @Slot(str)
    def resetDevice(self, device_id):
        self.bus.call("Input", "ResetDevice", device_id)
        self.toast.emit("Remote reset", "Default buttons restored", "remote")

    @Slot(str)
    def setProfile(self, profile):
        self.bus.call("Input", "SetProfile", profile)

    @Slot(str)
    def inject(self, action):
        self.bus.call("Input", "InjectAction", action)

    def _on_signal(self, comp, member, args):
        if comp == "Input":
            if member == "DevicesChanged":
                try:
                    self._devices = json.loads(args[0])
                    self.devicesChanged.emit()
                except (ValueError, IndexError):
                    self.refresh()
            elif member == "Learned":
                code, hold = parse_learned_code(args[2])
                self._learn = {"active": False, "action": args[0], "device": args[1], "code": code, "hold": hold}
                self.learnChanged.emit()
                self.learned.emit(args[0], args[1], code, hold)
                if self._remap.get("device"):
                    self.loadRemap(self._remap["device"])
            elif member == "LearnSkipped" and len(args) >= 3:
                self._learn = {"active": False, "action": args[0], "device": args[1], "code": "", "hold": False}
                self.learnChanged.emit()
                self.learnSkipped.emit(args[0], args[1], args[2])
            elif member == "MouseModeChanged" and len(args) >= 3:
                self._mouse_changed(args[0], args[1], args[2])
            elif member == "Unbound" and len(args) >= 2:
                self.unbound.emit(args[0], args[1], self._name_of(args[0]))
            elif member == "NoInputDevices":
                self.overlayRequested.emit("boot")
            elif member == "InputDeviceAvailable":
                self.refresh()
        elif comp == "Pairing":
            if member == "StateChanged" and args:
                try:
                    self._got_state(json.loads(args[0]), "")
                except ValueError:
                    pass
            elif member == "PasskeyRequested":
                # keyboard pairing: show the code to type on the keyboard (args: address, name, passkey)
                self._passkey = {"address": args[0], "name": args[1] if len(args) > 1 else "",
                                 "code": str(args[2]) if len(args) > 2 else ""}
                self.passkeyChanged.emit()
                self.overlayRequested.emit("user")
            elif member == "Paired":
                self._passkey = {}
                self.passkeyChanged.emit()
                self.toast.emit("Connected", f"{args[1]} is ready", args[2] if len(args) > 2 else "")
                self.overlayDismissed.emit()
                self.refresh()
            elif member == "PairFailed":
                self._passkey = {}
                self.passkeyChanged.emit()
                self.toast.emit("Pairing failed", args[1] if len(args) > 1 else "", "warning")


# --------------------------------------------------------------------------- Prompts & installs
def normalize_source(src: str) -> str:
    """Same file reported by browser (file:// URL) and mediad (path) -> one key."""
    from urllib.parse import unquote, urlparse
    src = (src or "").strip()
    if src.startswith("file://"):
        src = unquote(urlparse(src).path)
    if src.startswith("/"):
        try:
            src = str(Path(src).resolve())
        except OSError:
            pass
    return src


class Prompts(QObject):
    """Queue of on-screen confirmations: install prompts and org.faction.Shell.Prompt."""
    currentChanged = Signal()
    jobsChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._queue: list[dict] = []
        self._current: dict = {}
        self._resolvers: dict[int, object] = {}
        self._seen: set[str] = set()
        self._jobs: dict[str, dict] = {}
        self._next = 1
        bus.factionSignal.connect(self._on_signal)

    current = _prop("QVariantMap", "_current", currentChanged)
    jobs = Property("QVariantList", lambda s: list(s._jobs.values()), notify=jobsChanged)

    def _push(self, prompt: dict, resolver=None):
        prompt["pid"] = self._next
        self._next += 1
        if resolver:
            self._resolvers[prompt["pid"]] = resolver
        self._queue.append(prompt)
        self._advance()
        return prompt["pid"]

    def _advance(self):
        if not self._current and self._queue:
            self._current = self._queue.pop(0)
            self.currentChanged.emit()

    @Slot(str)
    def answer(self, choice):
        cur, self._current = self._current, {}
        self.currentChanged.emit()
        if cur:
            if cur.get("kind") == "install":
                if choice == "Install":
                    self._install(cur)
            res = self._resolvers.pop(cur["pid"], None)
            if res:
                res(choice)
        QTimer.singleShot(250, self._advance)

    # org.faction.Shell.Prompt. spec: {kind?, title, body, icon?, accept?, cancel?, options?, path?}
    # returns JSON {"accepted": bool, "choice": str}. kind "install" + path runs the normal
    # install flow (inspect, risk warning, dedupe per file) and reports whether the user installed.
    def ask(self, spec_json: str, resolve):
        try:
            spec = json.loads(spec_json)
        except ValueError:
            spec = {"title": spec_json}
        if spec.get("kind") == "install" and (spec.get("path") or spec.get("url")):
            src = spec.get("path") or spec.get("url")
            if normalize_source(src) in self._seen:
                resolve(json.dumps({"accepted": False, "choice": "", "duplicate": True}))
                return
            self.offerInstall(src, spec.get("origin", "downloads"),
                              lambda choice: resolve(json.dumps({"accepted": choice == "Install", "choice": choice})))
            return
        accept, cancel = spec.get("accept"), spec.get("cancel")
        opts = spec.get("options") or [accept or "OK", cancel or "Cancel"]
        self._push({"kind": "generic", "title": spec.get("title", ""), "body": spec.get("body", ""),
                    "icon": spec.get("icon", ""), "options": opts, "default": opts[0]},
                   lambda choice: resolve(json.dumps({"accepted": bool(choice) and choice == opts[0], "choice": choice})))

    @Slot(str, str)
    def offerInstall(self, src, origin, resolver=None):
        """src: path or URL. origin: usb|downloads|phone|qr|user. Never installs without confirm.
        The same file reported twice (browser + mediad) is prompted once."""
        src = normalize_source(src)
        if not src or src in self._seen:
            if resolver:
                resolver("")
            return
        self._seen.add(src)

        def done(info, err):
            if not isinstance(info, dict):
                self.toast.emit("Can't read app", err or src, "warning")
                self._seen.discard(src)
                if resolver:
                    resolver("")
                return
            if not info.get("installable", True):
                self.toast.emit("Can't install", info.get("reason", info.get("name", src)), "warning")
                if resolver:
                    resolver("")
                return
            where = {"usb": "Found on a USB drive", "downloads": "Downloaded",
                     "phone": "Sent from your phone", "qr": "Sent from your phone"}.get(origin, "")
            self._push({"kind": "install", "title": f"Install {info.get('name', 'app')}?",
                        "body": info.get("description", ""), "source": src, "origin": where,
                        "risk": prompt_risk(info.get("risk")),
                        "warnings": [str(w) for w in info.get("warnings") or [] if w][:6],
                        "verified": bool(info.get("verified") or info.get("official")),
                        "notes": info.get("changelog", ""), "update": bool(info.get("installed_version")),
                        "manifest": info, "options": ["Install", "Not now"], "default": "Install"}, resolver)
        self.bus.call_json("Packages", "Inspect", src, cb=done, default=None)

    def _install(self, prompt):
        name = prompt["manifest"].get("name", "App")

        def started(job, err):
            if err or not job:
                self.toast.emit("Install failed", err or name, "warning")
                return
            self._jobs[job] = {"job": job, "name": name, "percent": 0, "message": "Starting…"}
            self.jobsChanged.emit()
        # JSON form so the package service can name the job (Apps shows an "installing" card).
        # accept_risk: the person saw this prompt's warnings and chose Install (held Select for
        # high risk); the package service still refuses risky installs that weren't confirmed.
        self.bus.call("Packages", "Install", json.dumps({"src": prompt["source"], "name": name,
                                                         "accept_risk": True}), cb=started)

    def _on_signal(self, comp, member, args):
        if comp in ("Media", "Downloads") and member == "PackageFound":
            self.offerInstall(args[0], args[1] if len(args) > 1 else "usb")
        elif comp == "Remote" and member == "InstallRequested":
            self.offerInstall(args[0], "phone")
        elif comp == "Packages" and member == "JobProgress":
            job = self._jobs.get(args[0])
            if job:
                job.update(percent=int(args[1]), message=args[2])
                self.jobsChanged.emit()
        elif comp == "Packages" and member == "JobFinished":
            job = self._jobs.pop(args[0], None)
            self.jobsChanged.emit()
            if job is not None:
                msg = args[2] if len(args) > 2 else ""
                ask = _json_obj(msg) if not args[1] else None
                if ask and isinstance(ask.get("needs_confirmation"), dict) and ask.get("src"):
                    # Riskier than the prompt showed (it changed in between): ask again, with its warnings.
                    a = ask["needs_confirmation"]
                    self._push({"kind": "install", "title": f"Install {job['name']}?", "body": "",
                                "source": ask["src"], "origin": "", "risk": prompt_risk(a.get("risk")),
                                "warnings": [str(w) for w in a.get("warnings") or [] if w][:6],
                                "verified": bool(a.get("official")), "notes": "", "update": False,
                                "manifest": {"name": job["name"]}, "options": ["Install", "Not now"],
                                "default": "Install"})
                    return
                if ask is not None:
                    msg = "Couldn't finish installing"
                self.toast.emit("Installed" if args[1] else "Install failed",
                                job["name"] if args[1] or not msg else msg,
                                "check" if args[1] else "warning")


# --------------------------------------------------------------------------- Software center
class Store(QObject):
    """Software center (StorePage.qml). Modes: discover (Flathub + added repositories), faction
    (Faction add-ons), installed (manage), sources (repositories). Talks to org.faction.Packages."""
    itemsChanged = Signal()
    loadingChanged = Signal()
    progressChanged = Signal()
    modeChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._items, self._query, self._error, self._loading = [], "", "", False
        self._mode = "discover"
        self._seq = 0
        self._jobs: dict[str, dict] = {}      # job id -> {kind, id, name}
        self._progress: dict[str, dict] = {}  # app id -> {percent, message}
        self._failures = {}
        self._apps_src = None
        self._updates_src = None
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(self._availability)

    def _availability(self, component, up):
        if component == "Packages" and up:
            self._restore_jobs()
        if component == "Packages" and not up and self._progress:
            self._jobs.clear()
            self._progress.clear()
            self.progressChanged.emit()
            self.toast.emit("Store disconnected", "Reopen the Store to check the installation and retry.", "warning")

    def _restore_jobs(self):
        """Pick up Store installs still running in the package service (the shell restarted)."""
        def done(res, err):
            if not isinstance(res, list):
                return
            for j in res:
                if j.get("store") and j.get("job") and j.get("id") and j["job"] not in self._jobs:
                    self._jobs[j["job"]] = {"kind": "install", "id": j["id"], "name": j.get("name") or j["id"]}
                    self._progress[j["id"]] = {"percent": int(j.get("percent") or 0), "message": j.get("message") or ""}
            self.progressChanged.emit()
        self.bus.call_json("Packages", "Jobs", cb=done, default=None)

    items = _prop("QVariantList", "_items", itemsChanged)
    query = _prop(str, "_query", itemsChanged)
    error = _prop(str, "_error", itemsChanged)
    loading = _prop(bool, "_loading", loadingChanged)
    failures = _prop("QVariantMap", "_failures", progressChanged)
    progress = _prop("QVariantMap", "_progress", progressChanged)
    mode = _prop(str, "_mode", modeChanged)

    def attach_apps(self, apps):
        """Installed tab follows the Apps model."""
        self._apps_src = apps
        apps.appsChanged.connect(lambda: self._mode == "installed" and self.browse(self._query))

    def attach_updates(self, updates):
        """Updates tab follows AppUpdates (every kind of app, Steam games too)."""
        self._updates_src = updates
        updates.changed.connect(lambda: self._mode == "updates" and self.browse(self._query))

    @Slot(str)
    def setMode(self, mode):
        if mode == "updates" and self._updates_src is not None:
            self._updates_src.maybe_check_steam()
        if mode in ("discover", "updates", "faction", "installed", "sources"):
            self._mode = mode
            self.modeChanged.emit()
            self.browse("")

    def _finish_load(self, items, error=""):
        self._loading = False
        self.loadingChanged.emit()
        self._items, self._error = items, error
        self.itemsChanged.emit()

    @Slot(str)
    def browse(self, query=""):
        """Reload the current mode. Late answers for an older request are dropped."""
        self._seq += 1
        seq = self._seq
        q = self._query = query.strip()
        self._loading = True
        self.loadingChanged.emit()
        mode = self._mode

        def done(res, err):
            if seq != self._seq:
                return
            if isinstance(res, list):
                if mode == "faction" and q:
                    res = [a for a in res if q.lower() in (a.get("name", "") + " " + a.get("summary", "")).lower()]
                self._finish_load(res)
            else:
                msg = (res or {}).get("error") if isinstance(res, dict) else ""
                self._finish_load([], msg or _short(err) or "The app store isn't available right now")
        if mode == "updates":
            ups = self._updates_src.items if self._updates_src else []
            rows = [dict(u, installed=True, update=True) for u in ups if not q or q.lower() in u.get("name", "").lower()]
            head = [{"id": "updates:check", "name": "Check for updates", "icon": "refresh", "special": "check",
                     "subtitle": "Apps, add-ons and Steam games"}]
            if any(u.get("kind") != "steam" for u in ups):
                n = sum(1 for u in ups if u.get("kind") != "steam")
                head.insert(0, {"id": "updates:all", "name": "Update all", "icon": "download", "special": "updateall",
                                "subtitle": f"{n} app{'s' if n != 1 else ''}" + (" · Steam updates its own games" if n != len(ups) else "")})
            self._finish_load(head + rows)
        elif mode == "installed":
            apps = [a for a in (self._apps_src.apps if self._apps_src else []) if not a.get("builtin")]
            ups = self._updates_src
            apps = [{"id": a["id"], "name": a.get("name", a["id"]), "icon": a.get("icon") or "", "installed": True,
                     "summary": a.get("type", "").title(), "kind": "installed",
                     "update": bool(ups and ups.has(a["id"]))} for a in apps
                    if not q or q.lower() in a.get("name", "").lower()]
            self._finish_load(apps)
        elif mode == "faction":
            self.bus.call_json("Packages", "StoreAddons", cb=done, default=None)
        elif mode == "sources":
            self.bus.call_json("Packages", "StoreSources", cb=done, default=None)
        else:
            self.bus.call_json("Packages", "StoreBrowse", q, cb=done, default=None)

    def _begin(self, key, name, kind, call, *args):
        def started(job, err):
            if err or not job:
                self.toast.emit("Failed", _short(err) or name, "warning")
                self._progress.pop(key, None)
                self.progressChanged.emit()
                return
            self._jobs[job] = {"kind": kind, "id": key, "name": name}
        self._progress[key] = {"percent": 0, "message": "Starting…"}
        self.progressChanged.emit()
        self.bus.call("Packages", call, *args, cb=started)

    @Slot("QVariant")
    def install(self, item):
        app_id, name = item.get("id", ""), item.get("name", "") or item.get("id", "")
        if not app_id or app_id in self._progress:
            return
        self._failures.pop(app_id, None)
        self._begin(app_id, name, "install", "StoreInstall", app_id, name)

    @Slot("QVariant")
    def remove(self, item):
        app_id = item.get("id", "")
        if not app_id:
            return
        self.bus.call("Packages", "Remove", app_id)
        for it in self._items:
            if it.get("id") == app_id:
                it["installed"] = False
        self.itemsChanged.emit()

    @Slot(str)
    def addSource(self, url):
        url = url.strip()
        if url:
            self._begin("source:" + url, "Repository", "source", "StoreAddSource", url)

    @Slot("QVariant")
    def removeSource(self, item):
        key = item.get("url") if item.get("kind") == "addons" else item.get("name")
        if key and not item.get("builtin"):
            self._begin("source:" + key, item.get("name", "Repository"), "source", "StoreRemoveSource", item["kind"], key)

    def _on_signal(self, comp, member, args):
        if comp != "Packages":
            return
        if member == "AppsChanged" and self._mode in ("faction", "discover"):
            self.browse(self._query)
        elif member == "JobProgress" and args[0] in self._jobs:
            self._progress[self._jobs[args[0]]["id"]] = {"percent": int(args[1]), "message": args[2]}
            self.progressChanged.emit()
        elif member == "JobFinished" and args[0] in self._jobs:
            job = self._jobs.pop(args[0])
            if job["kind"] == "install" and not args[1]:
                self._failures[job["id"]] = args[2] or "Installation failed"
            self._progress.pop(job["id"], None)
            self.progressChanged.emit()
            if job["kind"] == "source":
                self.toast.emit("Repositories" if args[1] else "Couldn't change repositories",
                                "Updated" if args[1] else _short(args[2]), "check" if args[1] else "warning")
                if self._mode == "sources":
                    self.browse("")
                return
            if args[1]:
                for it in self._items:
                    if it.get("id") == job["id"]:
                        it["installed"] = True
                self.itemsChanged.emit()
            self.toast.emit("Installed" if args[1] else "Install failed", job["name"] if args[1] else f"{job['name']} · Select the app in the Store for details",
                            "check" if args[1] else "warning")


# --------------------------------------------------------------------------- Per-app updates
class AppUpdates(QObject):
    """What has an update waiting, across every kind of app: the Store's Updates tab, the glyph
    on tiles and the hold-OK menu. Flatpaks and add-ons come from org.faction.Packages
    (PendingUpdates / UpdatesChanged), Steam games from Steam's own files (games scan).
    Automatic updates keep running; this shows what waits between runs, failed or was skipped."""
    changed = Signal()
    busyChanged = Signal()
    toast = Signal(str, str, str)
    STEAM_CHECK_GAP_S = 6 * 3600

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell, self.bus = shell, shell.bus
        self._pending: list[dict] = []        # from the package service
        self._checked = 0
        self._steam: list[dict] = []          # games with update_available
        self._items: list[dict] = []
        self._ids: dict[str, bool] = {}
        self._busy: dict[str, str] = {}       # id -> "checking" | "updating"
        self._jobs: dict[str, dict] = {}      # package job id -> {op, id, name}
        self._steam_checked_at = 0.0
        self._timer = QTimer(self)                 # badges follow the package service's own 6 h checks
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self._tick)
        if not getattr(shell, "_greeter", False):
            self._timer.start()
        self.bus.factionSignal.connect(self._on_signal)
        self.bus.availabilityChanged.connect(lambda c, up: c == "Packages" and up and self.refresh())

    items = _prop("QVariantList", "_items", changed)
    ids = _prop("QVariantMap", "_ids", changed)
    busy = _prop("QVariantMap", "_busy", busyChanged)
    count = Property(int, lambda s: len(s._items), notify=changed)
    checked = Property(float, lambda s: float(s._checked), notify=changed)

    # ---- model ----
    def _set_pending(self, st):
        if isinstance(st, dict) and isinstance(st.get("apps"), list):
            self._pending = [a for a in st["apps"] if isinstance(a, dict) and a.get("id")]
            self._checked = int(st.get("checked") or 0)
            self._rebuild()

    def set_games(self, games):
        steam = []
        for g in games or []:
            if g.get("update_available"):
                steam.append({"id": g["id"], "name": g.get("title") or g.get("name") or g["id"], "kind": "steam",
                              "icon": g.get("icon") or "steam", "image": g.get("image") or "", "banner": g.get("banner") or "",
                              "latest": "", "updating": bool(g.get("updating")), "game": g})
        if [x["id"] for x in steam] != [x["id"] for x in self._steam] or \
                [x["updating"] for x in steam] != [x["updating"] for x in self._steam]:
            self._steam = steam
            self._rebuild()

    def _rebuild(self):
        apps = {a["id"]: a for a in self.shell.apps.apps} if self.shell and hasattr(self.shell, "apps") else {}
        items = []
        for a in self._pending:
            known = apps.get(a["id"], {})
            sub = ("Version " + a["latest"]) if a.get("latest") and a["latest"] != "flatpak" else \
                ("Add-on update" if a.get("kind") == "addon" else "Flatpak update")
            items.append({"id": a["id"], "name": known.get("name") or a.get("name") or a["id"], "kind": a.get("kind", ""),
                          "icon": a.get("icon") or known.get("icon") or "", "latest": a.get("latest", ""),
                          "subtitle": sub, "action": known.get("action") or {"type": "app", "id": a["id"]}})
        for g in self._steam:
            items.append(dict({k: v for k, v in g.items() if k != "game"},
                              subtitle="Updating in Steam" if g["updating"] else "Steam game update",
                              action={"type": "game", "id": g["id"]}))
        items.sort(key=lambda x: x["name"].lower())
        self._items = items
        self._ids = {x["id"]: True for x in items}
        self.changed.emit()

    @Slot(str, result=bool)
    def has(self, app_id):
        return app_id in self._ids

    @Slot("QVariant", result=bool)
    def canCheck(self, item):
        """Flatpaks, add-ons that name an update source, and Steam store games."""
        item = item or {}
        iid = item.get("id", "")
        if iid.startswith("steam:") and iid != "steam:bigpicture":
            return True
        action = item.get("action") or {}
        return action.get("type") == "app" and not item.get("builtin") and item.get("type") != "web"

    def _game(self, app_id):
        for g in self.shell._games or []:
            if g.get("id") == app_id:
                return g
        return None

    def _set_busy(self, app_id, what):
        if what:
            self._busy[app_id] = what
        else:
            self._busy.pop(app_id, None)
        self.busyChanged.emit()

    # ---- actions ----
    @Slot()
    def refresh(self):
        self.bus.call_json("Packages", "PendingUpdates", cb=lambda r, e: self._set_pending(r), default=None)

    @Slot()
    def checkAll(self):
        """Store > Updates > Check now: every Flatpak remote and add-on source, and each Steam game."""
        if "updates:check" in self._busy:
            return
        self._set_busy("updates:check", "checking")

        def started(job, err):
            if err or not job:
                self._set_busy("updates:check", "")
                self.toast.emit("Couldn't check for updates", _short(err) or "The app service isn't running", "warning")
                return
            self._jobs[job] = {"op": "checkall", "id": "updates:check", "name": "Updates"}
        self.bus.call("Packages", "CheckAllUpdates", cb=started)
        self._check_steam_all()

    def _tick(self):
        self.refresh()
        self.maybe_check_steam()

    @Slot()
    def maybe_check_steam(self):
        if time.time() - self._steam_checked_at > self.STEAM_CHECK_GAP_S:
            self._check_steam_all(quiet=True)

    def _check_steam_all(self, quiet=False):
        self._steam_checked_at = time.time()
        games = [g for g in (self.shell._games or []) if g.get("steam_appid") and not g.get("update_available")]
        if not games:
            return

        def work():
            try:
                from faction.games import steam
            except ImportError:
                return 0
            found = 0
            for g in games:
                try:
                    found += bool(steam.check_update(g)["update"])
                except Exception:  # noqa: BLE001 - one game's failure doesn't stop the rest
                    continue
            return found
        self.shell.providers.run(work, lambda n: n and self.shell.providers.games(self.shell._got_games))

    @Slot("QVariant")
    def check(self, item):
        item = dict(item or {})
        app_id, name = item.get("id", ""), item.get("name") or item.get("title") or "App"
        if not app_id or app_id in self._busy:
            return
        self._set_busy(app_id, "checking")
        self.toast.emit("Checking for updates…", name, "refresh")
        if app_id.startswith("steam:"):
            game = self._game(app_id) or item

            def work():
                try:
                    from faction.games import steam
                    return steam.check_update(game)
                except Exception as e:  # noqa: BLE001 - CheckError, or no games module
                    return {"error": str(e) or "Couldn't check this game"}

            def done(r):
                self._set_busy(app_id, "")
                r = r or {"error": "Couldn't check this game"}
                if r.get("error"):
                    self.toast.emit("Couldn't check " + name, r["error"], "warning")
                elif r.get("update"):
                    self.toast.emit("Update available", name + " · Hold OK on it to update", "download")
                    self.shell.providers.games(self.shell._got_games)
                else:
                    self.toast.emit(name + " is up to date", "", "check")
            self.shell.providers.run(work, done)
            return

        def started(job, err):
            if err or not job:
                self._set_busy(app_id, "")
                self.toast.emit("Couldn't check " + name, _short(err) or "The app service isn't running", "warning")
                return
            self._jobs[job] = {"op": "check", "id": app_id, "name": name}
        self.bus.call("Packages", "CheckAppUpdate", app_id, cb=started)

    @Slot("QVariant")
    def update(self, item):
        item = dict(item or {})
        app_id, name = item.get("id", ""), item.get("name") or item.get("title") or "App"
        if not app_id or app_id in self._busy:
            return
        if app_id.startswith("steam:"):
            # Only the Steam client downloads Steam games: open its Downloads page, where it starts.
            self.toast.emit("Opening Steam", f"{name} updates in Steam's Downloads", "download")
            self.shell.providers.steam_bigpicture(
                lambda e: e and self.toast.emit("Couldn't open Steam", e, "warning"), "steam://open/downloads")
            return
        self._set_busy(app_id, "updating")

        def started(job, err):
            if err or not job:
                self._set_busy(app_id, "")
                self.toast.emit("Couldn't update " + name, _short(err) or "The app service isn't running", "warning")
                return
            self._jobs[job] = {"op": "update", "id": app_id, "name": name}
        self.bus.call("Packages", "UpdateApp", app_id, name, cb=started)

    @Slot()
    def updateAll(self):
        """Everything the package service can update; Steam games are listed for Steam to do."""
        if "updates:all" in self._busy:
            return
        self._set_busy("updates:all", "updating")

        def started(job, err):
            if err or not job:
                self._set_busy("updates:all", "")
                self.toast.emit("Couldn't update apps", _short(err) or "The app service isn't running", "warning")
                return
            self._jobs[job] = {"op": "updateall", "id": "updates:all", "name": "Apps"}
        self.bus.call("Packages", "UpdateAll", cb=started)
        self.toast.emit("Updating apps", "This runs in the background", "download")

    def _on_signal(self, comp, member, args):
        if comp != "Packages":
            return
        if member == "UpdatesChanged" and args:
            try:
                self._set_pending(json.loads(args[0]))
            except ValueError:
                pass
        elif member == "AppsChanged":
            self._rebuild()
        elif member == "JobFinished" and args and args[0] in self._jobs:
            job = self._jobs.pop(args[0])
            ok, msg = bool(args[1]), (args[2] if len(args) > 2 else "") or ""
            self._set_busy(job["id"], "")
            try:
                res = json.loads(msg) if ok and msg.lstrip().startswith("{") else {}
            except ValueError:
                res = {}
            if job["op"] == "check":
                if not ok or res.get("error"):
                    self.toast.emit("Couldn't check " + job["name"], _short(res.get("error") or msg), "warning")
                elif res.get("update"):
                    self.toast.emit("Update available", job["name"] + " · Hold OK on it to update", "download")
                else:
                    self.toast.emit(job["name"] + " is up to date", "", "check")
            elif job["op"] == "update":
                if ok and res.get("uptodate"):
                    self.toast.emit(job["name"] + " is up to date", "", "check")
                elif ok:
                    self.toast.emit("Updated", job["name"], "check")
                else:
                    self.toast.emit("Couldn't update " + job["name"], _short(msg), "warning")
            elif job["op"] == "checkall":
                if not ok:
                    self.toast.emit("Couldn't check for updates", _short(msg), "warning")
                else:
                    self.toast.emit(f"{self.count} update{'s' if self.count != 1 else ''} available" if self.count
                                    else "Everything is up to date", "", "download" if self.count else "check")
            elif job["op"] == "updateall":
                self.toast.emit("Apps updated" if ok else "Some apps didn't update",
                                "" if ok else _short(msg), "check" if ok else "warning")
            self.refresh()


# --------------------------------------------------------------------------- Phone remote / QR
class Remote(QObject):
    infoChanged = Signal()
    clientsChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._info, self._clients = {}, []
        bus.factionSignal.connect(self._on_signal)

    info = _prop("QVariantMap", "_info", infoChanged)
    clients = _prop("QVariantList", "_clients", clientsChanged)

    @Slot()
    def refresh(self):
        def done(res, err):
            if isinstance(res, dict):
                res["qr"] = "data:image/png;base64," + res.get("qr_png_base64", "") if res.get("qr_png_base64") else ""
                res.pop("qr_png_base64", None)
                self._info = res
            else:
                self._info = {"error": err or "Phone remote service is not running"}
            self.infoChanged.emit()
        self.bus.call_json("Remote", "PairingInfo", cb=done, default=None)
        self.bus.call_json("Remote", "Clients", cb=self._got_clients, default=[])

    def _got_clients(self, res, err):
        self._clients = res or []
        self.clientsChanged.emit()

    def _on_signal(self, comp, member, args):
        if comp != "Remote":
            return
        if member == "ClientConnected":
            self.toast.emit("Phone connected", args[0], "phone")
            self.bus.call_json("Remote", "Clients", cb=self._got_clients, default=[])
        elif member == "ClientDisconnected":
            self.bus.call_json("Remote", "Clients", cb=self._got_clients, default=[])


def _join_names(names: list[str]) -> str:
    names = [n for n in names if n]
    if len(names) <= 1:
        return names[0] if names else "what's open"
    return ", ".join(names[:-1]) + " and " + names[-1]


def _pause_all_media() -> None:
    """Pause every MPRIS player on the session bus (Install now: the updater won't restart Faction
    while something plays). In a thread: busctl can take a moment per player."""
    import subprocess
    import threading

    def work():
        try:
            r = subprocess.run(["busctl", "--user", "--json=short", "list"], capture_output=True,
                               text=True, timeout=10)
            names = [n["name"] for n in json.loads(r.stdout or "[]")]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            return
        for n in names:
            if n.startswith("org.mpris.MediaPlayer2."):
                try:
                    subprocess.run(["busctl", "--user", "call", n, "/org/mpris/MediaPlayer2",
                                    "org.mpris.MediaPlayer2.Player", "Pause"],
                                   capture_output=True, timeout=5)
                except (OSError, subprocess.SubprocessError):
                    pass
    threading.Thread(target=work, daemon=True).start()


# --------------------------------------------------------------------------- Updates
class Updates(QObject):
    statusChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._status = {}
        self._ready = False
        self._check_failed = False
        self._refresh_id = 0
        bus.factionSignal.connect(self._on_signal)

    status = _prop("QVariantMap", "_status", statusChanged)
    ready = _prop(bool, "_ready", statusChanged)
    checkFailed = _prop(bool, "_check_failed", statusChanged)

    @Slot()
    def refresh(self):
        self._refresh_id += 1
        request = self._refresh_id

        def done(res, err):
            if request != self._refresh_id:
                return
            os_info = res.get("os") if isinstance(res, dict) else None
            if err or not isinstance(os_info, dict) or not os_info.get("current"):
                said = res.get("error") if isinstance(res, dict) else None
                self._status = {"error": _short(err) if err else (said or "System version unavailable")}
            else:
                self._status = res
                self._ready = bool(os_info.get("staged"))
            self.statusChanged.emit()
        self.bus.call_json("Updater", "Status", cb=done, default=None)

    @Slot()
    def checkNow(self):
        self._check_failed = False
        self.toast.emit("Checking for updates…", "", "refresh")

        def done(_r, err):
            self._check_failed = bool(err) or self._check_failed
            if err:
                self.toast.emit("Couldn't check for updates", _short(err), "warning")
            self.refresh()
        # The result arrives later as UpdateReady or CheckFinished (a download can take minutes).
        self.bus.call("Updater", "CheckNow", cb=done)

    @Slot()
    def rebootToApply(self):
        self.bus.call("Updater", "RebootToApply")

    @Slot()
    def rollback(self):
        self.bus.call("Updater", "Rollback")

    @Slot()
    def updateApps(self):
        self.bus.call("Packages", "UpdateAll")
        self.toast.emit("Updating apps", "This runs in the background", "download")

    def _on_signal(self, comp, member, args):
        if comp == "Updater" and member == "UpdateReady":
            self._check_failed = False
            self._ready = args[0] == "os" or self._ready
            if args[0] == "app":
                # Once per version: each Check now while it waits would say the same again.
                if getattr(self, "_told_app", None) != args[1]:
                    self._told_app = args[1]
                    self.toast.emit("Faction update downloaded",
                                    f"Version {args[1]} installs when nothing is open or playing, "
                                    "or once the screen turns off", "download")
            else:
                self.toast.emit("Update ready", f"{args[0].upper()} {args[1]} — applies on restart", "download")
            self.refresh()
        elif comp == "Updater" and member == "InstallFinished":
            ok, message = (list(args) + [False, ""])[:2]
            sh = self.parent()
            if not ok:
                if hasattr(sh, "_install_forced_until"):
                    sh._install_forced_until = 0.0
                self.toast.emit("Faction update didn't install", _short(message), "warning")
            self.refresh()
        elif comp == "Updater" and member == "CheckFinished":
            ok, message = (list(args) + [False, ""])[:2]
            self._check_failed = not ok
            if ok and message and message != "up to date":
                self.toast.emit(message, "", "check")
            elif ok:
                self.toast.emit("You're up to date", "", "check")
            else:
                self.toast.emit("Couldn't check for updates", _short(message), "warning")
            self.refresh()


# --------------------------------------------------------------------------- OSK
class Osk(QObject):
    """State of the on-screen keyboard. The QML Keyboard renders it.

    Shell-internal requests: request(hint, value, token) -> QML component listens for done(token, text, ok).
    External requests (org.faction.Shell.ShowOSK): text is typed into the focused app via Input.InjectText.
    Every open/close is announced as org.faction.Shell.OSKChanged so phone remotes pop their keyboard.
    """
    changed = Signal()
    done = Signal(str, str, bool)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._open, self._hint, self._value, self._token, self._external = False, "", "", "", False
        self._password = False
        self._mode = "text"

    open = _prop(bool, "_open", changed)
    mode = _prop(str, "_mode", changed)
    hint = _prop(str, "_hint", changed)
    value = _prop(str, "_value", changed)
    password = _prop(bool, "_password", changed)
    external = _prop(bool, "_external", changed)

    def _shown_value(self):
        return "" if self._password or self._mode in ("password", "pin") else self._value

    def _announce(self):
        self.changed.emit()
        self._sync()

    def _sync(self):
        v = self._shown_value()
        self.bus.emit_shell("OSKChanged", self._open, v, self._hint)
        # faction-remote is a system service and can't see session signals (phone keyboard)
        if self.bus.is_live("Remote"):
            self.bus.call("Remote", "SetOSK", self._open, v, self._hint, self._mode)

    @Slot(str, str, str, str)
    def request(self, hint, value, token, mode="text"):
        """mode: text|search|url|email|number|password|pin"""
        self._open, self._hint, self._value, self._token = True, hint, value, token
        self._mode = mode or "text"
        self._external, self._password = False, self._mode in ("password", "pin")
        self._announce()

    def show_external(self, context: str):
        try:
            ctx = json.loads(context) if context.strip().startswith("{") else {"hint": context}
        except ValueError:
            ctx = {"hint": context}
        self._open, self._hint, self._value = True, ctx.get("hint", ""), ctx.get("value", "")
        self._token, self._external, self._password = "", True, bool(ctx.get("password"))
        self._mode = ctx.get("mode") or ("password" if self._password else "text")
        self._announce()

    @Slot(str)
    def edit(self, value):
        """Live update while typing (keeps the phone's field in sync)."""
        self._value = value
        self._sync()

    @Slot(str, bool)
    def finish(self, text, ok):
        token, external = self._token, self._external
        self._open, self._value = False, ""
        self._announce()
        if external and ok and text:
            self.bus.call("Input", "InjectText", text)
        self.done.emit(token, text, ok)

    @Slot()
    def hide(self):
        if self._open:
            self.finish("", False)


# --------------------------------------------------------------------------- Root
class Modes(QObject):
    """F4CTi0N / Steam / Desktop switcher. inputd emits signal-only Actions on the system bus:
    mode_switch (open the switcher), switch:tv|steam|desktop (jump), quick_menu."""
    tilesChanged = Signal()
    openRequested = Signal(bool)          # True: an app is showing, draw the switcher on top of it
    toast = Signal(str, str, str)
    quickMenuRequested = Signal(bool)     # same

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self._current = "tv"
        self._steam = {"ok": False, "reason": "Checking…"}
        self._game_running = False
        self._raised = False              # we pulled the shell over a running app to show a menu
        self._tiles = []
        self._rebuild()

    tiles = _prop("QVariantList", "_tiles", tilesChanged)
    current = Property(str, lambda s: s._current, notify=tilesChanged)

    def _rebuild(self):
        sh = self.shell
        steam_ok, steam_why = self._steam.get("ok", False), self._steam.get("reason", "")
        if sh._tier == "lite":
            steam_ok, steam_why = False, "Steam needs the full tier (a Vulkan GPU)"
        self._tiles = [
            {"id": "tv", "label": "F4CTi0N", "sub": "Home, apps and media", "icon": "tv",
             "enabled": True, "reason": "", "current": self._current == "tv"},
            {"id": "steam", "label": "Steam", "sub": "Big Picture on a gamepad", "icon": "gamepad",
             "enabled": bool(steam_ok), "reason": "" if steam_ok else steam_why, "current": self._current == "steam"},
            {"id": "desktop", "label": "Desktop", "sub": "Full desktop, TV mode closes", "icon": "desktop",
             "enabled": True, "reason": "", "current": False},
            {"id": "terminal", "label": "Terminal", "sub": "Text console. Input comes back", "icon": "terminal",
             "enabled": True, "reason": "", "current": False},
            {"id": "claude", "label": "Claude Code", "sub": "Remote Control from your phone", "icon": "claude",
             "enabled": True, "reason": "", "current": False},
        ]
        self.tilesChanged.emit()

    def refresh(self, then=None):
        def got(st):
            self._steam = st
            if st.get("running"):
                self._current = "steam"
            elif self._current == "steam" and not st.get("game"):
                self._current = "tv"
            self._game_running = bool(st.get("game"))
            self._rebuild()
            if then:
                then()
        self.shell.providers.steam_status(got)

    def on_action(self, action):
        if self.shell._greeter:
            return
        if action == "mode_switch":
            self.open()
        elif action.startswith("switch:"):
            self.switchTo(action.split(":", 1)[1])
        elif action == "quick_menu":
            self._present(self.quickMenuRequested)

    @Slot()
    def open(self):
        """Show the tiles: on top of Steam/an app when one is showing (it keeps running)."""
        self.refresh(then=lambda: self._present(self.openRequested))

    def _present(self, sig):
        """A menu asked for while an app is showing goes in the shell's overlay window, over the app.
        Without one (lite tier, no gamescope overlay) the shell is raised above the app as before."""
        sh = self.shell
        self._raised = False

        def got(front):
            if front and sh.appOverlayReady:
                sig.emit(True)
                return
            if front:
                sh.providers.focus_shell(lambda r: setattr(self, "_raised", bool(r)))
            sig.emit(False)
        sh.providers.app_in_front(got)

    @Slot()
    def dismissed(self):
        """Closed without choosing: if we pulled the shell over an app for it, give the app back."""
        if self._raised:
            self._raised = False
            self.shell.providers.resume_game()

    @Slot(str)
    def switchTo(self, mode):
        sh = self.shell
        if mode == "desktop":
            sh.switchToDesktop()
        elif mode == "steam":
            self.refresh(then=self._go_steam)
        elif mode == "tv":
            self._current = "tv"
            self._rebuild()
            sh.providers.focus_shell()
            sh.navigate.emit("home")
        elif mode == "terminal":
            self._console("ShowTerminal", 2, what="the terminal", mock="Would switch to tty2")
        elif mode == "claude":
            self._console("StartClaudeRemote", what="Claude Code", mock="Would start Claude Code Remote Control on tty8")

    def _console(self, member, *args, what="", mock=""):
        """org.faction.Console (faction-system) switches VTs as root; replies "" or an error."""
        if self.shell._mock:
            self.toast.emit("Mock", mock, "terminal")
            return

        def done(res, err):
            msg = err or res
            if msg:
                self.toast.emit(f"Couldn't open {what}", str(msg), "warning")
        self.shell.bus.call("Console", member, *args, cb=done)

    def _go_steam(self):
        if not self._steam.get("ok"):
            self.toast.emit("Steam unavailable", self._steam.get("reason", ""), "warning")
            self.shell.providers.focus_shell()
            return
        if self.shell._mock:
            self.toast.emit("Mock", "Would open Steam Big Picture", "gamepad")
            self._current = "steam"
            self._rebuild()
            return

        self.shell._pending_launch = (self.shell.providers.STEAM_ENTRY["id"],
                                      self.shell.providers.tracked(self.shell.providers.STEAM_ENTRY["id"]))
        self.shell.launching.emit("Steam")

        def done(err):
            if err:
                self.toast.emit("Couldn't open Steam", err, "warning")
                self.shell.providers.focus_shell()
            else:
                self._current = "steam"
                self._rebuild()
        self.shell.providers.steam_bigpicture(done)


POWER_RESTORE_FILE = Path(os.environ.get("FACTION_POWER_RESTORE_FILE", "/etc/faction/power-restore"))
IDLE_CHOICES = [0, 5, 10, 15, 30, 60, 120]        # minutes; 0 = never
GUARD_S = 0.7                                       # ignore wake/sleep bounce right after a transition
WELCOME_CHOICES = [15, 30, 60, 120]                 # seconds "Welcome back" waits for OK before sleeping again
TV_POWER = os.environ.get("FACTION_TV_POWER", "/usr/libexec/faction/tv-power")
STILL_CHOICES = [0, 1, 2, 3, 4, 6]                 # hours of playback with no button press; 0 = never ask
STILL_ASK_S = 60                                    # "Still watching?" waits this long for OK, then sleeps
PROFILES = ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles")


def _profile(set_to: str | None = None) -> str:
    """power-profiles-daemon / tuned-ppd ActiveProfile over the system bus (busctl, so no extra deps).
    Returns the current profile ("" if there is no daemon), or sets one. Blocking: call off the UI thread."""
    import subprocess
    exe = shutil.which("busctl")
    if not exe:
        return ""
    base = [exe, "--system"]
    try:
        if set_to:
            subprocess.run(base + ["set-property", *PROFILES, "ActiveProfile", "s", set_to],
                           capture_output=True, timeout=5)
            return set_to
        out = subprocess.run(base + ["get-property", *PROFILES, "ActiveProfile"],
                             capture_output=True, text=True, timeout=5).stdout.split()
        return out[1].strip('"') if len(out) == 2 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


class Power(QObject):
    """Sleep without sleeping: a closed-lid Mac behind the TV stays running, the screen goes black.
    Power action / Sleep -> black overlay, hidden cursor, content hidden (no rendering), outputs blanked with
    wlopm when present. Any input wakes it and that first press is swallowed (see InputWatcher in app.py).
    Auto screen-off after N idle minutes, never while something holds an idle inhibitor (video), a game or
    Steam is up. Optional real suspend. Settings: power.sleep_mode, power.idle_minutes.

    Keeping the TV in step (docs/TV-POWER.md): the laptop is the source of truth and only ever asks for
    discrete On/Off, never a toggle. After a wake, "Welcome back" covers everything until OK is pressed.
    While it shows, Power resends On instead of sleeping (the TV missed it), and if nobody presses OK within
    power.welcome_seconds the laptop goes back to sleep, so a bumped controller or a TV that never came on
    doesn't leave it running. Settings: power.welcome_back, power.welcome_seconds.

    Nobody watching: after power.still_hours (default 3) of playback with no button press, everything
    playing is paused first (so autoplay can't fill YouTube history) and "Still watching?" asks. OK plays
    on; no answer in STILL_ASK_S -> screen off as above. While the screen is off the power profile drops to
    power-saver (restored on wake), unless a game is open."""
    stateChanged = Signal()
    welcomeRetried = Signal()
    settingsChanged = Signal()
    restoreChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, shell, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self.shell, self._clock = shell, clock
        self._off = False
        self._swallow = False
        self._last_input = clock()
        self._entered = -10.0
        self._busy = False
        self._raised = False                  # screen-off pulled the shell over a running app
        self._restore = POWER_RESTORE_FILE.exists()
        self._supported = shell._mock or self._is_apple()
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(15000)
        self._idle_timer.timeout.connect(self.checkIdle)
        self._swallow_timer = QTimer(self)
        self._swallow_timer.setSingleShot(True)
        self._swallow_timer.setInterval(450)
        self._swallow_timer.timeout.connect(self._end_swallow)
        self._welcome = False
        self._welcome_until = 0.0
        self._welcome_left = 0
        self._welcome_timer = QTimer(self)
        self._welcome_timer.setInterval(250)
        self._welcome_timer.timeout.connect(self._welcome_tick)
        self._last_active = clock()           # last input, or last moment something was playing
        self._asking = False                  # "Still watching?" is up
        self._ask_until = 0.0
        self._ask_left = 0
        self._ask_token = None                # what we paused, to play again on OK
        self._ask_timer = QTimer(self)
        self._ask_timer.setInterval(250)
        self._ask_timer.timeout.connect(self._ask_tick)
        import threading
        self._profile_lock = threading.Lock()
        self._profile_gen = 0
        self._profile_prev = ""               # profile to restore on wake ("" = we didn't change it)
        shell.settings.valuesChanged.connect(self.settingsChanged)

    @staticmethod
    def _is_apple():
        try:
            return "apple" in Path("/sys/class/dmi/id/sys_vendor").read_text().lower()
        except OSError:
            return False

    screenOff = Property(bool, lambda s: s._off, notify=stateChanged)
    swallowing = Property(bool, lambda s: s._swallow, notify=stateChanged)
    restoreSupported = Property(bool, lambda s: s._supported, constant=True)
    restoreEnabled = Property(bool, lambda s: s._restore, notify=restoreChanged)
    sleepMode = Property(str, lambda s: "suspend" if s.shell.settings.get("power.sleep_mode") == "suspend" else "screen_off",
                         notify=settingsChanged)

    welcoming = Property(bool, lambda s: s._welcome, notify=stateChanged)
    welcomeLeft = Property(int, lambda s: s._welcome_left, notify=stateChanged)
    askingStillWatching = Property(bool, lambda s: s._asking, notify=stateChanged)
    stillLeft = Property(int, lambda s: s._ask_left, notify=stateChanged)

    @Property(int, notify=settingsChanged)
    def stillHours(self):
        v = self.shell.settings.get("power.still_hours")
        return int(v) if isinstance(v, (int, float)) and v >= 0 else 3

    @Property(bool, notify=settingsChanged)
    def welcomeBack(self):
        return self.shell.settings.get("power.welcome_back") is not False

    @Property(int, notify=settingsChanged)
    def welcomeSeconds(self):
        v = self.shell.settings.get("power.welcome_seconds")
        return int(v) if isinstance(v, (int, float)) and v >= 5 else 30

    @Property(int, notify=settingsChanged)
    def idleMinutes(self):
        v = self.shell.settings.get("power.idle_minutes")
        return int(v) if isinstance(v, (int, float)) and v >= 0 else 30

    def start(self):
        if not self.shell._greeter:
            self._idle_timer.start()
        marker = getattr(type(self.shell), "RELOAD_ASLEEP", None)
        if marker is not None and marker.exists():
            # Restarted by a Faction update while the screen was off: stay off.
            try:
                marker.unlink()
            except OSError:
                pass
            if not self.shell._greeter:
                self.enterScreenOff()
                return
        self._tv(None, "off")                   # awake: the remote's next Power means Off

    # --- state ---
    @Slot()
    def touch(self):
        self._last_input = self._last_active = self._clock()

    @Slot()
    def sleep(self):
        """The Power action / Sleep entry."""
        if self._clock() - self._entered < GUARD_S:
            return
        if self._off:
            self.wake()
        elif self._welcome:
            self._retry()
        elif self._asking:
            self.enterScreenOff()               # Power on "Still watching?": no, go to sleep now
        elif self.sleepMode == "suspend":
            self.shell.power("suspend")
        else:
            self.enterScreenOff()

    @Slot()
    def enterScreenOff(self):
        if self._off:
            return
        back_to_sleep = self._welcome or self._asking   # the shell is already on top
        self._welcome = False
        self._welcome_timer.stop()
        self._asking = False
        self._ask_timer.stop()
        self._ask_token = None                  # what we paused stays paused; press Play when back
        self._off = True
        self._entered = self._clock()
        self.stateChanged.emit()
        if not back_to_sleep:
            self._raised = False                # shell on top of a running game/Steam; they keep running
            self.shell.providers.focus_shell(lambda r: setattr(self, "_raised", bool(r)))
        _run(["wlopm", "--off", "*"])           # real output blank where the compositor supports it
        self._tv("off", "on")                   # TV off now if we can; the remote's next Power means On
        self._low_power(True)

    @Slot(result=bool)
    def wake(self):
        """True if this input was consumed as the wake press."""
        if not self._off:
            return False
        if self._clock() - self._entered < GUARD_S:
            return True                         # bounce of the press that put us to sleep
        self._off = False
        self._low_power(False)
        self._entered = self._clock()
        self._swallow = True
        self._swallow_timer.start()
        self._last_input = self._clock()
        if self.welcomeBack:                    # hold everything until someone who can see the TV says OK
            self._welcome = True
            self._welcome_until = self._clock() + self.welcomeSeconds
            self._welcome_left = self.welcomeSeconds
            self._welcome_timer.start()
        self.stateChanged.emit()
        _run(["wlopm", "--on", "*"])
        if self._welcome:
            self._tv("on", "on")                # Power keeps meaning On until OK
        else:
            self._tv("on", "off")
            self._resume()
        return True

    def _resume(self):
        if self._raised:                        # give focus back to Steam/the app if one was showing
            self._raised = False
            self.shell.providers.resume_game()

    # --- Welcome back ---
    def _retry(self):
        """Power while Welcome back shows: the TV probably missed On. Send it again, stay awake."""
        self._entered = self._clock()
        self._welcome_until = self._clock() + self.welcomeSeconds
        self._welcome_left = self.welcomeSeconds
        self.stateChanged.emit()
        self._tv("on", "on")
        self.welcomeRetried.emit()

    @Slot()
    def confirmWake(self):
        """OK on Welcome back: the TV is on and someone is there. Carry on where we were."""
        if not self._welcome or self._clock() - self._entered < GUARD_S:
            return
        self._welcome = False
        self._welcome_timer.stop()
        self._swallow = True                    # the same press can arrive twice (key event + Input action)
        self._swallow_timer.start()
        self._last_input = self._clock()
        self.stateChanged.emit()
        self._tv(None, "off")                   # from now on Power means Off
        self._resume()

    def tvSent(self, on):
        """A remote with its own IR Power (onn) reports what that press just sent the TV. The code was
        stored before the press, so it can disagree with what we expected (e.g. after an idle screen-off
        the remote still held Off and the TV was on). Believe the TV: Off sent -> be asleep, On sent ->
        be awake behind Welcome back."""
        self.touch()
        if on:
            if self._off:
                self.wake()
            elif self._welcome:
                self._retry_seen()
            else:
                self._tv(None, "off")           # awake and the TV is on: Power means Off again
        else:
            if self._off:
                self._tv(None, "on")            # stay asleep; the next press must mean On
            elif self.sleepMode == "suspend":
                self._tv(None, "on")
                self.shell.power("suspend")
            else:
                self.enterScreenOff()

    def _retry_seen(self):
        """The TV was already sent On by the remote itself: just restart the countdown."""
        self._entered = self._clock()
        self._welcome_until = self._clock() + self.welcomeSeconds
        self._welcome_left = self.welcomeSeconds
        self.stateChanged.emit()
        self.welcomeRetried.emit()

    @Slot()
    def demoWelcome(self):
        """Dev/screenshot (--page welcome): show Welcome back without a real sleep."""
        self._welcome = True
        self._welcome_until = self._clock() + self.welcomeSeconds
        self._welcome_left = self.welcomeSeconds
        self._welcome_timer.start()
        self.stateChanged.emit()

    def _welcome_tick(self):
        if not self._welcome:
            self._welcome_timer.stop()
            return
        left = max(0, int(self._welcome_until - self._clock() + 0.999))
        if left <= 0:
            self.enterScreenOff()               # nobody said OK: back to sleep, TV Off again
            return
        if left != self._welcome_left:
            self._welcome_left = left
            self.stateChanged.emit()

    # --- Still watching? ---
    def _media_playing(self) -> bool:
        player = getattr(self.shell, "player", None)
        pip = getattr(self.shell, "pip", None)
        return bool((player is not None and player.playing) or (pip is not None and pip.playing))

    def askStillWatching(self, kodi_ids=None):
        """Long playback, no button pressed: pause first (autoplay stops here), then ask."""
        if self._off or self._welcome or self._asking:
            return
        player = getattr(self.shell, "player", None)
        token = player.pause_all() if player is not None else {"own": False, "web": []}
        pip = getattr(self.shell, "pip", None)
        token["pip"] = bool(pip is not None and pip.playing and pip.set_paused(True))
        token["kodi"] = list(kodi_ids or [])
        if token["kodi"]:
            self.shell.providers.kodi_set_paused(token["kodi"], True)
        self._ask_token = token
        self._asking = True
        self._entered = self._clock()
        self._ask_until = self._clock() + STILL_ASK_S
        self._ask_left = STILL_ASK_S
        self._ask_timer.start()
        self._raised = False                    # show the question over the YouTube app/browser
        self.shell.providers.focus_shell(lambda r: setattr(self, "_raised", bool(r)))
        self.stateChanged.emit()

    @Slot()
    def confirmWatching(self):
        """OK on "Still watching?": play on where it was."""
        if not self._asking or self._clock() - self._entered < GUARD_S:
            return
        self._asking = False
        self._ask_timer.stop()
        self._swallow = True                    # the same press can arrive twice (key event + Input action)
        self._swallow_timer.start()
        self._last_input = self._last_active = self._clock()
        token, self._ask_token = self._ask_token, None
        self.stateChanged.emit()
        self._resume()                          # app back in front first, then play
        player = getattr(self.shell, "player", None)
        if player is not None:
            player.resume_all(token)
        pip = getattr(self.shell, "pip", None)
        if token and token.get("pip") and pip is not None:
            pip.set_paused(False)
        if token and token.get("kodi"):
            self.shell.providers.kodi_set_paused(token["kodi"], False)

    @Slot()
    def demoStillWatching(self):
        """Dev/screenshot (--page stillwatching)."""
        self._asking = True
        self._ask_until = self._clock() + STILL_ASK_S
        self._ask_left = STILL_ASK_S
        self._ask_timer.start()
        self.stateChanged.emit()

    def _ask_tick(self):
        if not self._asking:
            self._ask_timer.stop()
            return
        left = max(0, int(self._ask_until - self._clock() + 0.999))
        if left <= 0:
            self.enterScreenOff()               # nobody there: sleep (TV Off if a backend can send it)
            return
        if left != self._ask_left:
            self._ask_left = left
            self.stateChanged.emit()

    @Slot()
    def cycleStillHours(self):
        cur = self.stillHours
        i = STILL_CHOICES.index(cur) if cur in STILL_CHOICES else STILL_CHOICES.index(3)
        self.shell.settings.set("power.still_hours", STILL_CHOICES[(i + 1) % len(STILL_CHOICES)])

    # --- power profile while the screen is off ---
    def _low_power(self, on: bool):
        """power-saver while asleep, the previous profile back on wake. Never under a game left open."""
        if self.shell._mock:
            return
        import threading
        self._profile_gen += 1
        threading.Thread(target=self._profile_work, args=(on, self._profile_gen), daemon=True).start()

    def _profile_work(self, on, gen):
        with self._profile_lock:
            if gen != self._profile_gen:        # a later sleep/wake already superseded this one
                return
            if on:
                try:
                    import importlib
                    g = importlib.import_module("faction.games")
                    entry = g.running()
                except Exception:
                    entry = None
                if entry and entry.get("kind", "game") == "game":
                    return
                cur = _profile()
                if cur and cur != "power-saver" and _profile("power-saver"):
                    self._profile_prev = cur
            elif self._profile_prev:
                _profile(self._profile_prev)
                self._profile_prev = ""

    def _tv(self, send, nxt):
        """Tell the TV power backends (docs/TV-POWER.md) what to send now and what Power means next."""
        argv = [TV_POWER]
        if send:
            argv += ["--send", send]
        argv += ["--next", nxt]
        _run(argv)

    def _end_swallow(self):
        self._swallow = False
        self.stateChanged.emit()

    # --- idle ---
    @Slot()
    def checkIdle(self):
        mins, hours = self.idleMinutes, self.stillHours
        if self._off or self._welcome or self._asking or self.shell._greeter or self._busy:
            return
        if self.shell.modes._current != "tv":
            return
        # Nothing registers a logind idle inhibitor under gamescope (mpv, Chromium and VacuumTube use
        # screensaver APIs nobody serves), so our own view of playback is the real guard.
        if self._media_playing():
            self._last_active = self._clock()   # the nothing-playing countdown starts when it stops
            if hours > 0 and self._clock() - self._last_input >= hours * 3600:
                self.askStillWatching()
            return
        idle_due = mins > 0 and self._clock() - self._last_active >= mins * 60
        still_due = hours > 0 and self._clock() - self._last_input >= hours * 3600
        if not (idle_due or still_due):         # still_due alone: only Kodi can be playing unseen
            return
        self._busy = True

        def done(result, err):
            self._busy = False
            if self._off or self._asking:
                return
            if not err and inhibited(result):
                return
            if self._media_playing():
                return
            self._busy = True
            self.shell.providers.kodi_playing(kodi_checked)

        def kodi_checked(ids):
            # Kodi (X11 under gamescope) has no MPRIS and nothing sees its screensaver inhibit
            self._busy = False
            if self._off or self._asking:
                return
            if ids:
                self._last_active = self._clock()
                if hours > 0 and self._clock() - self._last_input >= hours * 3600:
                    self.askStillWatching(ids)
                return
            if mins <= 0 or self._clock() - self._last_active < mins * 60:
                return
            self._busy = True
            self.shell.providers.game_in_front(game_checked)

        def game_checked(game):
            self._busy = False
            if game:                            # a game in a cutscene or a menu is not idle
                self._last_active = self._clock()
                return
            if self._off or self._asking or self._clock() - self._last_active < mins * 60:
                return
            self.enterScreenOff()
        if self.shell._mock and not self.shell.bus.has_system():
            done(None, "no bus")
            return
        self.shell.bus.call_system("org.freedesktop.login1", "/org/freedesktop/login1",
                                   "org.freedesktop.login1.Manager", "ListInhibitors", "", [], cb=done)

    @Slot(str)
    def setSleepMode(self, mode):
        self.shell.settings.set("power.sleep_mode", "suspend" if mode == "suspend" else "screen_off")

    @Slot(int)
    def setIdleMinutes(self, m):
        self.shell.settings.set("power.idle_minutes", int(m))

    @Slot()
    def cycleIdle(self):
        cur = self.idleMinutes
        i = IDLE_CHOICES.index(cur) if cur in IDLE_CHOICES else IDLE_CHOICES.index(30)
        self.setIdleMinutes(IDLE_CHOICES[(i + 1) % len(IDLE_CHOICES)])

    @Slot(bool)
    def setWelcomeBack(self, on):
        self.shell.settings.set("power.welcome_back", bool(on))

    @Slot()
    def cycleWelcomeSeconds(self):
        cur = self.welcomeSeconds
        i = WELCOME_CHOICES.index(cur) if cur in WELCOME_CHOICES else WELCOME_CHOICES.index(30)
        self.shell.settings.set("power.welcome_seconds", WELCOME_CHOICES[(i + 1) % len(WELCOME_CHOICES)])

    @Slot()
    def cycleMode(self):
        self.setSleepMode("suspend" if self.sleepMode == "screen_off" else "screen_off")

    # --- power on after power loss (Macs on smart plugs): /etc/faction/power-restore, applied at boot ---
    @Slot(bool)
    def setRestore(self, on):
        """Root-owned file: ask org.faction.Power.SetPowerRestore (system bus); fall back to pkexec helper."""
        def check():
            self._restore = POWER_RESTORE_FILE.exists() if not self.shell._mock else on
            self.restoreChanged.emit()
            if self._restore != on:
                self.toast.emit("Power", "Couldn't change the setting", "warning")

        def done(res, err):
            if err or res is False:
                if _run(["pkexec", "faction-power-restore", "on" if on else "off"]):
                    QTimer.singleShot(2500, check)
                    return
            check()
        self.shell.bus.call("Power", "SetPowerRestore", on, cb=done)


class Clock(QObject):
    """Time zone + clock text. org.faction.Clock (root) changes the zone; the shell re-reads it with
    time.tzset() so the top bar follows at once (Qt caches the zone, so the text is formatted here)."""
    infoChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._info = {}

    info = _prop("QVariantMap", "_info", infoChanged)

    @Slot(result=str)
    def text(self):
        time.tzset()
        return time.strftime("%I:%M %p").lstrip("0")

    @Slot()
    def refresh(self):
        def done(res, err):
            self._info = res if isinstance(res, dict) else {}
            self.infoChanged.emit()
        self.bus.call_json("Clock", "Info", cb=done, default=None)

    @Slot()
    def nextZone(self):
        zones = self._info.get("zones") or []
        if not zones:
            return
        cur = self._info.get("timezone")
        zone = zones[(zones.index(cur) + 1) % len(zones)] if cur in zones else zones[0]

        def done(res, err):
            if err or res is False:
                self.toast.emit("Time zone", "Couldn't change it", "warning")
            self.refresh()
            self.infoChanged.emit()
        self.bus.call("Clock", "SetTimezone", zone, cb=done)

    @Slot(bool)
    def setNtp(self, on):
        self.bus.call("Clock", "SetNtp", on, cb=lambda r, e: self.refresh())


class InputWatcher(QObject):
    """App-wide filter: keeps the idle clock fresh, turns the power key into Sleep, and while the screen is
    off wakes on any key/pointer/touch event and swallows that press (and its release)."""

    def __init__(self, power, parent=None):
        super().__init__(parent)
        self.power = power
        from PySide6.QtCore import QEvent, Qt
        E = QEvent.Type
        self._press = {E.KeyPress, E.MouseButtonPress, E.MouseMove, E.TouchBegin, E.Wheel}
        self._release = {E.KeyRelease, E.MouseButtonRelease, E.TouchEnd}
        self._keyPress = E.KeyPress
        self._power_keys = {Qt.Key_PowerOff, Qt.Key_Sleep, Qt.Key_Suspend, Qt.Key_Hibernate}
        self._ok_keys = {Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space}
        self._click = {E.MouseButtonPress, E.TouchBegin}

    def eventFilter(self, obj, ev):
        t, p = ev.type(), self.power
        if t in self._press:
            p.touch()
            if p.screenOff:
                p.wake()
                return True
            if p.welcoming:                     # Welcome back owns every input: OK continues, Power resends On
                if t == self._keyPress and not ev.isAutoRepeat():
                    if ev.key() in self._ok_keys:
                        p.confirmWake()
                    elif ev.key() in self._power_keys:
                        p.sleep()
                elif t in self._click:
                    p.confirmWake()
                return True
            if p.askingStillWatching:           # "Still watching?": OK plays on, Power sleeps now
                if t == self._keyPress and not ev.isAutoRepeat():
                    if ev.key() in self._ok_keys:
                        p.confirmWatching()
                    elif ev.key() in self._power_keys:
                        p.sleep()
                elif t in self._click:
                    p.confirmWatching()
                return True
            if t == self._keyPress and ev.key() in self._power_keys:
                if not ev.isAutoRepeat():
                    p.sleep()
                return True
            if p.swallowing:
                return True
        elif t in self._release and (p.screenOff or p.swallowing or p.welcoming or p.askingStillWatching):
            return True
        return False


def inhibited(result):
    """ListInhibitors -> a(ssssuu) [what, who, why, mode, uid, pid]: any 'idle' blocker means video is playing."""
    def walk(x):
        if isinstance(x, (list, tuple)):
            if len(x) >= 4 and all(isinstance(i, str) for i in x[:4]):
                yield x
            else:
                for i in x:
                    yield from walk(i)
    return any("idle" in str(r[0]) and str(r[3]) == "block" for r in walk(result))


VOLUME_STEP = 5          # percent per press
_SINK = "@DEFAULT_AUDIO_SINK@"


def parse_wpctl_volume(out: str):
    """'Volume: 0.45 [MUTED]' -> (45, True); None if it can't be read."""
    parts = (out or "").split()
    if len(parts) < 2 or parts[0] != "Volume:":
        return None
    try:
        level = round(float(parts[1]) * 100)
    except ValueError:
        return None
    return max(0, min(100, level)), "[MUTED]" in parts


class Volume(QObject):
    """System (PipeWire) output volume, driven by the remote's volume buttons from anywhere.

    Why this exists: inputd turns the remote's volume buttons into KEY_VOLUMEUP/DOWN/MUTE on its
    virtual keyboard. On the Desktop, Plasma owns those keys and changes the system volume. In the TV
    session nothing did: gamescope and the shell ignored them, so only an app that handles them itself
    (mpv, its own player volume) reacted. The shell now listens to inputd's Action signal on the system
    bus, which arrives whatever app is focused, and sets the default sink with wpctl."""
    changed = Signal()
    toast = Signal(str, str, str)
    _result = Signal(object)

    def __init__(self, mock: bool = False, runner=None, parent=None):
        super().__init__(parent)
        from concurrent.futures import ThreadPoolExecutor
        self._mock = mock
        self._runner = runner or self._wpctl
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faction-volume")   # presses stay in order
        self._level, self._muted = 50, False
        self._known = mock              # read the real level at least once before showing a number
        self._ok = True
        self._result.connect(self._apply)

    level = _prop(int, "_level", changed)
    muted = _prop(bool, "_muted", changed)
    known = _prop(bool, "_known", changed)

    @staticmethod
    def _wpctl(args):
        import subprocess
        exe = shutil.which("wpctl")
        if not exe:
            raise FileNotFoundError("wpctl")
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=3).stdout

    def _submit(self, cmds):
        if self._mock:
            return
        def work():
            try:
                for c in cmds:
                    self._runner(c)
                return parse_wpctl_volume(self._runner(["get-volume", _SINK]))
            except Exception as e:      # no wpctl / no PipeWire in this session (greeter user)
                log.info("volume: %s", e)
                return None
        fut = self._pool.submit(work)
        fut.add_done_callback(lambda f: self._result.emit(f.result()))

    @Slot(object)
    def _apply(self, res):
        if res is None:
            if self._ok:
                self._ok = False
                log.warning("volume: couldn't read the system volume (wpctl)")
            return
        self._ok, self._known = True, True
        self._level, self._muted = res
        self.changed.emit()

    def refresh(self):
        self._submit([])

    def press(self, action: str) -> bool:
        """vol_up / vol_down / mute. Updates the level at once (the HUD follows the button without
        waiting for wpctl), then corrects it from PipeWire. Returns False for other actions."""
        if action == "vol_up":
            self._level, self._muted = min(100, self._level + VOLUME_STEP), False
            cmds = [["set-mute", _SINK, "0"], ["set-volume", "-l", "1.0", _SINK, f"{VOLUME_STEP}%+"]]
        elif action == "vol_down":
            self._level = max(0, self._level - VOLUME_STEP)
            cmds = [["set-volume", _SINK, f"{VOLUME_STEP}%-"]]
        elif action == "mute":
            self._muted = not self._muted
            cmds = [["set-mute", _SINK, "toggle"]]
        else:
            return False
        self.changed.emit()
        self._submit(cmds)
        return True

    @Slot(int)
    def setLevel(self, pct):
        """Settings slider / phone remote: jump straight to a level."""
        pct = max(0, min(100, int(pct)))
        self._level, self._muted = pct, False
        self.changed.emit()
        self._submit([["set-mute", _SINK, "0"], ["set-volume", _SINK, f"{pct / 100:.2f}"]])


class Shell(QObject):
    toast = Signal(str, str, str)
    navigate = Signal(str)
    showImage = Signal("QVariantMap")
    homeChanged = Signal()
    resultsChanged = Signal()
    results = _prop("QVariantList", "_results", resultsChanged)
    searchStatus = _prop(str, "_search_status", resultsChanged)
    gamesChanged = Signal()
    settingsChanged = Signal()
    quitRequested = Signal()
    button = Signal(str, str)            # raw gamepad button (passkeys): a b x y lb rb up down left right guide...
    remoteAction = Signal(str, str)      # org.faction.Input.Action passthrough (swipe:*, etc.)
    installPrompt = Signal(str, bool)   # Install now: what it closes (text), whether a game is among them
    desktopPicker = Signal("QVariantList", bool)   # desktop environments to choose from (first Switch to Desktop, or Settings)
    toastOverApp = Signal(str, str, str)  # a notification while an app is in front: drawn in the overlay window
    volumeHud = Signal(bool)             # show the volume HUD; True = over a running app (overlay window)

    def __init__(self, bus, tier: str, use_mock: bool, providers, pins_file=None, greeter=False,
                 safe_mode=False, parent=None):
        super().__init__(parent)
        self.bus, self._tier, self._mock = bus, tier, use_mock
        self._greeter, self._safe = greeter, safe_mode
        self.providers = providers
        self._overlay_wid = 0                    # X id of the window drawn over running apps
        self._overlay_shown = False
        self._home_at = -1e9
        self._home_seq = 0                       # every Home press; a reply for an older one is stale
        self._recents: list = []
        self._recents_shown = False
        self._launches = Launches()
        self._pending_launch = ("", True)       # (launch key, was already open) of the newest launch
        self._prewarm_pid = 0
        self._sound_applied = False
        self._prewarm_timer = QTimer(self)
        self._prewarm_timer.setInterval(self.PREWARM_EVERY_MS)
        self._prewarm_timer.timeout.connect(self._prewarm)
        self._home_up_at = None
        self._preload_busy = False
        self._preload_timer = QTimer(self)
        self._preload_timer.setInterval(self.PRELOAD_EVERY_MS)
        self._preload_timer.timeout.connect(self._preload)
        self._android_direct = False    # Android was opened from an app's own tile (launchAndroid)
        self._android_app = ""          # ... and which app (package)
        self._android_app_seen = False  # ... and it has been on screen since (_android_back_out)
        self._android_show_seq = 0      # pending "show Android once the app is up" (launchAndroid)
        self._android_opened: list[str] = []   # apps opened from their tiles in this Android, newest first
        self._android_home_used = False        # Android itself (Android Apps tile) was opened too
        self._launch_icon = ""
        self._android_setup = None      # QProcess while faction-waydroid.service starts (first: ~1 GB)
        self._pads = None
        self._pad_timer = None
        self.settings = Settings(self)
        self.apps = Apps(bus, tier, pins_file if pins_file is not None else (paths.PINS if paths else None), self)
        self.media = Media(bus, self)
        self.devices = Devices(bus, self)
        self.prompts = Prompts(bus, self)
        self.remote = Remote(bus, self)
        self.updates = Updates(bus, self)
        self.osk = Osk(bus, self)
        self.modes = Modes(self, self)
        self.power_ = Power(self, parent=self)
        self.clock = Clock(bus, self)
        from .player import Player
        self.player = Player(use_mock, self)
        from .pip import Pip, APP_ID as PIP_APP
        self.pip = Pip(parent=self)
        self.pip.expandRequested.connect(self.switchToApp)
        self._pip_app = PIP_APP
        self._hook_freezing()
        self._front_id = None                     # app on screen at the last pad-routing poll
        self._pip_at = -1e9
        self.volume = Volume(mock=use_mock, parent=self)
        self._volume_pending = False
        self.volume.changed.connect(self._volume_read)
        from .network import Network
        self.network = Network(bus, use_mock, self)
        from .jellyfin_ctl import JellyfinCtl
        self.jellyfin = JellyfinCtl(use_mock, self)
        self.jellyfin.signedIn.connect(self.refreshLibraries)
        self.livetv = LiveTv(self, self)
        self.store = Store(bus, self)
        self.store.attach_apps(self.apps)
        self.apps.retry_install = self.store.install
        self.app_updates = AppUpdates(self, self)
        self.store.attach_updates(self.app_updates)
        self.apps.appsChanged.connect(self.app_updates._rebuild)
        for o in (self.media, self.devices, self.prompts, self.remote, self.updates, self.modes, self.power_,
                  self.player, self.livetv, self.clock, self.jellyfin, self.store, self.app_updates):
            o.toast.connect(self.toast)
        self.media.problem.connect(lambda t, b: self.prompts.ask(
            json.dumps({"title": t, "body": b, "icon": "warning", "options": ["Close"]}), lambda _r: None))
        self.network.message.connect(lambda m: self.toast.emit("Network", m, "wifi"))
        self._jf_rows: list = []
        self._live_rows: list = []
        self._live_timer = QTimer(self)          # "On now" moves on: refresh the row every 5 minutes
        self._live_timer.setInterval(5 * 60 * 1000)
        self._live_timer.timeout.connect(self.refreshLiveRow)
        self._games: list = []
        self._results = []
        self._search_status = ""
        self._search_id = 0
        self._home: list = []
        from .androidrecs import AndroidRecs
        self.android_recs = AndroidRecs(enabled=tier == "full" and not use_mock and not greeter, parent=self)
        self.android_recs.changed.connect(self._build_home)
        self.android_recs.changed.connect(self.androidRowsChanged)
        self.settings.valuesChanged.connect(self._build_home)
        self.apps.pinsChanged.connect(self._build_home)
        self.apps.appsChanged.connect(self._build_home)
        self.media.itemsChanged.connect(self._build_home)
        self.media.volumesChanged.connect(self._build_home)
        self.settings.valuesChanged.connect(self.settingsChanged)
        from .profiles import Profiles, Changelog
        self.profiles = Profiles(bus, greeter, parent=self)
        self.profiles.toast.connect(self.toast)
        self.toast.connect(self._route_toast)
        from .notiflog import NotificationLog, default_path
        self.notifications = NotificationLog(None if use_mock or greeter else default_path(), self)
        self.toast.connect(self.notifications.add)
        self.changelog = Changelog(self.settings, use_mock, parent=self)
        bus.factionSignal.connect(self._on_input)
        self._failed_at = {}
        if hasattr(bus, "callFailed"):
            bus.callFailed.connect(self._call_failed)
        if tier == "full" and not use_mock and not greeter:
            self._start_pad_routing()

    def _start_pad_routing(self):
        """Gamepads go to the app/game on screen, and back to the TV UI when it is in front
        (faction.games.padroute). Polled: a game can end or come forward without telling us."""
        try:
            from faction.games.padroute import PadRouter
        except Exception as e:
            log.info("pad routing unavailable: %s", e)
            return
        self._pads = PadRouter(
            lambda mode: self.bus.call(
                "Input", "SetProfile", mode,
                cb=lambda _r, err: err and log.warning("Input.SetProfile(%s) failed: %s", mode, err)),
            lambda on: self.bus.call(
                "Input", "SetTouchPointer", bool(on),
                cb=lambda _r, err: err and log.warning("Input.SetTouchPointer(%s) failed: %s", on, err)))
        self._pad_timer = QTimer(self)
        self._pad_timer.setInterval(700)
        self._pad_timer.timeout.connect(self._route_pads)
        self._pad_timer.start()
        self._route_pads()

    frontChanged = Signal()
    # An app owns the screen: Faction's own UI is hidden behind it, so its ambient animation stops
    # (it kept ~25% of a core busy on the 2015 MacBook while Android or a video played).
    appInFront = Property(bool, lambda s: s._front_id is not None, notify=frontChanged)

    def _set_front(self, aid):
        if aid != self._front_id:
            self._front_id = aid
            self.frontChanged.emit()

    def _route_pads(self):
        if self._pads is not None:
            self._pad_ticks = getattr(self, "_pad_ticks", 0) + 1
            if self._pad_ticks % 40 == 0:
                self._pads.resync()

            # Both routes must use the same view of the foreground app.
            tick = self._pad_ticks

            def route(aid):
                if tick <= getattr(self, "_last_pad_reply", 0):
                    return
                self._last_pad_reply = tick
                self._mouse_follow(aid)
                self._set_front(aid)
                self._pip_follow(aid)
                browser_app = any(a.get("kind") == "website" and aid == "app:" + a["id"]
                                  for a in self.apps.apps) if aid and aid.startswith("app:") else False
                # Fallback to the old behavior (Home also reaches Android, Back lands on its
                # launcher): setting android.apps_own = false.
                android_app = aid == "builtin:waydroid" and self._android_direct \
                    and self.settings._values.get("android.apps_own") is not False
                self._pads.update("builtin:browser" if browser_app else aid, self._overlay_shown, android_app)
                if android_app and not self._overlay_shown:
                    self._android_back_out()
                browser_active = (browser_app or aid == "builtin:browser") and not self._overlay_shown
                if self.bus.is_live("Remote") and (browser_active != getattr(self, "_phone_browser_active", None)
                                                   or tick % 40 == 0):
                    self._phone_browser_active = browser_active
                    self.bus.call("Remote", "SetBrowserActive", browser_active)
                self._pads.update_touch(aid, self._overlay_shown)

            self.providers.front_app_id(route)

    def _android_back_out(self):
        """An Android app opened from its own tile is its own app: when it leaves the screen inside
        Android (Back on its first screen, or it closed or crashed), Android's launcher would come up
        in its place. Faction's Home comes up instead, as for any other app. Seen through
        waydroid-setup's top-app file; only after the app itself was on screen since it was opened,
        so Android's launcher showing while it boots or switches doesn't count."""
        try:
            home, top = ANDROID_HOME_PKG.read_text().strip(), ANDROID_TOP_PKG.read_text().strip()
        except OSError:
            return
        if not home or not top:
            return
        if top != home:
            self._android_app_seen = True
            return
        if not self._android_app_seen:
            return
        self._android_app_seen = False
        pkg = self._android_app
        log.info("Android app %s left the screen (Back on its first screen, or it closed): Faction's Home", pkg)
        self._android_opened = [p for p in self._android_opened if p != pkg]
        self._android_direct = False
        self._go_home()

    def _mouse_follow(self, aid):
        """Mouse mode belongs to the app it was turned on in: another app coming to the front (a
        game must get its controller back), or a menu opening over it, turns it off."""
        prev = getattr(self, "_mouse_seen", (aid, self._overlay_shown))
        self._mouse_seen = (aid, self._overlay_shown)
        if not self.devices.mouseMode:
            return
        if aid != prev[0] or (self._overlay_shown and not prev[1]):
            self.bus.call("Input", "EndMouseMode")

    PIP_GRACE_S = 2.5        # Home just started picture-in-picture: YouTube may still read as in front

    def _pip_follow(self, aid):
        """An app came to the front while picture-in-picture shows: YouTube itself = just hide it;
        anything else = close it (pause), so YouTube doesn't keep playing unseen behind a game."""
        if not aid or not self.pip.active or time.monotonic() - self._pip_at < self.PIP_GRACE_S:
            return
        if aid == self._pip_app:
            self.pip.stop()
        else:
            self.pip.close()

    def _call_failed(self, what, err):
        now = time.monotonic()
        if now - self._failed_at.get(what, -1e9) < 30:
            return
        self._failed_at[what] = now
        self.toast.emit("That didn't work", _short(err), "warning")

    launching = Signal(str)                  # app name: show "Opening …" until it appears
    launchIconChanged = Signal()
    # Picture of the app being opened (file path), shown with "Opening …"; "" = none
    launchIcon = Property(str, lambda s: s._launch_icon, notify=launchIconChanged)

    def _set_launch_icon(self, item):
        icon = (item or {}).get("icon") or ""
        icon = icon if icon.startswith(("/", "file://")) else ""
        if icon != self._launch_icon:
            self._launch_icon = icon
            self.launchIconChanged.emit()
    recentsChanged = Signal()
    recentsRequested = Signal()              # double-tap Home: show what's open
    recentsClose = Signal()                  # Home while recents is showing
    HOME_DOUBLE_S = 0.6
    gameOverlay = Signal("QVariantList", bool)   # Guide while a game runs -> [{id,label}], over the app?
    appOverlayChanged = Signal()
    appOverlayClose = Signal()                   # Home while a menu is open over the app
    appOverlayDismiss = Signal()                 # close those menus and leave the app behind the shell

    def _on_input(self, comp, member, args):
        if comp != "Input" or len(args) < 2:
            return
        if member == "Action" and args[0] in ("tv_on", "tv_off"):
            self.power_.tvSent(args[0] == "tv_on")    # the remote's own IR Power press, already sent
            return
        if member in ("Action", "Button"):
            self.power_.touch()
            if self.power_.screenOff:
                self.power_.wake()              # any button on any device wakes it; the press is swallowed
                return
            if self.power_.welcoming:           # Welcome back: OK continues, Power resends On, the rest waits
                if member == "Action" and args[0] == "power":
                    self.power_.sleep()
                elif member == "Action" and args[0] == "select":
                    self.power_.confirmWake()
                return
            if self.power_.askingStillWatching:  # OK plays on, Power sleeps now, the rest waits
                if member == "Action" and args[0] == "power":
                    self.power_.sleep()
                elif member == "Action" and args[0] in ("select", "play_pause"):
                    self.power_.confirmWatching()
                return
            if self.power_.swallowing:          # second copy of a wake/OK press
                return
            if member == "Action" and args[0] == "power":
                self.power_.sleep()
                return
            if member == "Action" and args[0] in ("vol_up", "vol_down", "mute"):
                self.volume.press(args[0])
                self._show_volume()
                return
        if member == "Action" and args[0] == "home" and not self._greeter:
            # inputd's press time as the bus thread saw it (see Bus._on_message); mocks send none
            now = args[2] if len(args) > 2 and isinstance(args[2], float) else time.monotonic()
            double = 0 <= now - self._home_at < self.HOME_DOUBLE_S
            self._home_at = -1e9 if double else now
            self._home_seq += 1
            if double:                          # Apple TV style: double-tap Home = recents
                self.openRecents()
            elif self._recents_shown:
                self.recentsClose.emit()
            elif self._overlay_shown:
                self.appOverlayClose.emit()     # Home with a menu open over the app: back to the app
            elif self._front_id == "builtin:waydroid" and not self._android_direct and android_in_app():
                # The same press reached Android as its Home key: Android goes to its own home
                # screen, and the next Home goes to Faction. If Android didn't move (frozen, or the
                # key never got there), Faction's Home happens anyway.
                seq = self._home_seq
                QTimer.singleShot(self.ANDROID_HOME_CHECK_MS, lambda: self._android_home_check(seq))
            else:
                self._go_home()
        if member == "Button":
            self.button.emit(args[0], args[1])
        elif member == "Action":
            a = args[0]
            if a in ("mode_switch", "quick_menu") or a.startswith("switch:"):
                self.modes.on_action(a)
                return
            if a.startswith("launch:") and not self._greeter:
                self.launchApp(a.split(":", 1)[1])
            if a in ("play_pause", "next", "prev") and not self._greeter and self._media_keys_ours():
                if not (self.player.kind != "video" and self.pip.remote(a)):
                    self.player.remote(a)
            self.remoteAction.emit(a, args[1])

    ANDROID_HOME_CHECK_MS = 1500

    def _android_home_check(self, seq):
        if seq == self._home_seq and self._front_id == "builtin:waydroid" and not self._android_direct \
                and android_in_app():
            log.info("Android didn't go to its home screen after Home: going to Faction's")
            self._go_home()

    def _go_home(self):
        if self._front_id == self._pip_app and not self._greeter:
            self._pip_at = time.monotonic()
            self.pip.start()            # YouTube video keeps playing in a corner of Home
        self._set_front(None)
        seq = self._home_seq
        self.providers.game_overlay(lambda acts, over: self._guide(acts, over, seq),
                                    over_ok=self.appOverlayReady)

    def _media_keys_ours(self) -> bool:
        """Remote play/pause drives our player when our video is up (its mpv ignores the key) or
        Faction itself is in front. With another app in front (YouTube, a game) the key is theirs;
        music playing behind it is paused from the quick menu (hold Home) or the top bar."""
        if self.player.kind == "video":
            return True
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.focusWindow() is not None

    tier = Property(str, lambda s: s._tier, constant=True)
    lite = Property(bool, lambda s: s._tier == "lite", constant=True)
    mock = Property(bool, lambda s: s._mock, constant=True)
    greeter = Property(bool, lambda s: s._greeter, constant=True)
    safeMode = Property(bool, lambda s: s._safe, constant=True)
    version = Property(str, lambda s: __import__("faction_shell").__version__, constant=True)
    home = _prop("QVariantList", "_home", homeChanged)
    games = _prop("QVariantList", "_games", gamesChanged)
    reduceMotion = Property(bool, lambda s: bool(s.settings._values.get("ui.reduce_motion")), notify=settingsChanged)

    @Slot()
    def start(self):
        """Fill everything; called right after the first frame so boot isn't blocked."""
        self.profiles.refresh()
        self.devices.refresh()
        self.power_.start()
        self.volume.refresh()
        if self._greeter:
            return
        self.apps.refresh()
        self.app_updates.refresh()
        self.media.refresh()
        self.devices.refresh()
        self.updates.refresh()
        self.clock.refresh()
        self.network.start()
        self.refreshLibraries()
        self.refreshLiveRow()
        self._live_timer.start()
        self._build_home()

    @Slot()
    def refreshLibraries(self):
        self.providers.jellyfin_rows(self._got_jf)
        if self._tier == "full":
            self.providers.games(self._got_games, refresh_art=True)

    @Slot()
    def refreshLiveRow(self):
        self.providers.livetv_rows(self._got_live)

    def _got_live(self, rows):
        rows = rows or []
        if rows != self._live_rows:
            self._live_rows = rows
            self._build_home()

    def _got_jf(self, rows):
        self._jf_rows = rows or []
        self._build_home()

    def _got_games(self, games):
        self._games = games or []
        self.app_updates.set_games(self._games)
        self.gamesChanged.emit()
        self._build_home()

    @Slot(str)
    def search(self, term):
        self._search_id += 1
        request = self._search_id
        term = term.strip()
        self._results = []
        self._search_status = ""
        if not term:
            self.resultsChanged.emit()
            return
        key = term.casefold()
        for label, items in (("App", self.apps.apps), ("Game", self._games)):
            for item in items:
                if key in (item.get("name") or item.get("title") or "").casefold():
                    self._results.append(dict(item, searchSource=label))
        pending = {"Media", "Jellyfin"}
        failed = []
        self._search_status = "Searching…"
        self.resultsChanged.emit()

        def receive(source, items):
            if request != self._search_id:
                return
            pending.remove(source)
            if items is None:
                failed.append(source)
            for item in items or []:
                hit = dict(item, searchSource=source, subtitle=item.get("subtitle") or item.get("kind") or "")
                if source == "Media":
                    hit["action"] = {"type": "media"}
                self._results.append(hit)
            self._search_status = "Searching…" if pending else (
                ", ".join(failed) + " unavailable" if failed else
                "No matches" if not self._results else "")
            self.resultsChanged.emit()

        self.bus.call_json("Media", "Search", term, cb=lambda items, err: receive("Media", items))
        self.providers.jellyfin_search(term, lambda items: receive("Jellyfin", items))

    def _build_home(self):
        self.devices.app_actions = [{"action": "launch:" + a["id"], "label": "Open " + a.get("name", a["id"])}
                                    for a in self.apps._apps if a.get("id")]
        rows = []
        cont = [r for r in self._jf_rows if "continue" in r.get("id", "").lower()
                or r.get("title", "").lower().startswith("continue")]
        rest = [r for r in self._jf_rows if r not in cont]
        # Android's Watch Next joins Continue Watching; its apps' own rows follow the live rows.
        from .androidrecs import home_parts, merge_continue
        a_cont, a_watchlist, a_rows = home_parts(self.android_recs._data, self._android_names(),
                                                 self.settings._values)
        rows += merge_continue(cont, a_cont)
        pinned = self.apps.pinned_items()
        if pinned:
            rows.append({"id": "apps", "title": "Your apps", "style": "app", "items": pinned})
        rows += [dict(r, items=[dict(i, color=i.get("color") or mock.color_for(i.get("subtitle", "")))
                                for i in r.get("items", [])]) for r in self._live_rows]
        rows += a_rows + a_watchlist
        if self._games:
            rows.append({"id": "games", "title": "Games", "style": "poster", "items": self._games[:20]})
        rows += rest
        recent = [dict(i, color=mock.color_for(i.get("title", "")), action={"type": "media"})
                  for i in self.media._recent]
        if recent:
            label = next((v.get("label") for v in self.media._volumes if v.get("removable")), None)
            rows.append({"id": "usb", "title": f"On {label}" if label else "Recent media",
                         "style": "wide", "items": recent})
        if rows == self._home:
            return
        self._home = rows
        self.homeChanged.emit()

    def _android_names(self) -> dict[str, str]:
        return {a["action"]["package"]: a.get("name", "") for a in self.apps._apps
                if (a.get("action") or {}).get("type") == "android" and a["action"].get("package")}

    androidRowsChanged = Signal()

    @Property("QVariantList", notify=androidRowsChanged)
    def androidRows(self):
        """Every app row Android has (Settings > Apps > Android on Home)."""
        from .androidrecs import channels
        return channels(self.android_recs._data, self._android_names())

    @Slot(str, bool)
    def setAndroidRowShown(self, key, shown):
        hidden = [k for k in (self.settings._values.get("android.hidden_rows") or []) if k != key]
        self.settings.set("android.hidden_rows", hidden if shown else hidden + [key])

    @Slot("QVariantMap")
    def launch(self, item):
        self._set_launch_icon(item)
        action = item.get("action") or {}
        t = action.get("type")
        if t == "navigate":
            self.navigate.emit(action.get("page", "home"))
        elif t == "app":
            self.launchApp(action["id"], item.get("name", ""))
        elif t == "android":
            self.launchAndroid(action.get("package", ""), item.get("name", ""))
        elif t == "androidrec":
            # Watch Next / an app's row: open that very entry; with no link, just its app.
            self.launchAndroid(action.get("package", ""), action.get("app") or item.get("title", ""),
                               action.get("id", "") if action.get("openable") else "")
        elif t == "builtin":
            self._builtin(action.get("id"), item)
        elif t == "jellyfin":
            self.providers.jellyfin_play(action.get("item_id"))
        elif t == "game":
            self.providers.game_launch(item)
        elif t == "media":
            self.playMedia(item)
        elif t == "livetv":
            self.livetv.watch(action.get("channel", ""), [])
        else:
            log.info("no launcher for %s", item)

    @Slot()
    def cancelLaunch(self):
        """Back on the "Opening …" screen. An app that is only being brought back keeps running;
        one that is still starting is stopped, or it would take over the screen a few seconds later."""
        key, was_open = self._pending_launch
        self._pending_launch = ("", True)
        self._android_show_seq += 1             # an Android app being switched to: don't show it
        if not key or was_open:
            return
        pid = self._launches._started.pop(key, (0, 0))[0]
        if pid > 0:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        self.providers.cancel_launch(key)

    def _opening(self, key, name) -> bool:
        if self.providers.tracked(key):         # already open: the press brings it to the front
            self._pending_launch = (key, True)
            return False
        if self._launches.busy(key):
            self.toast.emit("Opening…", f"{name} is starting, give it a moment", "info")
            return True
        self._pending_launch = (key, False)
        return False

    def playMedia(self, item):
        """Music plays inside Faction (Player + Now Playing). Videos open in a full-screen mpv,
        launched like an app (under gamescope an untagged window stays hidden behind the shell),
        with an IPC socket so Player can pause/seek it and show it in the top bar."""
        if item.get("kind") == "image":
            self.showImage.emit(item)
            return
        path = item.get("path", "")
        name = item.get("title") or Path(path).name or "Media"
        if not self._mock and (not path or not os.access(path, os.R_OK)):
            log.warning("media not readable by this profile: %s", path)
            self.toast.emit("Can't play", "This profile can't read the file. Unplug the drive "
                            "and plug it back in.", "warning")
            return
        if item.get("kind") == "audio":
            queue, start = self.media.audio_queue(item)
            self.player.playQueue(queue, start)
            return
        from .player import video_ipc_path, video_input_conf
        sock = video_ipc_path()
        argv = Media.player_argv(path, ipc=sock, input_conf=video_input_conf())
        key = f"media:{path}"
        if self._opening(key, name):
            return
        if self._via_gamescope(key, name, argv):
            self.player.attachVideo(sock, item)
            return
        pid = _start(argv)
        if pid:
            self._launches.started(key, pid)
            self.launching.emit(name)
            self.player.attachVideo(sock, item)
            return
        self.toast.emit("Can't play", "mpv is not installed", "warning")

    def runPlayer(self, key, name, argv):
        """Start a full-screen player (mpv) like an app, so gamescope shows and focuses it."""
        if self._via_gamescope(key, name, argv):
            return
        pid = _start(argv)
        if pid:
            self._launches.started(key, pid)
            self.launching.emit(name)
            return
        self.toast.emit("Can't play", "mpv is not installed", "warning")

    def _via_gamescope(self, key, name, argv) -> bool:
        """Under gamescope only the focused, tagged app is shown. Launch through faction.games so
        its windows get tagged and focused (Guide button still brings the shell back)."""
        env = os.environ
        if self._mock or not (env.get("GAMESCOPE_WAYLAND_DISPLAY")
                              or env.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope"):
            return False
        if not shutil.which(argv[0]):
            return False
        if self.providers.tracked(key):         # open behind the shell: faction.games brings it forward
            self.providers.game_launch({"id": key, "title": name, "kind": "app", "source": "custom",
                                        "exec": list(argv)})
            return True
        self._launches.started(key, -1)
        self.providers.game_launch({"id": key, "title": name, "kind": "app", "source": "custom",
                                    "exec": list(argv)})
        self.launching.emit(name)
        return True

    @Slot(str, str)
    def launchApp(self, app_id, name=""):
        """Apps run in this profile's session (docs/USERS.md §4): `faction-pkg run <id>`.
        Built-in ids (faction.youtube, as saved by a remote-button assignment) open the built-in."""
        builtin = next((b for b in BUILTINS if b["id"] == app_id), None)
        if builtin:
            self.launch({**builtin, **({"name": name} if name else {})})
            return
        if app_id.startswith(ANDROID_TILE):     # an Android app tile (remote button, recents)
            item = next((a for a in self.apps._apps if a.get("id") == app_id), {})
            self._set_launch_icon(item)
            self.launchAndroid(app_id[len(ANDROID_TILE):], name or item.get("name", ""))
            return
        if not name:    # remote button: show the app's name, not its id
            name = next((a.get("name") for a in self.apps._apps if a.get("id") == app_id), "") or ""
        if self._opening(f"app:{app_id}", name or app_id):
            return
        if self._via_gamescope(f"app:{app_id}", name or app_id, ["faction-pkg", "run", app_id]):
            return
        pid = _start(["faction-pkg", "run", app_id])
        if pid:
            self._launches.started(f"app:{app_id}", pid)
            self.launching.emit(name or app_id)
            return
        self.bus.call("Packages", "Launch", app_id,
                      cb=lambda ok, err: (err or ok is False) and self.toast.emit(
                          "Couldn't open", name or app_id, "warning"))

    def _builtin(self, bid, item):
        if bid == "jellyfin":
            # Signed in: the library lives on Home (Continue Watching, Latest). Not yet: set it up.
            self.jellyfin.refresh()
            self.navigate.emit("home" if self.jellyfin.account else "jellyfin")
            return
        browser = ["faction-browser"] if shutil.which("faction-browser") else ["chromium-browser"]
        cmds = {
            "browser": [browser],
            "pluto-web": [browser + ["--app=" + LiveTv.WEB_URL]],
            # Dedicated app (browser/youtube): own Chromium instance with a TV identity, so
            # youtube.com/tv serves its TV interface instead of "get the YouTube app".
            "youtube": [["faction-youtube"], browser + ["--app=https://www.youtube.com/tv"]],
            # Paramount+ needs Widevine: faction-paramount installs Google Chrome on first use.
            "paramount": [["faction-paramount"]],
            "steam": [["steam", "-gamepadui"]],
            "waydroid": [[WAYDROID_LAUNCH]] if shutil.which("waydroid") else [],
        }.get(bid, [])
        name = item.get("name", bid)
        if cmds and self._opening(f"builtin:{bid}", name):
            return
        if bid == "waydroid":
            if not self.providers.tracked("builtin:waydroid"):
                self._android_opened = []
            self._android_direct = False    # Android's own home screen: Home goes there first
            self._android_home_used = True
            if not self._android_ready(item, cmds):
                return
        self._launch_builtin(bid, item, cmds)

    @Slot(str, str)
    @Slot(str, str, str)
    def launchAndroid(self, pkg, name="", entry=""):
        """Open one Android app from its own tile (entry: one Watch Next / app-row entry of it, from
        Home, opened instead of the app's start screen). Android runs as one window (builtin:waydroid):
        not running yet, it starts with this app in front; already running (behind Faction), the
        app is brought to the front inside it and the window is shown again. Home from here goes
        straight back to Faction, never to Android's home screen."""
        key, name = "builtin:waydroid", name or pkg
        if not pkg:
            return
        if self._mock or not shutil.which("waydroid") or not android_initialized():
            self.toast.emit("Not available", f"{name}: Android isn't set up", "warning")
            return
        was_open = self.providers.tracked(key)
        if self._opening(key, name):
            return
        if not was_open:                  # a fresh Android: nothing else is open in it
            self._android_opened, self._android_home_used = [], False
        self._android_direct, self._android_app = True, pkg
        self._android_app_seen = False      # _android_back_out: not on screen yet
        self._android_opened = [pkg] + [p for p in self._android_opened if p != pkg]
        if was_open:
            log.info("android tile %s: Android is open, switching it to the app", pkg)
            if self.settings._values.get("android.apps_own") is False:
                # Old way: window first (that also wakes Android), then the app; Android's home
                # screen or the last app shows until it switches.
                self._via_gamescope(key, name, [WAYDROID_LAUNCH])
                self._android_switch(pkg, entry)
                return
            # Faction's Opening screen stays up while Android, still behind it, switches to the app;
            # the window comes forward once the app is on screen (never Android's home screen).
            self._android_show_seq += 1
            seq = self._android_show_seq
            self.launching.emit(name)
            self.providers.android_thaw(self.ANDROID_SHOW_MAX_S + 5,
                                        lambda _ok: self._android_switch_then_show(seq, key, name, pkg, entry))
            return
        log.info("android tile %s: starting Android with it", pkg)
        argv = [WAYDROID_LAUNCH, "app", "open", pkg, entry] if entry else [WAYDROID_LAUNCH, "app", "launch", pkg]
        self._launch_builtin("waydroid", {"name": name}, [argv])

    ANDROID_SHOW_MAX_S = 12.0       # show it by then anyway (MacBook: the app came up ~7 s after the press)
    ANDROID_SHOW_POLL_MS = 150
    ANDROID_SHOW_SETTLE_MS = 250    # the app reports resumed a moment before its first frame

    def _android_switch(self, pkg, entry=""):
        """Ask the running Android for the app (or one Watch Next / app-row entry of it).
        Output goes into the Android log, next to the launcher's, for captures."""
        logf = str(_XDG_STATE / "faction" / "waydroid.log")
        if entry:    # one Watch Next / app-row entry (android-recs)
            _start(["sh", "-c", 'exec >>"$3" 2>&1; echo "=== $(date -Is) home: $0 open $1"; exec "$0" open "$1" "$2"',
                    ANDROID_RECS_TOOL, entry, pkg, logf])
        else:
            _start(["sh", "-c", 'exec >>"$2" 2>&1; echo "=== $(date -Is) tile: $0 launch $1"; exec "$0" launch "$1"',
                    ANDROID_APPS_TOOL, pkg, logf])

    def _android_switch_then_show(self, seq, key, name, pkg, entry):
        if seq != self._android_show_seq:
            return
        self._android_switch(pkg, entry)
        deadline = time.monotonic() + self.ANDROID_SHOW_MAX_S
        self._android_show_poll(seq, key, name, pkg, deadline)

    def _android_show_poll(self, seq, key, name, pkg, deadline):
        if seq != self._android_show_seq:
            return                          # cancelled (Back on the Opening screen) or another tile
        try:
            top = ANDROID_TOP_PKG.read_text().strip()
        except OSError:
            top = ""
        if top == pkg:
            QTimer.singleShot(self.ANDROID_SHOW_SETTLE_MS, lambda: self._android_show(seq, key, name, pkg, "on screen"))
        elif time.monotonic() >= deadline:
            self._android_show(seq, key, name, pkg, f"not seen after {self.ANDROID_SHOW_MAX_S:.0f} s (top {top or '?'})")
        else:
            QTimer.singleShot(self.ANDROID_SHOW_POLL_MS,
                              lambda: self._android_show_poll(seq, key, name, pkg, deadline))

    def _android_show(self, seq, key, name, pkg, why):
        if seq != self._android_show_seq:
            return
        self._android_show_seq += 1
        log.info("android tile %s: %s, showing Android", pkg, why)
        self._via_gamescope(key, name, [WAYDROID_LAUNCH])

    def _launch_builtin(self, bid, item, cmds):
        name = item.get("name", bid)
        for argv in cmds:
            if self._via_gamescope(f"builtin:{bid}", name, argv):
                return
            pid = _start(argv)
            if pid:
                self._launches.started(f"builtin:{bid}", pid)
                self.launching.emit(name)
                return
        self.toast.emit("Not available", f"{item.get('name', bid)} isn't installed", "warning")

    def _android_ready(self, item, cmds) -> bool:
        """Android needs root setup first (images, container: faction-waydroid.service). Run it here,
        not inside the launcher, so the first ~1 GB download and any failure show on screen instead
        of the tile silently doing nothing. True = ready, launch now; False = handled (async).
        First use asks Android TV or tablet Android (with the third-party notice); an install made
        before Android TV existed is offered the switch once."""
        if self._mock or not shutil.which("waydroid") or self.providers.tracked("builtin:waydroid"):
            return True     # not installed falls through to "isn't installed"; open = bring forward
        if self._android_setup is not None:
            self.toast.emit("Setting up Android", "Still downloading, it opens when it's ready", "info")
            return False
        flavor = android_flavor()
        if not flavor:
            self._ask_android("Set up Android TV?",
                              ANDROID_TV_NOTICE + " Download: about 1 GB.",
                              {"Set up Android TV": "tv", "Use tablet Android": "tablet", "Cancel": ""},
                              item, cmds)
            return False
        if flavor == "tablet" and not self.settings.get("android.tv_offered"):
            self._ask_android("Switch to Android TV?",
                              ANDROID_TV_NOTICE + " Your tablet Android apps are kept and come back if you switch back.",
                              {"Switch to Android TV": "tv", "Keep tablet Android": "tablet"},
                              item, cmds, remember=True)
            return False
        return True     # waydroid-launch starts the (already set up) container itself

    def _ask_android(self, title, body, options, item=None, cmds=None, remember=False):
        def answered(raw):
            try:
                choice = json.loads(raw).get("choice", "")
            except (ValueError, AttributeError):
                choice = ""
            flavor = options.get(choice, "")
            if not flavor:
                return                      # Cancel / Back: ask again next time
            if remember:
                self.settings.set("android.tv_offered", True)
            if flavor == android_flavor():
                if item is not None:
                    self._launch_builtin("waydroid", item, cmds)
                return
            self._android_setup_start(flavor, item, cmds)
        self.prompts.ask(json.dumps({"title": title, "body": body, "options": list(options)}), answered)

    def _android_setup_start(self, flavor, item=None, cmds=None):
        """Start the root unit that downloads the flavor's images, then open Android (if a tile
        was pressed). flavor "" = plain setup (faction-waydroid.service)."""
        unit = f"faction-waydroid-flavor@{flavor}.service" if flavor else "faction-waydroid.service"
        name = ANDROID_NAMES.get(flavor, "Android")
        self.toast.emit(f"Setting up {name}", "Downloading Android (about 1 GB). "
                        + ("It opens when it's ready." if item is not None else "It's ready when this finishes."), "info")
        proc = QProcess(self)
        proc.setProgram(shutil.which("systemctl") or "systemctl")
        proc.setArguments(["start", unit])

        def done(code, _status=None):
            if self._android_setup is not proc:     # errorOccurred and finished can both fire
                return
            self._android_setup = None
            err = bytes(proc.readAllStandardError()).decode(errors="replace")
            proc.deleteLater()
            self.androidChanged.emit()
            if code == 0:
                if item is not None:
                    self._launch_builtin("waydroid", item, cmds)
                else:
                    self.toast.emit(f"{name} is ready", "Open Android Apps to use it", "info")
            else:
                log.warning("%s failed (%s): %s", unit, code, err.strip())
                self.toast.emit("Android didn't start", android_failure(err), "warning")
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda _e: proc.state() == QProcess.NotRunning and done(-1))
        self._android_setup = proc
        self.androidChanged.emit()
        proc.start()

    androidChanged = Signal()
    androidFlavor = Property(str, lambda s: "" if s._mock else android_flavor(), notify=androidChanged)
    androidBusy = Property(bool, lambda s: s._android_setup is not None, notify=androidChanged)

    @Slot()
    def switchAndroid(self):
        """Settings > System > Android: switch between Android TV and tablet Android."""
        if self._mock or not shutil.which("waydroid"):
            self.toast.emit("Not available", "Android isn't installed", "warning")
            return
        if self._android_setup is not None:
            self.toast.emit("Setting up Android", "Still downloading", "info")
            return
        if self.providers.tracked("builtin:waydroid"):
            self.toast.emit("Android is open", "Close Android first, then switch", "info")
            return
        cur = android_flavor()
        if cur == "tv":
            self._ask_android("Switch to tablet Android?",
                              "Downloads the standard Waydroid image (about 1 GB). Your Android TV apps and "
                              "sign-ins are kept and come back if you switch back.",
                              {"Switch to tablet Android": "tablet", "Cancel": ""})
        else:
            self._ask_android("Switch to Android TV?" if cur else "Set up Android TV?",
                              ANDROID_TV_NOTICE + (" Your tablet Android apps are kept and come back if you "
                                                   "switch back." if cur else " Download: about 1 GB."),
                              {"Switch to Android TV" if cur else "Set up Android TV": "tv", "Cancel": ""},
                              remember=bool(cur))

    @Slot(str)
    def power(self, what):
        member = {"suspend": "Suspend", "reboot": "Reboot", "poweroff": "PowerOff"}.get(what)
        if not member:
            return
        if self._mock:
            self.toast.emit("Mock", f"Would {what}", "power")
            return
        self.bus.call_system("org.freedesktop.login1", "/org/freedesktop/login1",
                             "org.freedesktop.login1.Manager", member, "b", [False],
                             cb=lambda r, e: e and self.toast.emit("Power", e, "warning"))

    @Slot(bool)
    def requestDesktop(self, forcePicker):
        """Switch to Desktop, asking which desktop first if none was chosen yet (or forcePicker)."""
        def done(res, err):
            try:
                info = json.loads(res) if res and not err else None
            except ValueError:
                info = None
            if info is None:      # service unavailable: keep the old behaviour (default desktop)
                if not forcePicker:
                    self.switchToDesktop()
                else:
                    self.toast.emit("Desktop", err or "Desktop choice isn't available", "warning")
                return
            if info.get("chosen") and not forcePicker:
                self.switchToDesktop()
            else:
                self.desktopPicker.emit(info.get("options", []), not forcePicker)
        self.bus.call("Desktop", "Options", cb=done)

    @Slot(str, bool)
    def chooseDesktop(self, desktop, thenSwitch):
        """Save the choice. Image variants/layered desktops need a restart before they exist."""
        def done(res, err):
            try:
                info = json.loads(res) if res and not err else None
            except ValueError:
                info = None
            if info is None:
                self.toast.emit("Couldn't change desktop", str(err or "unknown error"), "warning")
                return
            if info.get("reboot_required"):
                self.toast.emit(info.get("name", "Desktop"), "Chosen. Restart to finish installing it, then switch to Desktop.", "desktop")
            elif thenSwitch:
                self.switchToDesktop()
            else:
                self.toast.emit(info.get("name", "Desktop"), "Desktop environment saved", "desktop")
        self.toast.emit("Desktop", "Setting up your choice. This can take a while.", "desktop")
        self.bus.call("Desktop", "Choose", desktop, cb=done)

    @Slot()
    def switchToDesktop(self):
        """SteamOS-style: mark next session 'desktop' and quit; faction-session relaunches into Plasma."""
        target = paths.NEXT_SESSION if paths else Path("/var/lib/faction/next-session")
        ok = False
        try:
            target.write_text("desktop\n")
            ok = True
        except OSError:
            ok = _run(["faction-session", "--next", "desktop"])
        if self._mock:
            self.toast.emit("Mock", "Would switch to desktop", "desktop")
            return
        if not ok:
            self.toast.emit("Can't switch", "Session helper missing", "warning")
            return
        self.quitRequested.emit()
        QTimer.singleShot(300, QCoreApplication.quit)

    # --- prewarm: recently used apps' files into the page cache while idle (src/faction/prewarm.py) ---
    PREWARM_FIRST_MS = 90_000          # after the first frame, once boot work has settled
    PREWARM_EVERY_MS = 45 * 60_000     # again later: big videos and games push the cache out

    def _hook_freezing(self):
        """Apps behind Faction are frozen (faction.games.ingame); tell it which must keep running."""
        try:
            from faction.games import ingame
        except Exception:
            return
        ingame.session().keep_running = self._keep_running

    def _keep_running(self, entry: dict, pids: set) -> str:
        """Called from the freezer's thread. Music, picture-in-picture: don't freeze."""
        pip = getattr(self, "pip", None)
        if pip is not None and entry.get("id") == self._pip_app and (pip._active or pip._starting):
            return "picture-in-picture"
        mp = getattr(getattr(self, "player", None), "_mpris", None)
        if mp is not None and mp.playing_pids() & set(pids):
            return "playing"
        if "kodi" in str(entry.get("id", "")).lower():
            from . import kodi
            if kodi.playing():
                return "playing"
        return ""

    def _prewarm(self):
        """Only when nothing runs in front and no game is open; faction-prewarm itself also stops on
        low memory, memory/IO pressure or a game starting, and skips what is still cached."""
        if self._mock or _alive(self._prewarm_pid):
            return

        def go(apps):
            if any(a.get("front") or a.get("kind", "app") == "game" for a in apps or []):
                return
            self._prewarm_pid = _start(["faction-prewarm"])
        self.providers.running_apps(go)

    # --- preload: Steam (and Android) started in the background after Home is up (src/faction/preload.py) ---
    PRELOAD_FIRST_MS = 30_000          # Home has settled; Steam starts at low priority
    PRELOAD_ANDROID_MS = 180_000       # second look, when Android may boot (after Steam has settled)
    PRELOAD_EVERY_MS = 10 * 60_000     # again later: Steam quit, Android dropped on low memory

    def _preload(self):
        if self._mock or self._preload_busy:
            return
        self._preload_busy = True
        since = time.monotonic() - (self._home_up_at or time.monotonic())

        def done(r):
            self._preload_busy = False
            if r:
                log.info("preload: %s", ", ".join(f"{k} {v}" for k, v in r.items()))
        self.providers.preload_tick(since, done)

    @Slot()
    def plymouthHandoff(self):
        """First frame is up: let plymouth go (keeps its last frame, we crossfade over it)."""
        if not self._prewarm_timer.isActive():
            QTimer.singleShot(self.PREWARM_FIRST_MS, self._prewarm)
            self._prewarm_timer.start()
        if self._home_up_at is None:
            self._home_up_at = time.monotonic()
            QTimer.singleShot(self.PRELOAD_FIRST_MS, self._preload)
            QTimer.singleShot(self.PRELOAD_ANDROID_MS, self._preload)
            self._preload_timer.start()
        up = os.environ.get("FACTION_SHELL_UP")
        if up:   # tells faction-session-tv the compositor + shell came up (no cage fallback)
            try:
                Path(up).touch()
            except OSError:
                pass
        if not self._sound_applied and not self._mock and not self._greeter:
            # System-wide volume leveling / EQ for this profile (src/faction/sound). Idempotent:
            # a shell restart finds the filter running and leaves the sound alone.
            self._sound_applied = True
            _start(["faction-sound", "apply"])
        for argv in (["faction-plymouth-handoff"], ["faction-plymouth-handoff"]):
            if _run(argv):
                return

    @Slot(str)
    def gameAction(self, action_id):
        self.providers.game_action(action_id)

    # --- menus over a running app (gamescope overlay window, see AppOverlayWindow.qml) ---
    def set_app_overlay(self, wid: int):
        """app.py: the overlay window's X id, once, before it is first shown."""
        self._overlay_wid = int(wid)
        self.providers.tag_overlay(self._overlay_wid)
        self.appOverlayChanged.emit()

    appOverlayReady = Property(bool, lambda s: bool(s._overlay_wid), notify=appOverlayChanged)

    @Slot(bool)
    def showAppOverlay(self, shown):
        self._overlay_shown = bool(shown)
        if self._overlay_wid:
            self.providers.show_overlay(self._overlay_wid, bool(shown))
        self._route_pads()           # the menu over the game takes the pad while it is open

    @Slot(bool, bool)
    def setAppOverlay(self, shown, focus):
        """Overlay window on screen (shown) and whether it takes the remote (focus). The volume HUD
        shows it without focus, so the app under it keeps its keys."""
        self._overlay_shown = bool(shown and focus)
        if self._overlay_wid:
            self.providers.show_overlay(self._overlay_wid, bool(shown), bool(focus))

    def _route_toast(self, title, body, icon):
        """Notifications go in the shell window; with an app in front that window is hidden behind it,
        so the overlay window shows a copy over the app (no input focus)."""
        if self.appOverlayReady and not self._greeter:
            self.providers.app_in_front(lambda front: front and self.toastOverApp.emit(title, body, icon))

    def _show_volume(self):
        if not self.volume._known:
            self._volume_pending = True   # first read still running: show once PipeWire answers
            return
        if not self.appOverlayReady:
            self.volumeHud.emit(False)
            return
        self.providers.app_in_front(lambda front: self.volumeHud.emit(bool(front)))

    def _volume_read(self):
        if self._volume_pending and self.volume._known:
            self._volume_pending = False
            self._show_volume()

    @Slot()
    def raiseShell(self):
        """Bring the shell in front of the app (it keeps running), for a menu entry that opens a shell page."""
        self.providers.focus_shell()

    # --- recents: double-tap Home (any remote or pad) lists what's open, like the Apple TV switcher ---
    recents = _prop("QVariantList", "_recents", recentsChanged)

    def _recent_item(self, e):
        app = None
        key = e.get("id", "")
        if key == "builtin:waydroid" and self._android_direct and self._android_app:
            # Opened from an Android app's own tile: show that app (Paramount+), not "Android Apps"
            app = next((a for a in self.apps._apps if a.get("id") == ANDROID_TILE + self._android_app), None)
            if app:
                e = dict(e, title=app["name"])
        if app is None and key.startswith("builtin:"):
            app = next((a for a in self.apps._apps if (a.get("action") or {}).get("id") == key[8:]), None)
        elif key.startswith("app:"):
            app = next((a for a in self.apps._apps if a.get("id") == key[4:]), None)
        title = e.get("title") or (app or {}).get("name") or key
        icon = (app or {}).get("icon") or e.get("icon") or ""
        file_icon = icon.startswith(("/", "file://"))
        return {"id": key, "title": title, "kind": e.get("kind", "game"), "front": bool(e.get("front")),
                "preview": e.get("preview") or "",
                "image": e.get("banner") or e.get("image") or (icon if file_icon else ""),
                "icon": icon if icon and not file_icon else ("gamepad" if e.get("kind", "game") == "game" else "apps"),
                "color": (app or {}).get("color") or mock.color_for(title)}

    def _android_recents(self, e) -> list[dict]:
        """Android is one window, but each app opened from its own tile is its own entry in open
        apps, and Android itself (its home screen) is another; the one on screen comes first."""
        front = bool(e.get("front"))
        apps = {a.get("id"): a for a in self.apps._apps}
        items = []
        for pkg in self._android_opened:
            app = apps.get(ANDROID_TILE + pkg)
            if not app:
                continue
            icon = app.get("icon") or ""
            file_icon = icon.startswith(("/", "file://"))
            items.append({"id": ANDROID_TILE + pkg, "title": app.get("name") or pkg, "kind": "app",
                          "front": front and self._android_direct and pkg == self._android_app,
                          "preview": "", "image": app.get("banner") or (icon if file_icon else ""),
                          "icon": "android" if file_icon or not icon else icon,
                          "color": app.get("color") or mock.color_for(pkg)})
        if self._android_home_used or not items:
            android = next((a for a in self.apps._apps if (a.get("action") or {}).get("id") == "waydroid"), {})
            items.append({"id": "builtin:waydroid", "title": android.get("name") or "Android Apps", "kind": "app",
                          "front": front and not (self._android_direct and items), "preview": e.get("preview") or "",
                          "image": "", "icon": "android", "color": android.get("color") or "#1f2a24"})
        items.sort(key=lambda r: not r["front"])
        return items

    @Slot()
    def openRecents(self):
        """Bring the shell forward (apps keep running), then show what's open."""
        if self._greeter:
            return
        self.appOverlayDismiss.emit()           # close menus over the app without resuming it

        def got(items):
            out = []
            for e in items:
                out += self._android_recents(e) if e.get("id") == "builtin:waydroid" else [self._recent_item(e)]
            if not any(e.get("id") == "builtin:waydroid" for e in items):
                self._android_opened, self._android_home_used = [], False   # Android is closed
            self._recents = out
            self.recentsChanged.emit()
            self.recentsRequested.emit()
        self.providers.focus_shell(lambda _r: self.providers.running_apps(got))

    @Slot(bool)
    def recentsShown(self, shown):
        self._recents_shown = bool(shown)

    @Slot(str)
    def switchToApp(self, app_id):
        if app_id.startswith(ANDROID_TILE):      # one app inside the Android window
            self.launchAndroid(app_id[len(ANDROID_TILE):])
            return
        if app_id == "builtin:waydroid" and self._android_direct:
            # Android itself, while one of its apps is in front: show its home screen
            self._android_direct = False
            _start([ANDROID_RECS_TOOL, "home"])

        def done(ok):
            if not ok:
                self.toast.emit("Already closed", "That app isn't open any more", "info")
                self._drop_recent(app_id)
        self.providers.switch_app(app_id, done)

    @Slot(str)
    def quitApp(self, app_id):
        if app_id.startswith(ANDROID_TILE) or app_id == "builtin:waydroid":
            pkg = app_id[len(ANDROID_TILE):] if app_id.startswith(ANDROID_TILE) else ""
            if pkg:
                self._android_opened = [p for p in self._android_opened if p != pkg]
            else:
                self._android_home_used = False
            self._drop_recent(app_id)
            if self._android_opened or self._android_home_used:
                # Others are still open in Android: close only this one, Android keeps running
                if pkg:
                    _start([ANDROID_RECS_TOOL, "stop", pkg])
                    if pkg == self._android_app:
                        self._android_direct = False
                return
            app_id = "builtin:waydroid"           # the last one: close Android
            self._android_direct = False
        self._drop_recent(app_id)
        self._launches._started.pop(app_id, None)
        self.providers.quit_app(app_id)

    def _drop_recent(self, app_id):
        self._recents = [r for r in self._recents if r.get("id") != app_id]
        self.recentsChanged.emit()

    def _guide(self, acts, over_app, seq=None):
        # The first tap of a double-tap asks for the game menu on a worker thread; if that answer
        # lands after the second tap it would pop the menu over the recents switcher. Drop it.
        if seq is not None and seq != self._home_seq:
            return
        if acts:
            self.gameOverlay.emit(acts, bool(over_app))

    @Slot()
    def enterSafeMode(self):
        """Back+Home held 10 s: restart the shell with customizations off."""
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "faction"
        try:
            state.mkdir(parents=True, exist_ok=True)
            (state / "safe-mode").write_text("1\n")
        except OSError as e:
            self.toast.emit("Safe Mode", str(e), "warning")
            return
        if self._mock:
            self.toast.emit("Safe Mode", "Would restart in Safe Mode", "warning")
            return
        QCoreApplication.exit(75)   # faction-session restarts the shell

    @Slot()
    def leaveSafeMode(self):
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "faction"
        try:
            (state / "safe-mode").unlink()
        except OSError:
            pass
        if not self._mock:
            QCoreApplication.exit(75)

    # ---- org.faction.Shell D-Bus handler ----
    UPDATE_TOAST_QUIET_S = 6 * 3600

    def notify(self, title, body, icon):
        # The updaters retry while Faction is busy and each retry says the same thing: show an
        # identical update toast once, not on every retry.
        if icon == "update":
            seen = self.__dict__.setdefault("_update_toasts", {})
            now = time.monotonic()
            if now - seen.get((title, body), -1e9) < self.UPDATE_TOAST_QUIET_S:
                return
            seen[(title, body)] = now
        self.toast.emit(title, body, icon)

    def show_osk(self, context):
        self.osk.show_external(context)

    def hide_osk(self):
        self.osk.hide()

    def prompt(self, spec, resolve):
        self.prompts.ask(spec, resolve)

    def switch_to_desktop(self):
        self.switchToDesktop()

    def can_reload(self, resolve):
        """Safe to restart the shell for a Faction update: nothing on screen but the shell."""
        resolve(not self.reload_blocker())

    def _open_apps(self) -> list[dict]:
        """Apps and games running behind (or in front of) Faction."""
        if self._mock:
            return []
        try:
            import faction.games as g
            return [e for e in g.running_apps() if isinstance(e, dict)] if g.available() else []
        except Exception:
            return []

    def reload_blocker(self) -> str:
        """Why a Faction update can't restart the shell now ("" = it can). Shown in Settings.

        Restarting the shell loses track of open apps, so with an app open the update waits until
        the TV is resting (screen off after the idle timeout, which never happens during a game or
        playback); the open apps are then closed first, like a console updating in rest mode.
        Games are never closed: with a game open (even frozen behind Home) the update waits."""
        if self.install_forced():
            return ""                   # the user pressed Install now and agreed to close things
        if self.pip.active:
            return "Picture-in-picture is on"
        open_ = self._open_apps()
        # Never close a game (it may be paused behind Home with unsaved progress): wait until it's
        # closed. Anything not marked as an app counts as a game.
        game = next((e for e in open_ if e.get("kind", "game") != "app"), None)
        if game is not None:
            return f"{game.get('title') or 'A game'} is open (installs after you close it)"
        if self.power_._off:
            return ""
        if self._front_id is not None or open_:
            title = next((e.get("title") for e in open_ if e.get("front")), None) or \
                (open_[0].get("title") if open_ else None) or \
                str(self._front_id or "").split(":")[-1].split(".")[-1].replace("-", " ").title()
            return f"{title or 'An app'} is open (installs once the screen turns off)"
        return ""

    RELOAD_ASLEEP = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "faction" / "reload-asleep"
    RELOAD_CLOSE_S = 4000           # ms for open apps to close before the shell restarts

    # --- Install now (Settings > Updates): the press is the user's go-ahead, no waiting for idle ---
    INSTALL_FORCE_S = 600
    _install_forced_until = 0.0

    def install_forced(self) -> bool:
        return time.monotonic() < self._install_forced_until

    @Slot(bool)
    def installUpdateNow(self, confirmed=False):
        """Install the downloaded Faction update now. Says first what it closes (and asks before
        closing a game); then closes it, pauses whatever plays and asks the updater to install."""
        open_ = self._open_apps()
        games = [e.get("title") or "a game" for e in open_ if e.get("kind", "game") != "app"]
        if not confirmed and (open_ or self.pip.active):
            names = [e.get("title") or "an app" for e in open_]
            if self.pip.active:
                names.append("picture-in-picture")
            text = f"Installing now closes {_join_names(names)}, then Faction restarts."
            if games:
                text += (f" {_join_names(games)} {'is a game' if len(games) == 1 else 'are games'}:"
                         " anything not saved is lost.")
            self.installPrompt.emit(text, bool(games))
            return
        self._install_forced_until = time.monotonic() + self.INSTALL_FORCE_S
        for e in open_:
            if e.get("id"):
                self.quitApp(e["id"])
        if self.pip.active:
            self.pip.close()
        _pause_all_media()
        self.toast.emit("Installing Faction update…", "Faction restarts in a moment", "download")
        log.info("Install now: closing %d app(s), then installing", len(open_))
        QTimer.singleShot(self.RELOAD_CLOSE_S if open_ else 500, self._install_now_call)

    def _install_now_call(self):
        def done(res, err):
            res = res if isinstance(res, dict) else {}
            if err or res.get("result") != "started":
                self._install_forced_until = 0.0
                if res.get("result") == "none":
                    self.toast.emit("Faction is up to date", "There's no downloaded update to install", "check")
                else:
                    self.toast.emit("Faction update didn't install",
                                    _short(err) if err else (res.get("message") or "The updater didn't answer"),
                                    "warning")
                self.updates.refresh()
        self.bus.call_json("Updater", "InstallNow", cb=done, default=None)

    def reload(self):
        if self._mock:
            return
        resting = self.power_._off
        if resting:                     # come back with the screen still off
            try:
                self.RELOAD_ASLEEP.parent.mkdir(parents=True, exist_ok=True)
                self.RELOAD_ASLEEP.write_text("1\n")
            except OSError:
                pass
        # reload_blocker() said yes: no games are open, only apps, closed while the TV rests.
        if self.install_forced():
            open_ = self._open_apps()   # Install now: the user agreed to close them, games too
        else:
            open_ = [e for e in self._open_apps() if e.get("kind") == "app"] if resting else []
        for e in open_:
            if e.get("id"):
                self.quitApp(e["id"])
        # Preloaded, never opened (Android): the new shell can't take it over, so close it; it is
        # preloaded again later.
        hidden = self.providers.hidden_apps()
        for app_id in hidden:
            self.providers.quit_app(app_id)
        open_ = open_ + [{"id": i} for i in hidden]
        if open_:
            log.info("closing %d open app(s) before restarting for an update", len(open_))
            QTimer.singleShot(self.RELOAD_CLOSE_S, lambda: QCoreApplication.exit(75))
        else:
            QCoreApplication.exit(75)   # faction-shell starts it again (new code)

    # Built-ins a background helper may open when it's done (faction-paramount after installing
    # Chrome). Not arbitrary apps: this is on the session bus.
    OPENABLE = frozenset({"faction.paramount"})

    def open_app(self, app_id, resolve):
        item = next((b for b in BUILTINS if b["id"] == app_id), None)
        busy = self._front_id is not None or self._overlay_shown or getattr(self, "_greeter", False)
        if item is None or app_id not in self.OPENABLE or busy:
            resolve(False)
            return
        self.launch(item)
        resolve(True)
