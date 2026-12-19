"""QObjects exposed to QML. Each talks to its daemon over D-Bus (faction_shell.bus)."""
from __future__ import annotations

import json
import logging
import os
import shutil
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
    exe = shutil.which(argv[0])
    if not exe:
        return False
    return QProcess.startDetached(exe, argv[1:])[0]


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

    @Slot(str, result="QVariant")
    def get(self, key):
        return self._values.get(key)


# --------------------------------------------------------------------------- Apps
BUILTINS = [
    {"id": "faction.browser", "name": "Browser", "icon": "browser", "color": "#3d7bff",
     "action": {"type": "builtin", "id": "browser"}},
    {"id": "faction.youtube", "name": "YouTube", "icon": "play", "color": "#ff3b3b",
     "action": {"type": "builtin", "id": "youtube"}},
    {"id": "faction.media", "name": "Media", "icon": "media", "color": "#25c7a8",
     "action": {"type": "navigate", "page": "media"}},
    {"id": "faction.steam", "name": "Steam", "icon": "gamepad", "color": "#1b2838", "tier": "full",
     "action": {"type": "builtin", "id": "steam"}},
    {"id": "faction.android", "name": "Android Apps", "icon": "android", "color": "#3ddc84", "tier": "full",
     "action": {"type": "builtin", "id": "waydroid"}},
    {"id": "faction.settings", "name": "Settings", "icon": "settings", "color": "#6b7280",
     "action": {"type": "navigate", "page": "settings"}},
]
DEFAULT_PINS = ["faction.youtube", "faction.browser", "faction.media", "faction.steam"]


class Apps(QObject):
    appsChanged = Signal()
    pinsChanged = Signal()

    def __init__(self, bus, tier, pins_file: Path | None, parent=None):
        super().__init__(parent)
        self.bus, self.tier = bus, tier
        self.pins_file = pins_file
        self._installed: list[dict] = []
        self._apps: list[dict] = []
        self._pins: list[str] = self._load_pins()
        bus.factionSignal.connect(self._on_signal)
        bus.availabilityChanged.connect(lambda c, up: c == "Packages" and up and self.refresh())
        self._rebuild()

    apps = _prop("QVariantList", "_apps", appsChanged)
    pins = _prop("QVariantList", "_pins", pinsChanged)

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
            if isinstance(res, list):
                self._installed = res
                self._rebuild()
        self.bus.call_json("Packages", "List", cb=done, default=[])

    def _rebuild(self):
        apps = [dict(b, builtin=True) for b in BUILTINS if b.get("tier", self.tier) == self.tier]
        for a in self._installed:
            apps.append({"id": a["id"], "name": a.get("name", a["id"]), "icon": a.get("icon", ""),
                         "banner": a.get("banner", ""), "color": mock.color_for(a["id"]),
                         "type": a.get("type", ""), "version": a.get("version", ""), "builtin": False,
                         "action": {"type": "app", "id": a["id"]}})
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
        if comp == "Packages" and member == "AppsChanged":
            self.refresh()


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

    @Slot("QVariantMap", result=str)
    def open(self, item):
        """Play video/audio in mpv. Returns 'image' when QML should show its viewer."""
        kind = item.get("kind")
        if kind == "image":
            return "image"
        path = item.get("path", "")
        if not _run(["mpv", "--fs", "--force-window=yes", "--input-default-bindings=yes", path]):
            self.toast.emit("Can't play", "mpv is not installed", "warning")
        return "player"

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
    for src, h in hold.items():
        act = h.get("action") if isinstance(h, dict) else h
        if act:
            cur.setdefault(act, []).append("hold " + _pretty_code(src))
    rows = []
    for c in list(catalog) + list(app_actions):
        a = c.get("action")
        if not a:
            continue
        rows.append({"action": a, "label": c.get("label", a), "buttons": ", ".join(cur.get(a, [])),
                     "system": a in ("mode_switch", "switch:tv", "switch:steam", "switch:desktop", "quick_menu")})
    return rows


