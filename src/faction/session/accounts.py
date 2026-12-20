"""org.faction.Accounts — Xbox-style profiles backed by real Linux users (docs/USERS.md).

Runs as root (inside faction-system). Only group `faction` may call it (D-Bus policy).
"""
from __future__ import annotations

import grp
import json
import logging
import os
import pwd
import re
import subprocess
from pathlib import Path

from dbus_fast.service import ServiceInterface, method, signal as dbus_signal

from faction.common import paths
from . import pin

PROFILE_GROUPS = "faction,input,video,audio,render"
AVATARS = [f"avatar-{i:02d}" for i in range(1, 25)]
SWITCH_FILE = Path("/run/faction/switch-to")
SETUP_DONE = paths.STATE / "setup-done"
AVATAR_DIR_NAME = "avatars"       # <profiles>/avatars/<user>-<hash>.png, readable by the picker
AVATAR_PX = 512
# Where a profile may pick a picture from: its own home (Downloads, Pictures) and USB drives.
AVATAR_SOURCES = (Path("/media"), Path("/run/media"))
NAME_RE = re.compile(r"^[^\x00-\x1f/\\]{1,32}$")
ETC_GROUP, ETC_GSHADOW, LIB_GROUP = Path("/etc/group"), Path("/etc/gshadow"), Path("/usr/lib/group")


def _group_names(path: Path) -> set[str]:
    try:
        return {l.split(":", 1)[0] for l in path.read_text().splitlines() if l and not l.startswith("#")}
    except OSError:
        return set()


def ensure_etc_groups(groups: list[str], etc_group: Path = ETC_GROUP, etc_gshadow: Path = ETC_GSHADOW,
                      lib_group: Path = LIB_GROUP) -> list[str]:
    """Copy groups that live only in /usr/lib/group (nss-altfiles on Fedora Atomic) into /etc.

    useradd -G resolves such groups through NSS but then can't add the member to /etc/group,
    so it fails ("group 'audio' does not exist in /etc/group"). Returns the groups that exist
    afterwards; ones found nowhere are dropped so one missing group can't block a profile.
    """
    have = _group_names(etc_group)
    lib = {}
    try:
        for l in lib_group.read_text().splitlines():
            if l and not l.startswith("#"):
                lib[l.split(":", 1)[0]] = l
    except OSError:
        pass
    shadow = _group_names(etc_gshadow) if etc_gshadow.exists() else None
    out = []
    for g in groups:
        if g not in have:
            if g not in lib:
                try:
                    grp.getgrnam(g)
                except KeyError:
                    continue            # no such group anywhere: skip it
            else:
                f = lib[g].split(":")
                with etc_group.open("a") as fh:
                    fh.write(f"{f[0]}:x:{f[2]}:\n")
                if shadow is not None and g not in shadow:
                    with etc_gshadow.open("a") as fh:
                        fh.write(f"{g}:!::\n")
        out.append(g)
    return out


