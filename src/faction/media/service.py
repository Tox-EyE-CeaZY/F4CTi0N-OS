"""org.faction.Media D-Bus service (docs/IPC.md). Run: python3 -m faction.media"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from pathlib import Path

from dbus_fast.service import ServiceInterface, method, signal as dbus_signal

from ..common import bus as lbus
from ..common import paths, settings
from .core import MediaCore
from .volumes import default_backends

log = logging.getLogger("faction.media")


class MediaInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Media")
        self.core: MediaCore | None = None

    # -- methods (IPC.md) --
    @method()
    def ListVolumes(self) -> "s":
        return json.dumps(self.core.list_volumes())

    @method()
    def Query(self, kind: "s", volume_id: "s", offset: "i", limit: "i") -> "s":
        return json.dumps(self.core.query(kind, volume_id, offset, limit))

    @method()
    def Search(self, term: "s") -> "s":
        term = term.strip()
        return json.dumps(self.core.query("all", "", 0, 100, search=term) if term else [])

    @method()
    def Rescan(self, volume_id: "s"):
        self.core.rescan(volume_id)

    @method()
    def ListPackages(self) -> "s":
        return json.dumps(self.core.list_packages())

    # Extension beyond IPC.md: safe-remove a USB drive from the TV UI.
    @method()
    async def Eject(self, volume_id: "s") -> "b":
        return await self.core.eject(volume_id)

    # -- signals --
    @dbus_signal()
    def VolumeAdded(self, volume_json) -> "s":
        return volume_json

    @dbus_signal()
    def VolumeRemoved(self, volume_id) -> "s":
        return volume_id

    @dbus_signal()
    def VolumeProblem(self, problem_json) -> "s":
        """A drive could not be mounted or opened read-only: {kind, title, body, volume_id, label, fstype}."""
        return problem_json

    @dbus_signal()
    def ScanFinished(self, volume_id, counts_json) -> "ss":
        return [volume_id, counts_json]

    @dbus_signal()
    def PackageFound(self, path, source) -> "ss":
        return [path, source]

    @dbus_signal()
    def DownloadSorted(self, src, dest, category) -> "sss":
        return [src, dest, category]

    def emit(self, name: str, args: tuple) -> None:
        getattr(self, name)(*args)


async def run() -> None:
    logging.basicConfig(level=os.environ.get("FACTION_LOG", "INFO"),
                        format="%(name)s: %(levelname)s %(message)s")
    paths.ensure()
    cfg = settings.load()
    iface = MediaInterface()
    core = MediaCore(
        db_path=paths.MEDIA_DB,
        downloads=paths.DOWNLOADS,
        backends=default_backends(automount=cfg.get("media.automount", True)),
        emit=iface.emit,
        thumbs_dir=Path(os.environ.get("XDG_CACHE_HOME", paths.HOME / ".cache")) / "faction" / "thumbs",
        # Downloads are per profile now (faction.media.profile_downloads); the device daemon skips them.
        auto_sort=False,
    )
    iface.core = core
    await lbus.serve("Media", iface)      # own the name first so the shell can call immediately
    await core.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await core.stop()


def main() -> None:
    asyncio.run(run())
