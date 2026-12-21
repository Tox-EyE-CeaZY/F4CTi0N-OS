"""faction-mediad core: ties volumes, index, package discovery and the Downloads sorter
together. No D-Bus here; service.py wraps it. Events are delivered via `self.emit`."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import packages
from .downloads import DownloadSorter
from .index import MediaIndex
from .inotify import DirWatcher

log = logging.getLogger("faction.media")

DOWNLOADS_VOLUME = "downloads"
THUMB_MAX_PER_PASS = 300

Emit = Callable[[str, tuple], None]   # (signal name, args)


def video_thumb(src: Path, cache: Path) -> str | None:
    exe = shutil.which("ffmpegthumbnailer") or shutil.which("ffmpeg")
    if not exe:
        return None
    st = src.stat()
    key = hashlib.sha1(f"{src}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()
    out = cache / f"{key}.jpg"
    if out.exists():
        return str(out)
    cache.mkdir(parents=True, exist_ok=True)
    if exe.endswith("ffmpegthumbnailer"):
        cmd = [exe, "-i", str(src), "-o", str(out), "-s", "480", "-t", "15%"]
    else:
        cmd = [exe, "-nostdin", "-v", "quiet", "-ss", "30", "-i", str(src), "-frames:v", "1",
               "-vf", "scale=480:-2", "-y", str(out)]
    try:
        subprocess.run(cmd, timeout=20, check=False, capture_output=True)
        if not out.exists() and not exe.endswith("ffmpegthumbnailer"):  # clip shorter than 30 s
            cmd[cmd.index("-ss") + 1] = "0"
            subprocess.run(cmd, timeout=20, check=False, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return str(out) if out.exists() else None


class MediaCore:
    def __init__(self, db_path: Path, downloads: Path, backends: list, emit: Emit,
                 thumbs_dir: Path | None = None, auto_sort: bool = True, settle: float = 2.0,
                 prober=None, make_thumbs: bool = True):
        self.db_path = db_path
        self.downloads = Path(downloads)
        self.backends = backends
        self.emit = emit
        self.thumbs_dir = thumbs_dir
        self.auto_sort = auto_sort
        self.make_thumbs = make_thumbs
        self.sorter = DownloadSorter(self.downloads, settle=settle)
        self._prober_kw = {} if prober is None else {"prober": prober}
        self.index = MediaIndex(db_path, **self._prober_kw)   # main-thread connection
        self.volumes: dict[str, dict] = {}                     # id -> volume (mounted now)
        self.packages: dict[str, dict] = {}                    # path -> package entry
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mediad-scan")
        self._scan_tasks: dict[str, asyncio.Task] = {}
        self._cancel: set[str] = set()
        self._pending_sort: dict[Path, asyncio.TimerHandle] = {}
        self.watcher: DirWatcher | None = None

    # ---- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        self.sorter.ensure_dirs()
        if self.auto_sort:   # catch up on anything that landed while we were not running
            for src, dest, cat in self.sorter.sort_all():
                self.emit("DownloadSorted", (str(src), str(dest), cat))
        self._add_volume({"id": DOWNLOADS_VOLUME, "label": "Downloads", "mount": str(self.downloads),
                          "size": 0, "removable": False}, announce=False)
        self._refresh_download_packages()
        self.watcher = DirWatcher(self.downloads, self._download_event)
        self.watcher.start()
        for b in self.backends:
            b.on_added = self._add_volume
            b.on_removed = self._remove_volume
            b.on_problem = self._volume_problem
            try:
                await b.start()
            except Exception as e:  # noqa: BLE001 — no UDisks2 must not kill the daemon
                log.warning("volume backend %s unavailable: %s", type(b).__name__, e)

    async def stop(self) -> None:
        if self.watcher:
            self.watcher.stop()
        for h in self._pending_sort.values():
            h.cancel()
        self._cancel.update(self._scan_tasks)
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---- volumes -----------------------------------------------------------
    def _add_volume(self, vol: dict, announce: bool = True) -> None:
        public = {k: vol[k] for k in ("id", "label", "mount", "size", "removable") if k in vol}
        self.volumes[vol["id"]] = public
        self.index.upsert_volume(public)
        if announce:
            self.emit("VolumeAdded", (json.dumps(public),))
            for pkg in packages.scan_dir(Path(public["mount"]), "usb"):
                self._offer(pkg)
        self.rescan(vol["id"])

    def _volume_problem(self, vol: dict, problem: dict) -> None:
        log.warning("volume problem %s: %s", vol.get("label"), problem["kind"])
        self.emit("VolumeProblem", (json.dumps({**problem, "volume_id": vol.get("id"),
                                                 "label": vol.get("label"), "fstype": vol.get("fstype")}),))

    def _remove_volume(self, volume_id: str) -> None:
        vol = self.volumes.pop(volume_id, None)
        if not vol:
            return
        self._cancel.add(volume_id)
        for p in [p for p, pk in self.packages.items() if pk["source"] == "usb"
                  and p.startswith(vol["mount"].rstrip("/") + "/")]:
            del self.packages[p]
        self.emit("VolumeRemoved", (volume_id,))
        # index rows are kept so the drive re-appears instantly next time it's plugged in

    def list_volumes(self) -> list[dict]:
        # removable drives first, the local Downloads library last
        return sorted(self.volumes.values(), key=lambda v: (not v["removable"], v["label"].lower()))

    async def eject(self, volume_id: str) -> bool:
        for b in self.backends:
            if await b.eject(volume_id):
                return True
        return False

    # ---- scanning ----------------------------------------------------------
    def rescan(self, volume_id: str = "") -> None:
        ids = [volume_id] if volume_id else list(self.volumes)
        for vid in ids:
            if vid not in self.volumes:
                continue
            old = self._scan_tasks.get(vid)
            if old and not old.done():
                continue   # already scanning; incremental scan will pick up changes
            self._cancel.discard(vid)
            self._scan_tasks[vid] = asyncio.get_running_loop().create_task(self._scan(vid))

    def _scan_blocking(self, vid: str, root: Path):
        idx = MediaIndex(self.db_path, **self._prober_kw)   # own connection per thread
        try:
            res = idx.scan(vid, root, should_stop=lambda: vid in self._cancel)
            if self.make_thumbs and self.thumbs_dir and vid not in self._cancel:
                self._thumbs(idx, vid, root)
            return res
        finally:
            idx.close()

    def _thumbs(self, idx: MediaIndex, vid: str, root: Path) -> None:
        rows = idx.db.execute(
            "SELECT relpath FROM media WHERE volume_id=? AND kind='video' AND thumb IS NULL LIMIT ?",
            (vid, THUMB_MAX_PER_PASS)).fetchall()
        for r in rows:
            if vid in self._cancel:
                return
            t = video_thumb(root / r["relpath"], self.thumbs_dir)
            if t:
                idx.set_thumb(vid, r["relpath"], t)

    async def _scan(self, vid: str) -> None:
        vol = self.volumes.get(vid)
        if not vol:
            return
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(self.pool, self._scan_blocking, vid, Path(vol["mount"]))
        except Exception as e:  # noqa: BLE001
            log.warning("scan of %s failed: %s", vid, e)
            return
        if vid in self.volumes:
            log.info("scanned %s: %s (+%d -%d) in %.1fs", vid, res.counts, res.added, res.removed, res.seconds)
            self.emit("ScanFinished", (vid, json.dumps(res.counts)))

    def query(self, kind: str, volume_id: str, offset: int, limit: int, search: str = "") -> list[dict]:
        mounts = {v["id"]: v["mount"] for v in self.volumes.values()}
        return self.index.query(kind or "all", volume_id, offset, limit, mounts=mounts, search=search)

    # ---- downloads ---------------------------------------------------------
    def _download_event(self, path: Path) -> None:
        if path.parent != self.downloads:
            return
        loop = asyncio.get_running_loop()
        old = self._pending_sort.pop(path, None)
        if old:
            old.cancel()
        self._pending_sort[path] = loop.call_later(self.sorter.settle + 0.2, self._try_sort, path)

    def _try_sort(self, path: Path) -> None:
        self._pending_sort.pop(path, None)
        if not path.exists():
            return
        if not self.sorter.is_settled(path):
            self._download_event(path)    # still being written; try again later
            return
        if not self.auto_sort:
            pk = packages.package_kind(path)
            if pk:
                self._offer({"path": str(path), "source": "downloads", "kind": pk})
            return
        r = self.sorter.sort_one(path)
        if r:
            self._sorted(path, r[0], r[1])

    def _sorted(self, src: Path, dest: Path, cat: str) -> None:
        self.emit("DownloadSorted", (str(src), str(dest), cat))
        if cat == "Apps":
            pk = packages.package_kind(dest)
            if pk:
                self._offer({"path": str(dest), "source": "downloads", "kind": pk})
        elif cat in ("Videos", "Music", "Images"):
            self.rescan(DOWNLOADS_VOLUME)

    def _refresh_download_packages(self) -> None:
        for pkg in packages.scan_dir(self.downloads / "Apps", "downloads") + \
                packages.scan_dir(self.downloads, "downloads"):
            self._offer(pkg, quiet=True)

    # ---- packages ----------------------------------------------------------
    def _offer(self, pkg: dict, quiet: bool = False) -> None:
        """Record a package; emit PackageFound the first time this daemon sees the path.
        Packages already sitting in Downloads at startup are listed but not re-prompted."""
        new = pkg["path"] not in self.packages
        self.packages[pkg["path"]] = pkg
        if quiet or not new:
            return
        self.emit("PackageFound", (pkg["path"], pkg["source"]))

    def list_packages(self) -> list[dict]:
        alive = {p: pk for p, pk in self.packages.items() if Path(p).exists()}
        self.packages = alive
        return sorted(alive.values(), key=lambda p: (p["source"], p["path"]))