class Store:
    """Profile cards in /var/lib/faction/profiles/<user>.json + user accounts."""

    def __init__(self, root: Path | None = None, dry_run: bool = False):
        self.root = root or paths.PROFILES
        self.dry_run = dry_run

    def _card(self, user: str) -> Path:
        return self.root / f"{user}.json"

    def list(self) -> list[dict]:
        out = []
        for f in sorted(self.root.glob("*.json")):
            try:
                card = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            user = f.stem
            card.update(user=user, has_pin=pin.has_pin(user, self.root))
            card.setdefault("linked_devices", [])
            out.append(card)
        return out

    def get(self, user: str) -> dict | None:
        return next((p for p in self.list() if p["user"] == user), None)

    def _next_login(self) -> str:
        used = {p["user"] for p in self.list()}
        try:
            used |= {u.pw_name for u in pwd.getpwall()}
        except Exception:
            pass
        i = 1
        while f"p{i}" in used:
            i += 1
        return f"p{i}"

    def _run(self, *cmd: str) -> None:
        if self.dry_run:
            return
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            # Surface the tool's own message (shown on the TV and in the journal).
            msg = (r.stderr or r.stdout).strip() or f"exit status {r.returncode}"
            raise RuntimeError(f"{cmd[0]}: {msg}")

    def create(self, data: dict) -> str:
        name = str(data.get("name", "")).strip()
        if not NAME_RE.match(name):
            raise ValueError("invalid name")
        guest = bool(data.get("guest"))
        user = "guest" if guest else self._next_login()
        if not self.dry_run:
            try:
                pwd.getpwnam(user)
            except KeyError:
                groups = ensure_etc_groups(PROFILE_GROUPS.split(","))
                self._run("useradd", "-m", "-c", name, "-G", ",".join(groups), user)
                self._run("passwd", "-d", user)
        card = {"name": name, "avatar": data.get("avatar") or AVATARS[0],
                "accent": data.get("accent") or "#78c8ff", "guest": guest,
                "pin_when": "always", "linked_devices": [], "auto_signin": True}
        self.root.mkdir(parents=True, exist_ok=True)
        self._card(user).write_text(json.dumps(card, indent=1))
        if data.get("pin"):
            pin.set_pin(user, data["pin"], root=self.root)
        return user

    def update(self, user: str, data: dict) -> None:
        f = self._card(user)
        card = json.loads(f.read_text())
        for k in ("name", "avatar", "accent", "pin_when", "auto_signin"):
            if k in data:
                if k == "name" and not NAME_RE.match(str(data[k])):
                    raise ValueError("invalid name")
                card[k] = data[k]
        f.write_text(json.dumps(card, indent=1))

    def avatar_dir(self) -> Path:
        return self.root / AVATAR_DIR_NAME

    def set_avatar_image(self, user: str, src: str, home: Path | None = None) -> str:
        """Copy a picture the profile chose into the profile store as its avatar.

        Runs as root, so the source must sit in the profile's own home or on a USB drive, and
        it is decoded and re-encoded (square crop, 512 px PNG): only a real image comes out.
        The picker (faction-greeter) can't read homes, which is why it is copied. Returns the
        new avatar value, a file:// URL.
        """
        import hashlib
        from PIL import Image, ImageOps
        card_f = self._card(user)
        card = json.loads(card_f.read_text())
        if src.startswith("file://"):
            src = src[len("file://"):]
        path = Path(src).resolve()
        if home is None:
            home = Path(pwd.getpwnam(user).pw_dir)
        allowed = (home.resolve(), *AVATAR_SOURCES)
        if not any(path.is_relative_to(r) for r in allowed) or not path.is_file():
            raise ValueError("pick a picture from your Downloads, Pictures or a USB drive")
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            im = ImageOps.fit(im.convert("RGBA"), (AVATAR_PX, AVATAR_PX), Image.LANCZOS)
        out_dir = self.avatar_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(out_dir, 0o755)
        digest = hashlib.sha256(im.tobytes()).hexdigest()[:10]
        out = out_dir / f"{user}-{digest}.png"
        im.save(out, "PNG")
        os.chmod(out, 0o644)
        for old in out_dir.glob(f"{user}-*.png"):      # a new name each time refreshes caches
            if old != out:
                old.unlink(missing_ok=True)
        card["avatar"] = out.as_uri()
        card_f.write_text(json.dumps(card, indent=1))
        return card["avatar"]

    def delete(self, user: str) -> None:
        if not self._card(user).exists():
            raise KeyError(user)
        self._run("userdel", "-r", user)
        self._card(user).unlink(missing_ok=True)
        for old in self.avatar_dir().glob(f"{user}-*.png"):
            old.unlink(missing_ok=True)
        pin.clear_pin(user, self.root)

    def link(self, user: str, device_id: str, linked: bool) -> None:
        # A device belongs to at most one profile.
        for p in self.list():
            f = self._card(p["user"])
            card = json.loads(f.read_text())
            devs = [d for d in card.get("linked_devices", []) if d != device_id]
            if linked and p["user"] == user:
                devs.append(device_id)
            card["linked_devices"] = devs
            f.write_text(json.dumps(card, indent=1))

    def profile_for_device(self, device_id: str) -> str | None:
        return next((p["user"] for p in self.list() if device_id in p["linked_devices"]), None)

    def auto_signin_user(self) -> str | None:
        """The profile to sign in without showing the picker, if any (USERS.md §3)."""
        profiles = [p for p in self.list() if not p.get("guest")]
        if len(profiles) == 1 and not profiles[0]["has_pin"] and profiles[0].get("auto_signin", True):
            return profiles[0]["user"]
        return None


