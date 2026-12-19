"""Per-profile Downloads sorter (docs/USERS.md §4).

The device-level mediad cannot see profile homes, so each TV session runs this small
service on the session bus as org.faction.Downloads:
  signals DownloadSorted(src, dest, category), PackageFound(path, source="downloads")
Polls ~/Downloads every 2 s (one scandir; cheaper than a watcher on old hardware).
"""
from __future__ import annotations

import asyncio
import hashlib
import signal

from dbus_fast.service import ServiceInterface, signal as dbus_signal

from faction.common import bus as lbus, paths, settings
from .downloads import DownloadSorter
from .packages import package_kind


def claimed_by_browser(*candidates) -> bool:
    """The browser already prompted for this file (browser/README.md: browser-claims)."""
    d = paths.RUNTIME / "browser-claims"
    return any((d / hashlib.sha1(str(c).encode()).hexdigest()).exists() for c in candidates)


class DownloadsInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Downloads")

    @dbus_signal()
    def DownloadSorted(self, src: str, dest: str, category: str) -> "sss":
        return [src, dest, category]

    @dbus_signal()
    def PackageFound(self, path: str, source: str) -> "ss":
        return [path, source]


async def run(interval: float = 2.0) -> None:
    iface = DownloadsInterface()
    await lbus.serve("Downloads", iface)
    sorter = DownloadSorter(paths.DOWNLOADS)
    sorter.ensure_dirs()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    while not stop.is_set():
        if settings.load().get("downloads.auto_sort", True):
            for src, dest, cat in sorter.sort_all():
                iface.DownloadSorted(str(src), str(dest), cat)
                if package_kind(dest) and not claimed_by_browser(src, dest):
                    iface.PackageFound(str(dest), "downloads")
        try:
            await asyncio.wait_for(stop.wait(), interval)
        except asyncio.TimeoutError:
            pass


if __name__ == "__main__":
    asyncio.run(run())
