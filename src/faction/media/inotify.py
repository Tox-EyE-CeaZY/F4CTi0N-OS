"""Minimal asyncio inotify watcher (ctypes, no extra deps). Falls back to polling
when inotify is unavailable (non-Linux test hosts)."""
from __future__ import annotations

import asyncio
import ctypes
import ctypes.util
import os
import struct
from pathlib import Path
from typing import Callable

IN_CLOSE_WRITE = 0x00000008
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_NONBLOCK = 0o4000
IN_CLOEXEC = 0o2000000
_EVENT = struct.Struct("iIII")


class DirWatcher:
    """Calls `callback(Path)` for files closed-after-write or moved into `directory`."""

    def __init__(self, directory: Path, callback: Callable[[Path], None], poll_interval: float = 5.0):
        self.directory = Path(directory)
        self.callback = callback
        self.poll_interval = poll_interval
        self.fd = -1
        self._poll_task: asyncio.Task | None = None

    def start(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
            fd = libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
            if fd < 0:
                raise OSError(ctypes.get_errno(), "inotify_init1")
            wd = libc.inotify_add_watch(fd, str(self.directory).encode(), IN_CLOSE_WRITE | IN_MOVED_TO)
            if wd < 0:
                os.close(fd)
                raise OSError(ctypes.get_errno(), "inotify_add_watch")
            self.fd = fd
            asyncio.get_running_loop().add_reader(fd, self._read)
        except (OSError, AttributeError):
            self._poll_task = asyncio.get_running_loop().create_task(self._poll())

    def _read(self) -> None:
        try:
            buf = os.read(self.fd, 64 * 1024)
        except BlockingIOError:
            return
        off = 0
        while off + _EVENT.size <= len(buf):
            _wd, _mask, _cookie, length = _EVENT.unpack_from(buf, off)
            name = buf[off + _EVENT.size: off + _EVENT.size + length].split(b"\0", 1)[0]
            off += _EVENT.size + length
            if name:
                self.callback(self.directory / os.fsdecode(name))

    async def _poll(self) -> None:
        seen: dict[str, float] = {}
        while True:
            try:
                for e in os.scandir(self.directory):
                    m = e.stat().st_mtime
                    if seen.get(e.name) != m:
                        seen[e.name] = m
                        self.callback(Path(e.path))
            except OSError:
                pass
            await asyncio.sleep(self.poll_interval)

    def stop(self) -> None:
        if self.fd >= 0:
            try:
                asyncio.get_running_loop().remove_reader(self.fd)
            except RuntimeError:
                pass
            os.close(self.fd)
            self.fd = -1
        if self._poll_task:
            self._poll_task.cancel()