def active_tv_user() -> str | None:
    try:
        out = subprocess.run(["loginctl", "list-sessions", "--no-legend", "--json=short"],
                             capture_output=True, text=True, timeout=5).stdout
        for s in json.loads(out or "[]"):
            if s.get("seat") == "seat0" and s.get("user") not in ("faction-greeter", None):
                return s["user"]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


class AccountsInterface(ServiceInterface):
    def __init__(self, store: Store | None = None):
        super().__init__("org.faction.Accounts")
        self.store = store or Store()

    @method()
    def ListProfiles(self) -> "s":
        return json.dumps(self.store.list())

    @method()
    def CreateProfile(self, data: "s") -> "s":
        try:
            user = self.store.create(json.loads(data))
        except Exception:
            logging.exception("CreateProfile failed")
            raise
        self.ProfilesChanged()
        return user

    @method()
    def UpdateProfile(self, user: "s", data: "s"):
        self.store.update(user, json.loads(data))
        self.ProfilesChanged()

    @method()
    def SetAvatarImage(self, user: "s", path: "s") -> "s":
        """Use a picture (path or file:// URL in the profile's home or on USB) as the avatar."""
        avatar = self.store.set_avatar_image(user, path)
        self.ProfilesChanged()
        return avatar

    @method()
    def DeleteProfile(self, user: "s"):
        if user == active_tv_user():
            raise ValueError("cannot delete the signed-in profile")
        self.store.delete(user)
        self.ProfilesChanged()

    @method()
    def SetPin(self, user: "s", passkey: "s"):
        pin.set_pin(user, passkey, root=self.store.root)
        self.ProfilesChanged()

    @method()
    def ClearPin(self, user: "s"):
        pin.clear_pin(user, self.store.root)
        self.ProfilesChanged()

    @method()
    def CheckPin(self, user: "s", passkey: "s") -> "b":
        return pin.check(user, passkey, root=self.store.root)

    @method()
    def LinkDevice(self, user: "s", device_id: "s"):
        self.store.link(user, device_id, True)
        self.ProfilesChanged()

    @method()
    def UnlinkDevice(self, user: "s", device_id: "s"):
        self.store.link(user, device_id, False)
        self.ProfilesChanged()

    @method()
    def ProfileForDevice(self, device_id: "s") -> "s":
        return self.store.profile_for_device(device_id) or ""

    @method()
    def RequestSwitch(self, user: "s"):
        """End the current TV session; the greeter signs `user` in ("" = show picker)."""
        SWITCH_FILE.parent.mkdir(parents=True, exist_ok=True)
        SWITCH_FILE.write_text(user)
        os.chmod(SWITCH_FILE, 0o664)
        try:
            os.chown(SWITCH_FILE, 0, grp.getgrnam("faction").gr_gid)   # greeter clears it
        except (KeyError, PermissionError):
            pass
        self.SwitchRequested(user)          # shell exits cleanly on this
        cur = active_tv_user()
        if cur and cur.isalnum():
            # Fallback if the shell does not exit within 5 s.
            subprocess.Popen(["/usr/bin/bash", "-c", f"sleep 5; loginctl terminate-user {cur}"],
                             start_new_session=True, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)

    @method()
    def ActiveProfile(self) -> "s":
        return active_tv_user() or ""

    @method()
    def SetupState(self) -> "s":
        return json.dumps({"done": SETUP_DONE.exists(), "profiles": len(self.store.list())})

    @method()
    def FinishSetup(self):
        SETUP_DONE.parent.mkdir(parents=True, exist_ok=True)
        SETUP_DONE.touch()

    @dbus_signal()
    def ProfilesChanged(self):
        pass

    @dbus_signal()
    def SwitchRequested(self, user: str) -> "s":
        return user

    @dbus_signal()
    def ActiveChanged(self, user: str) -> "s":
        return user
