"""Profiles (org.faction.Accounts, system bus), What's new, Safe Mode."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot, Property, QTimer

from . import mock

log = logging.getLogger("faction.shell.profiles")

AVATARS = ["fox", "astronaut", "cat", "robot", "owl", "panda", "dragon", "ghost", "alien", "bear", "frog", "rocket"]
ACCENTS = ["#7c5cff", "#3d7bff", "#25c7a8", "#7ad35b", "#ffb020", "#ff6a3d", "#ff4f8b", "#e5e7eb"]
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_PICTURES = 30
STORE_AVATARS = "/var/lib/faction/profiles/avatars/"


def picture_files(home: Path | None = None, limit: int = MAX_PICTURES) -> list[str]:
    """Pictures this profile could use as its avatar, newest first, as file:// URLs.
    Downloads (and its auto-sorted Images folder) and Pictures, two levels deep."""
    home = home or Path.home()
    found: dict[str, float] = {}
    for root in (home / "Downloads", home / "Pictures"):
        for pattern in ("*", "*/*"):
            try:
                for f in root.glob(pattern):
                    if f.suffix.lower() in IMAGE_EXTS and f.is_file():
                        found[f.as_uri()] = f.stat().st_mtime
            except OSError:
                continue
    return sorted(found, key=found.get, reverse=True)[:limit]


def is_own_picture(avatar) -> bool:
    """A picture from the profile's files that Accounts still has to copy into the store."""
    a = str(avatar or "")
    return a.startswith("file://") and not a.startswith("file://" + STORE_AVATARS)


PASSKEY_TOKENS = ("a", "b", "x", "y", "lb", "rb", "up", "down", "left", "right",
                  "0", "1", "2", "3", "4", "5", "6", "7", "8", "9")
PASSKEY_LEN = 6


def normalize_passkey(tokens) -> str:
    """Normalized sequence stored/checked by faction-pin-check (docs/USERS.md §1)."""
    toks = [str(t).lower() for t in tokens]
    if len(toks) != PASSKEY_LEN or any(t not in PASSKEY_TOKENS for t in toks):
        raise ValueError("passkey must be 6 inputs from " + " ".join(PASSKEY_TOKENS))
    return " ".join(toks)


SETUP_RETRIES = 30            # x 1 s: wait up to 30 s for org.faction.Accounts at boot
SETUP_RETRY_MS = 1000