_PAD = {"BTN_SOUTH": "A", "BTN_EAST": "B", "BTN_WEST": "X", "BTN_NORTH": "Y", "BTN_TL": "LB", "BTN_TR": "RB",
        "BTN_MODE": "Guide", "BTN_START": "Menu", "BTN_SELECT": "View", "BTN_THUMBL": "Left stick click",
        "BTN_THUMBR": "Right stick click"}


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
    devices = _prop("QVariantList", "_devices", devicesChanged)
    passkey = _prop("QVariantMap", "_passkey", passkeyChanged)
    pairing = _prop("QVariantMap", "_pairing", pairingChanged)
    learn = _prop("QVariantMap", "_learn", learnChanged)
    remap = _prop("QVariantMap", "_remap", remapChanged)

    # --- button remap (org.faction.Input ListActions / Bindings / StartLearn) ---
    @Slot(str)
    def loadRemap(self, device_id):
        """Build {device, name, rows:[{action,label,buttons}]} for the remap screen."""
        st = {"device": device_id, "name": self._name_of(device_id), "rows": [], "loading": True}
        self._remap = st
        self.remapChanged.emit()
        box = {}

        def have():
            if "cat" in box and "bind" in box:
                self._remap = {"device": device_id, "name": st["name"], "loading": False,
                               "rows": build_remap_rows(box["cat"], box["bind"], self._app_actions())}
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
        self._learn = {"active": True, "action": action, "device": device_id, "code": ""}
        self.learnChanged.emit()
        self.bus.call("Input", "StartLearn", action, device_id or "")

    @Slot()
    def cancelLearn(self):
        self._learn = {"active": False, "action": "", "device": "", "code": ""}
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
                self._learn = {"active": False, "action": args[0], "device": args[1], "code": args[2]}
                self.learnChanged.emit()
                if self._remap.get("device"):
                    self.loadRemap(self._remap["device"])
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
            risk = info.get("risk", "safe") if info.get("risk") in ("safe", "caution", "unsafe") else "safe"
            self._push({"kind": "install", "title": f"Install {info.get('name', 'app')}?",
                        "body": info.get("description", ""), "source": src, "origin": where,
                        "risk": risk, "verified": bool(info.get("verified")),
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
        self.bus.call("Packages", "Install", prompt["source"], cb=started)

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
                self.toast.emit("Installed" if args[1] else "Install failed", args[2] or job["name"],
                                "check" if args[1] else "warning")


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


# --------------------------------------------------------------------------- Updates
class Updates(QObject):
    statusChanged = Signal()
    toast = Signal(str, str, str)

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._status = {}
        self._ready = False
        bus.factionSignal.connect(self._on_signal)

    status = _prop("QVariantMap", "_status", statusChanged)
    ready = _prop(bool, "_ready", statusChanged)

    @Slot()
    def refresh(self):
        def done(res, err):
            self._status = res if isinstance(res, dict) else {"error": err}
            self._ready = bool(self._status.get("os", {}).get("staged")) or self._ready
            self.statusChanged.emit()
        self.bus.call_json("Updater", "Status", cb=done, default=None)

    @Slot()
    def checkNow(self):
        self.bus.call("Updater", "CheckNow", cb=lambda r, e: self.refresh())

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
            self._ready = args[0] == "os" or self._ready
            self.toast.emit("Update ready", f"{args[0].upper()} {args[1]} — applies on restart", "download")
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
    openRequested = Signal()
    toast = Signal(str, str, str)
    quickMenuRequested = Signal()

    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        self._current = "tv"
        self._steam = {"ok": False, "reason": "Checking…"}
        self._game_running = False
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
            self.shell.providers.focus_shell()
            self.quickMenuRequested.emit()

    @Slot()
    def open(self):
        """Raise the shell above Steam/a game (they keep running), then show the tiles."""
        self.refresh(then=lambda: (self.shell.providers.focus_shell(), self.openRequested.emit()))

    @Slot()
    def dismissed(self):
        """Closed without choosing: give focus back to whatever was running."""
        if self._current == "steam" or self._game_running:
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

        def done(err):
            if err:
                self.toast.emit("Couldn't open Steam", err, "warning")
                self.shell.providers.focus_shell()
            else:
                self._current = "steam"
                self._rebuild()
        self.shell.providers.steam_bigpicture(done)


class Shell(QObject):
    toast = Signal(str, str, str)
    navigate = Signal(str)
    showImage = Signal("QVariantMap")
    homeChanged = Signal()
    gamesChanged = Signal()
    settingsChanged = Signal()
    quitRequested = Signal()
    button = Signal(str, str)            # raw gamepad button (passkeys): a b x y lb rb up down left right guide...
    remoteAction = Signal(str, str)      # org.faction.Input.Action passthrough (swipe:*, etc.)

    def __init__(self, bus, tier: str, use_mock: bool, providers, pins_file=None, greeter=False,
                 safe_mode=False, parent=None):
        super().__init__(parent)
        self.bus, self._tier, self._mock = bus, tier, use_mock
        self._greeter, self._safe = greeter, safe_mode
        self.providers = providers
        self.settings = Settings(self)
        self.apps = Apps(bus, tier, pins_file if pins_file is not None else (paths.PINS if paths else None), self)
        self.media = Media(bus, self)
        self.devices = Devices(bus, self)
        self.prompts = Prompts(bus, self)
        self.remote = Remote(bus, self)
        self.updates = Updates(bus, self)
        self.osk = Osk(bus, self)
        self.modes = Modes(self, self)
        from .network import Network
        self.network = Network(bus, use_mock, self)
        for o in (self.media, self.devices, self.prompts, self.remote, self.updates, self.modes):
            o.toast.connect(self.toast)
        self.media.problem.connect(lambda t, b: self.prompts.ask(
            json.dumps({"title": t, "body": b, "icon": "warning", "options": ["Close"]}), lambda _r: None))
        self.network.message.connect(lambda m: self.toast.emit("Network", m, "wifi"))
        self._jf_rows: list = []
        self._games: list = []
        self._home: list = []
        self.apps.pinsChanged.connect(self._build_home)
        self.apps.appsChanged.connect(self._build_home)
        self.media.itemsChanged.connect(self._build_home)
        self.media.volumesChanged.connect(self._build_home)
        self.settings.valuesChanged.connect(self.settingsChanged)
        from .profiles import Profiles, Changelog
        self.profiles = Profiles(bus, greeter, parent=self)
        self.profiles.toast.connect(self.toast)
        self.changelog = Changelog(self.settings, use_mock, parent=self)
        bus.factionSignal.connect(self._on_input)

    gameOverlay = Signal("QVariantList")     # Guide pressed while a game runs -> [{id,label}]

    def _on_input(self, comp, member, args):
        if comp != "Input" or len(args) < 2:
            return
        if member == "Action" and args[0] == "home" and not self._greeter:
            self.providers.game_overlay(lambda acts: acts and self.gameOverlay.emit(acts))
        if member == "Button":
            self.button.emit(args[0], args[1])
        elif member == "Action":
            a = args[0]
            if a in ("mode_switch", "quick_menu") or a.startswith("switch:"):
                self.modes.on_action(a)
                return
            if a.startswith("launch:") and not self._greeter:
                self.launchApp(a.split(":", 1)[1])
            self.remoteAction.emit(a, args[1])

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
        if self._greeter:
            return
        self.apps.refresh()
        self.media.refresh()
        self.devices.refresh()
        self.updates.refresh()
        self.network.start()
        self.refreshLibraries()
        self._build_home()

    @Slot()
    def refreshLibraries(self):
        self.providers.jellyfin_rows(self._got_jf)
        if self._tier == "full":
            self.providers.games(self._got_games, refresh_art=True)

    def _got_jf(self, rows):
        self._jf_rows = rows or []
        self._build_home()

    def _got_games(self, games):
        self._games = games or []
        self.gamesChanged.emit()
        self._build_home()

    def _build_home(self):
        self.devices.app_actions = [{"action": "launch:" + a["id"], "label": "Open " + a.get("name", a["id"])}
                                    for a in self.apps._apps if a.get("id")]
        rows = []
        cont = [r for r in self._jf_rows if "continue" in r.get("id", "").lower()
                or r.get("title", "").lower().startswith("continue")]
        rest = [r for r in self._jf_rows if r not in cont]
        rows += cont
        pinned = self.apps.pinned_items()
        if pinned:
            rows.append({"id": "apps", "title": "Your apps", "style": "app", "items": pinned})
        if self._games:
            rows.append({"id": "games", "title": "Games", "style": "poster", "items": self._games[:20]})
        rows += rest
        recent = [dict(i, color=mock.color_for(i.get("title", "")), action={"type": "media"})
                  for i in self.media._recent]
        if recent:
            label = next((v.get("label") for v in self.media._volumes if v.get("removable")), None)
            rows.append({"id": "usb", "title": f"On {label}" if label else "Recent media",
                         "style": "wide", "items": recent})
        self._home = rows
        self.homeChanged.emit()

    @Slot("QVariantMap")
    def launch(self, item):
        action = item.get("action") or {}
        t = action.get("type")
        if t == "navigate":
            self.navigate.emit(action.get("page", "home"))
        elif t == "app":
            self.launchApp(action["id"], item.get("name", ""))
        elif t == "builtin":
            self._builtin(action.get("id"), item)
        elif t == "jellyfin":
            self.providers.jellyfin_play(action.get("item_id"))
        elif t == "game":
            self.providers.game_launch(item)
        elif t == "media":
            if self.media.open(item) == "image":
                self.showImage.emit(item)
        else:
            log.info("no launcher for %s", item)

    @Slot(str, str)
    def launchApp(self, app_id, name=""):
        """Apps run in this profile's session (docs/USERS.md §4): `faction-pkg run <id>`."""
        if _run(["faction-pkg", "run", app_id]):
            return
        self.bus.call("Packages", "Launch", app_id,
                      cb=lambda ok, err: (err or ok is False) and self.toast.emit(
                          "Couldn't open", name or app_id, "warning"))

    def _builtin(self, bid, item):
        browser = ["faction-browser"] if shutil.which("faction-browser") else ["chromium-browser"]
        cmds = {
            "browser": [browser],
            "youtube": [browser + ["--app=https://www.youtube.com/tv"]],
            "steam": [["steam", "-gamepadui"]],
            "waydroid": [["waydroid", "show-full-ui"]],
        }.get(bid, [])
        for argv in cmds:
            if _run(argv):
                return
        self.toast.emit("Not available", f"{item.get('name', bid)} isn't installed", "warning")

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

    @Slot()
    def plymouthHandoff(self):
        """First frame is up: let plymouth go (keeps its last frame, we crossfade over it)."""
        for argv in (["faction-plymouth-handoff"], ["faction-plymouth-handoff"]):
            if _run(argv):
                return

    @Slot(str)
    def gameAction(self, action_id):
        self.providers.game_action(action_id)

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
    def notify(self, title, body, icon):
        self.toast.emit(title, body, icon)

    def show_osk(self, context):
        self.osk.show_external(context)

    def hide_osk(self):
        self.osk.hide()

    def prompt(self, spec, resolve):
        self.prompts.ask(spec, resolve)

    def switch_to_desktop(self):
        self.switchToDesktop()
