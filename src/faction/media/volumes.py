"""Removable volume tracking + automount through UDisks2 (system bus).

UDisks2's default polkit policy lets the active local session mount removable drives
without a password, which is exactly the autologin "tv" user's situation. Mounts land
in /run/media/<user>/<label>.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Callable

log = logging.getLogger("faction.media.volumes")

UD = "org.freedesktop.UDisks2"
UD_PATH = "/org/freedesktop/UDisks2"
IF_BLOCK = UD + ".Block"
IF_FS = UD + ".Filesystem"
IF_DRIVE = UD + ".Drive"
IF_OM = "org.freedesktop.DBus.ObjectManager"
IF_PROPS = "org.freedesktop.DBus.Properties"

OnAdded = Callable[[dict], None]
OnRemoved = Callable[[str], None]


def _v(d: dict, key: str, default=None):
    """Unwrap a dbus-next Variant (or plain value) from a property dict."""
    if not d or key not in d:
        return default
    val = d[key]
    return getattr(val, "value", val)


def _bytes_to_str(b) -> str:
    if isinstance(b, (bytes, bytearray)):
        return bytes(b).rstrip(b"\0").decode(errors="surrogateescape")
    if isinstance(b, list):
        return bytes(b).rstrip(b"\0").decode(errors="surrogateescape")
    return str(b or "")


def mount_points(fs_props: dict) -> list[str]:
    return [_bytes_to_str(m) for m in (_v(fs_props, "MountPoints", []) or []) if m]


def is_candidate(block: dict, fs: dict | None, drive: dict | None) -> bool:
    """A filesystem on a removable/USB drive that UDisks2 does not want hidden."""
    if fs is None or _v(block, "IdUsage") != "filesystem":
        return False
    if _v(block, "HintIgnore", False) or _v(block, "HintSystem", False):
        return False
    if not drive:
        return False
    return bool(_v(drive, "Removable", False) or _v(drive, "MediaRemovable", False)
                or _v(drive, "ConnectionBus", "") in ("usb", "sdio", "ieee1394"))


def volume_info(obj_path: str, block: dict, fs: dict, drive: dict | None) -> dict:
    uuid = _v(block, "IdUUID", "") or ""
    label = _v(block, "IdLabel", "") or ""
    if not label and drive:
        label = " ".join(x for x in (_v(drive, "Vendor", ""), _v(drive, "Model", "")) if x).strip()
    mps = mount_points(fs)
    return {
        "id": uuid or obj_path.rsplit("/", 1)[-1],
        "label": label or "USB Drive",
        "mount": mps[0] if mps else "",
        "size": int(_v(block, "Size", 0) or 0),
        "removable": True,
        "fstype": _v(block, "IdType", ""),
        "object": obj_path,
    }


# The daemon mounts as user "faction", but profiles (the TV users) play the files. Filesystems
# without Unix owners would default to owner-only masks, so ask UDisks2 for world-readable ones.
# All of these options are on UDisks2's default allow lists for these types.
READABLE_OPTS = {t: "dmask=0022,fmask=0133" for t in ("vfat", "exfat", "ntfs", "ntfs3")}


def mount_options(fstype: str) -> str:
    return READABLE_OPTS.get(fstype or "", "")


def mounted_read_only(mount: str) -> bool:
    """True if `mount` is mounted read-only according to /proc/self/mountinfo."""
    try:
        for line in open("/proc/self/mountinfo"):
            f = line.split()
            if len(f) > 5 and f[4] == mount.replace(" ", "\\040"):
                return "ro" in f[5].split(",")
    except OSError:
        pass
    return False


def classify_problem(fstype: str, error: str = "", read_only: bool = False) -> dict | None:
    """Turn a failed/read-only mount into a short, fixable TV message (or None if fine)."""
    err = (error or "").lower()
    ntfs = fstype in ("ntfs", "ntfs3", "ntfs-3g")
    if ntfs and (read_only or any(k in err for k in ("dirty", "hibernat", "unclean", "fast start",
                                                        "unsafe state", "read-only", "wrong fs type"))):
        return {"kind": "ntfs_dirty",
                "title": "This Windows drive can't be written to",
                "body": "Windows left it in a \"fast startup\" or unsafely-removed state. You can still watch "
                        "from it, if it opened read-only. To use it fully, plug it into a Windows PC, "
                        "turn off Fast Startup (or choose Shut down, then Eject) and run a disk check."}
    if read_only:
        return {"kind": "read_only", "title": "Drive opened read-only",
                "body": "This drive can be played from but not written to."}
    if error:
        return {"kind": "mount_failed", "title": "Can't open this drive",
                "body": f"The {fstype or 'unknown'} filesystem could not be mounted."}
    return None


class StaticBackend:
    """Fixed directories treated as volumes (dev boxes, tests, FACTION_MEDIA_ROOTS)."""

    def __init__(self, roots: list[Path], removable: bool = False):
        self.roots = [Path(r) for r in roots]
        self.removable = removable
        self.on_added: OnAdded = lambda v: None
        self.on_removed: OnRemoved = lambda i: None

    async def start(self) -> None:
        for r in self.roots:
            if r.is_dir():
                self.on_added({"id": "dir-" + r.name.lower().replace(" ", "-"), "label": r.name,
                               "mount": str(r), "size": 0, "removable": self.removable})

    async def eject(self, volume_id: str) -> bool:
        return False


class UDisks2Backend:
    def __init__(self, automount: bool = True):
        self.automount = automount
        self.on_added: OnAdded = lambda v: None
        self.on_removed: OnRemoved = lambda i: None
        self.on_problem = lambda v, p: None      # (volume dict, problem dict)
        self.bus = None
        self.objects: dict[str, dict] = {}      # path -> {iface: props}
        self.reported: dict[str, dict] = {}     # obj path -> volume dict (mounted + announced)
        self._mounting: set[str] = set()

    async def start(self) -> None:
        from dbus_fast import BusType
        from dbus_fast.aio import MessageBus

        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        intro = await self.bus.introspect(UD, UD_PATH)
        om = self.bus.get_proxy_object(UD, UD_PATH, intro).get_interface(IF_OM)
        om.on_interfaces_added(self._iface_added)
        om.on_interfaces_removed(self._iface_removed)
        # MountPoints changes (manual mount/unmount from desktop mode etc.)
        self.bus.add_message_handler(self._on_message)
        await self.bus.call(self._match_rule(
            f"type='signal',sender='{UD}',interface='{IF_PROPS}',member='PropertiesChanged',"
            f"arg0='{IF_FS}'"))
        self.objects = {p: dict(ifs) for p, ifs in (await om.call_get_managed_objects()).items()}
        for path in list(self.objects):
            await self._evaluate(path)

    @staticmethod
    def _match_rule(rule: str):
        from dbus_fast import Message
        return Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                       interface="org.freedesktop.DBus", member="AddMatch",
                       signature="s", body=[rule])

    def _on_message(self, msg) -> None:
        if msg.member == "PropertiesChanged" and msg.interface == IF_PROPS and msg.path in self.objects:
            iface, changed, _inv = msg.body
            if iface == IF_FS:
                self.objects[msg.path].setdefault(IF_FS, {}).update(changed)
                asyncio.ensure_future(self._evaluate(msg.path))

    def _iface_added(self, path: str, ifaces: dict) -> None:
        self.objects.setdefault(path, {}).update(ifaces)
        asyncio.ensure_future(self._evaluate(path))

    def _iface_removed(self, path: str, ifaces: list[str]) -> None:
        obj = self.objects.get(path, {})
        for i in ifaces:
            obj.pop(i, None)
        if not obj:
            self.objects.pop(path, None)
        if (IF_FS in ifaces or IF_BLOCK in ifaces) and path in self.reported:
            self.on_removed(self.reported.pop(path)["id"])

    def _drive_for(self, block: dict) -> dict | None:
        dpath = _v(block, "Drive", "/")
        return self.objects.get(dpath, {}).get(IF_DRIVE) if dpath and dpath != "/" else None

    async def _evaluate(self, path: str) -> None:
        obj = self.objects.get(path, {})
        block, fs = obj.get(IF_BLOCK), obj.get(IF_FS)
        if not block or not is_candidate(block, fs, self._drive_for(block)):
            return
        vol = volume_info(path, block, fs, self._drive_for(block))
        if vol["mount"]:
            prev = self.reported.get(path)
            if not prev or prev["mount"] != vol["mount"]:
                self.reported[path] = vol
                vol["read_only"] = mounted_read_only(vol["mount"])
                self.on_added(vol)
                prob = classify_problem(vol["fstype"], "", vol["read_only"])
                if prob:
                    self.on_problem(vol, prob)
            return
        if path in self.reported:            # unmounted (e.g. from desktop mode)
            self.on_removed(self.reported.pop(path)["id"])
            return
        if self.automount and _v(block, "HintAuto", True) and path not in self._mounting:
            await self._mount(path)

    async def _mount(self, path: str) -> None:
        from dbus_fast import Variant
        self._mounting.add(path)
        try:
            intro = await self.bus.introspect(UD, path)
            fs = self.bus.get_proxy_object(UD, path, intro).get_interface(IF_FS)
            opts = {"auth.no_user_interaction": Variant("b", True)}
            extra = mount_options(_v(self.objects.get(path, {}).get(IF_BLOCK, {}), "IdType", ""))
            try:
                mp = await fs.call_mount({**opts, "options": Variant("s", extra)} if extra else opts)
            except Exception as e:  # noqa: BLE001 — an older UDisks2 may refuse the masks
                if not extra or "not allowed" not in str(e).lower():
                    raise
                log.info("mount options refused for %s (%s); mounting with defaults", path, e)
                mp = await fs.call_mount(opts)
            log.info("mounted %s at %s", path, mp)
            # PropertiesChanged(MountPoints) will follow and announce the volume.
        except Exception as e:  # noqa: BLE001 — dbus errors are many; log and move on
            log.warning("automount of %s failed: %s", path, e)
            blk = self.objects.get(path, {}).get(IF_BLOCK, {})
            vol = {"id": _v(blk, "IdUUID", "") or path.rsplit("/", 1)[-1],
                   "label": _v(blk, "IdLabel", "") or "USB Drive", "fstype": _v(blk, "IdType", "")}
            prob = classify_problem(vol["fstype"], str(e) or "mount failed")
            if prob:
                self.on_problem(vol, prob)
        finally:
            self._mounting.discard(path)

    async def eject(self, volume_id: str) -> bool:
        for path, vol in list(self.reported.items()):
            if vol["id"] != volume_id:
                continue
            from dbus_fast import Variant
            try:
                intro = await self.bus.introspect(UD, path)
                fs = self.bus.get_proxy_object(UD, path, intro).get_interface(IF_FS)
                await fs.call_unmount({"auth.no_user_interaction": Variant("b", True)})
                return True
            except Exception as e:  # noqa: BLE001
                log.warning("unmount of %s failed: %s", path, e)
                return False
        return False


def default_backends(automount: bool = True) -> list:
    backs: list = [UDisks2Backend(automount)]
    extra = os.environ.get("FACTION_MEDIA_ROOTS", "")
    if extra:
        backs.append(StaticBackend([Path(p) for p in extra.split(":") if p]))
    return backs