class Profiles(QObject):
    profilesChanged = Signal()
    activeChanged = Signal()
    whoIsThis = Signal(str, str)          # device_id, device name: unlinked controller connected
    linkOffer = Signal(str, str)          # device_id, device name: first use on picker/setup
    guideSelected = Signal(str)           # user: Guide pressed on a controller linked to user (picker)
    switchOffer = Signal(str)             # user: linked controller of another profile pressed Guide on Home
    created = Signal(str)
    toast = Signal(str, str, str)
    setupChanged = Signal()
    switchRequested = Signal(str)         # TV session must exit cleanly; greeter takes over

    def __init__(self, bus, greeter_mode: bool, current_user: str = "", parent=None):
        super().__init__(parent)
        self.bus, self.greeter_mode = bus, greeter_mode
        self._profiles: list[dict] = []
        self._active = current_user or os.environ.get("USER", "")
        self._known_devices: set[str] | None = None
        self._setup = {"done": True, "profiles": 1, "known": False}
        bus.factionSignal.connect(self._on_signal)
        self._setup_retries = 0
        bus.availabilityChanged.connect(self._on_availability)

    profiles = Property("QVariantList", lambda s: s._profiles, notify=profilesChanged)
    active = Property(str, lambda s: s._active, notify=activeChanged)
    avatars = Property("QVariantList", lambda s: AVATARS, constant=True)
    accents = Property("QVariantList", lambda s: ACCENTS, constant=True)

    @Slot(result="QVariantList")
    def pictures(self):
        """Downloaded pictures for the avatar picker (empty on the picker: it can't read homes)."""
        return [] if self.greeter_mode else picture_files()

    @Property("QVariantMap", notify=activeChanged)
    def me(self):
        return next((p for p in self._profiles if p["user"] == self._active),
                    {"user": self._active, "name": self._active or "Guest", "avatar": "fox", "accent": ACCENTS[0]})

    setup = Property("QVariantMap", lambda s: s._setup, notify=setupChanged)

    def _on_availability(self, comp, up):
        if comp == "Accounts" and up:
            self.refresh()
            if not self._setup.get("known"):
                self.refreshSetup()

    @Slot()
    def refreshSetup(self):
        def done(res, err):
            if isinstance(res, dict):
                self._setup = {**res, "known": True}
                self._setup_retries = 0
            else:
                self._setup = {"done": True, "profiles": len(self._profiles), "known": False}
                # First boot races faction-system: without a retry the greeter shows the
                # empty picker instead of first-time setup (pair a remote first).
                if self._setup_retries < SETUP_RETRIES:
                    self._setup_retries += 1
                    QTimer.singleShot(SETUP_RETRY_MS, self.refreshSetup)
            self.setupChanged.emit()
        self.bus.call_json("Accounts", "SetupState", cb=done, default=None)

    @Slot()
    def finishSetup(self):
        self.bus.call("Accounts", "FinishSetup", cb=lambda r, e: self.refreshSetup())

    @Slot()
    def refresh(self):
        def done(res, err):
            self._profiles = res or []
            self.profilesChanged.emit()
            self.activeChanged.emit()

        def active(user, err):
            if user and not self.greeter_mode:
                self._active = user
                self.activeChanged.emit()
        self.bus.call_json("Accounts", "ListProfiles", cb=done, default=[])
        if not any(p.get("user") == self._active for p in self._profiles):
            self.bus.call("Accounts", "ActiveProfile", cb=active)

    def owner_of(self, device_id: str) -> str:
        return next((p["user"] for p in self._profiles if device_id in p.get("linked_devices", [])), "")

    @Slot("QVariantMap")
    def create(self, spec):
        def done(user, err):
            if err or not user:
                self.toast.emit("Couldn't create profile", err or "", "warning")
                return
            if spec.get("pin_policy"):
                self.update(user, {"pin_policy": spec["pin_policy"]})
            if picture:
                self.setAvatarImage(user, picture)
            self.created.emit(user)
            self.refresh()
        clean = {k: spec[k] for k in ("name", "avatar", "accent", "guest") if k in spec}
        picture = clean.pop("avatar") if is_own_picture(clean.get("avatar")) else None
        if spec.get("passkey"):
            try:
                clean["pin"] = normalize_passkey(spec["passkey"])
            except ValueError as e:
                self.toast.emit("Passkey", str(e), "warning")
        self.bus.call("Accounts", "CreateProfile", json.dumps(clean), cb=done)

    @Slot(str, "QVariantMap")
    def update(self, user, changes):
        changes = dict(changes)
        picture = changes.pop("avatar") if is_own_picture(changes.get("avatar")) else None
        self.bus.call("Accounts", "UpdateProfile", user, json.dumps(changes), cb=lambda r, e: self.refresh())
        if picture:
            self.setAvatarImage(user, picture)

    @Slot(str, str)
    def setAvatarImage(self, user, url):
        """Accounts (root) copies the picture into the profile store so the picker can show it."""
        def done(_r, err):
            if err:
                self.toast.emit("Couldn't use that picture", err, "warning")
            self.refresh()
        self.bus.call("Accounts", "SetAvatarImage", user, url, cb=done)

    @Slot(str)
    def remove(self, user):
        self.bus.call("Accounts", "DeleteProfile", user, cb=lambda r, e: self.refresh())

    @Slot(str, "QVariantList", str)
    def setPasskey(self, user, tokens, policy="always"):
        try:
            seq = normalize_passkey(tokens)
        except ValueError as e:
            self.toast.emit("Passkey", str(e), "warning")
            return
        self.bus.call("Accounts", "SetPin", user, seq, cb=lambda r, e: self.refresh())
        self.update(user, {"pin_policy": policy})

    @Slot(str)
    def clearPasskey(self, user):
        self.bus.call("Accounts", "ClearPin", user, cb=lambda r, e: self.refresh())

    @Slot(str, str)
    def link(self, user, device_id):
        self.bus.call("Accounts", "LinkDevice", user, device_id, cb=lambda r, e: self.refresh())

    @Slot(str, str)
    def unlink(self, user, device_id):
        self.bus.call("Accounts", "UnlinkDevice", user, device_id, cb=lambda r, e: self.refresh())

    @Slot(str)
    def switchTo(self, user):
        """Ask Accounts to switch; the TV session then exits and the greeter takes over.
        Exit as soon as Accounts accepts, rather than only on its broadcast signal, so a
        missed signal can't leave the press doing nothing."""
        def done(_r, err):
            if err:
                self.toast.emit("Couldn't switch profile", err, "warning")
            else:
                self.switchRequested.emit(user)
        self.bus.call("Accounts", "RequestSwitch", user, cb=done)

    def _on_signal(self, comp, member, args):
        if comp == "Accounts":
            if member == "ProfilesChanged":
                self.refresh()
            elif member == "SwitchRequested":
                self.switchRequested.emit(args[0] if args else "")
            elif member == "ActiveChanged" and args:
                self._active = args[0]
                self.activeChanged.emit()
        elif comp == "Input":
            if member == "Action" and len(args) >= 2 and args[0] == "home":
                owner = self.owner_of(args[1])
                if owner and self.greeter_mode:
                    self.guideSelected.emit(owner)
                elif owner and owner != self._active:
                    self.switchOffer.emit(owner)
            elif member == "DevicesChanged" and args:
                try:
                    devs = json.loads(args[0])
                except ValueError:
                    return
                pads = {d["id"]: d.get("name", "") for d in devs if d.get("kind") == "gamepad"}
                if self._known_devices is not None:
                    for did, name in pads.items():
                        if did not in self._known_devices and not self.owner_of(did):
                            (self.linkOffer if self.greeter_mode else self.whoIsThis).emit(did, name)
                self._known_devices = set(pads)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


class Changelog(QObject):
    """What's new (once per profile), staged-update notes (docs/ARCHITECTURE.md §10)."""
    changed = Signal()

    def __init__(self, settings, use_mock: bool, share=Path("/usr/share/faction"),
                 var=Path("/var/lib/faction"), state_dir: Path | None = None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.share, self.var = share, var
        self.state_dir = state_dir or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "faction"
        self._entries = _read_json(share / "changelog.json", None)
        if self._entries is None:
            self._entries = mock.changelog() if use_mock else []
        self._staged = _read_json(var / "staged-changelog.json", [])
        self._mock = use_mock

    entries = Property("QVariantList", lambda s: s._entries, notify=changed)
    staged = Property("QVariantList", lambda s: s._staged, notify=changed)

    @Property(str, notify=changed)
    def current(self):
        return self._entries[0]["version"] if self._entries else ""

    def _seen(self):
        try:
            return (self.state_dir / "seen-version").read_text().strip()
        except OSError:
            return ""

    @Property("QVariantList", notify=changed)
    def unseen(self):
        """Entries newer than this profile's last seen version; [] if disabled or first run."""
        if not self._entries or self.settings.get("updates.show_changelog") is False:
            return []
        seen = self._seen()
        if not seen:
            return [] if not self._mock else self._entries[:1]
        out = []
        for e in self._entries:
            if e.get("version") == seen:
                break
            out.append(e)
        return out

    @Slot()
    def markSeen(self):
        if not self.current:
            return
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            (self.state_dir / "seen-version").write_text(self.current + "\n")
        except OSError as e:
            log.warning("seen-version: %s", e)
        self._mock = False
        self.changed.emit()

    @Slot()
    def reloadStaged(self):
        self._staged = _read_json(self.var / "staged-changelog.json", [])
        self.changed.emit()


def safe_mode_requested(env=None, cmdline=Path("/proc/cmdline"), state_dir: Path | None = None) -> bool:
    env = os.environ if env is None else env
    if env.get("FACTION_SAFE_MODE") == "1":
        return True
    try:
        if "faction.safe=1" in cmdline.read_text().split():
            return True
    except OSError:
        pass
    sd = state_dir or Path(env.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "faction"
    return (sd / "safe-mode").exists()
