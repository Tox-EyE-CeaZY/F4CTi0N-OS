"""SQLite media index for removable volumes (and any extra roots).

One row per media file. Rescans are incremental: unchanged files (same size + mtime)
are left alone, vanished files are deleted. Metadata (duration, title) is optional and
filled from ffprobe when it is installed; thumbnails are generated lazily on request.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from . import kinds

SCHEMA = """
CREATE TABLE IF NOT EXISTS volumes (
    id TEXT PRIMARY KEY, label TEXT, mount TEXT, size INTEGER,
    removable INTEGER, last_seen REAL, last_scan REAL
);
CREATE TABLE IF NOT EXISTS media (
    volume_id TEXT NOT NULL, relpath TEXT NOT NULL, kind TEXT NOT NULL,
    title TEXT, size INTEGER, mtime REAL, duration REAL, thumb TEXT,
    PRIMARY KEY (volume_id, relpath)
);
CREATE INDEX IF NOT EXISTS media_kind ON media(volume_id, kind, title);
"""

MAX_DEPTH = 12          # deep enough for Artist/Album/Disc layouts, bounded for weird drives
MAX_FILES = 200_000     # safety cap per volume


@dataclass
class ScanResult:
    volume_id: str
    counts: dict
    added: int
    removed: int
    seconds: float


def walk_media(root: Path, max_depth: int = MAX_DEPTH) -> Iterator[tuple[str, os.stat_result, str]]:
    """Yield (relpath, stat, kind) for media files under root. Skips hidden/system dirs,
    does not follow symlinks (a drive could loop back into /)."""
    stack: list[tuple[Path, int]] = [(root, 0)]
    seen = 0
    while stack:
        d, depth = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                if kinds.is_hidden(e.name):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if depth < max_depth and e.name.lower() not in kinds.SKIP_DIRS:
                            stack.append((Path(e.path), depth + 1))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    k = kinds.classify(e.name)
                    if k not in kinds.MEDIA_KINDS:
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if st.st_size == 0:
                    continue
                seen += 1
                if seen > MAX_FILES:
                    return
                yield os.path.relpath(e.path, root), st, k


def title_from_name(relpath: str) -> str:
    stem = Path(relpath).stem
    return stem.replace("_", " ").replace(".", " ").strip() or stem


def probe(path: Path) -> dict:
    """Best-effort duration/title via ffprobe. Returns {} if unavailable."""
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    try:
        out = subprocess.run(
            [exe, "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
            capture_output=True, timeout=10, check=False,
        ).stdout
        fmt = json.loads(out or b"{}").get("format", {})
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    res: dict = {}
    try:
        res["duration"] = float(fmt["duration"])
    except (KeyError, ValueError, TypeError):
        pass
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    if tags.get("title"):
        res["title"] = tags["title"]
    return res


class MediaIndex:
    def __init__(self, db_path: Path | str, prober: Callable[[Path], dict] | None = probe):
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("casefold", 1, lambda value: (value or "").casefold())
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.prober = prober

    # ---- volumes -----------------------------------------------------------
    def upsert_volume(self, vol: dict) -> None:
        self.db.execute(
            "INSERT INTO volumes(id,label,mount,size,removable,last_seen) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET label=excluded.label, mount=excluded.mount, "
            "size=excluded.size, removable=excluded.removable, last_seen=excluded.last_seen",
            (vol["id"], vol.get("label", ""), vol.get("mount", ""), int(vol.get("size", 0)),
             int(bool(vol.get("removable", True))), time.time()),
        )
        self.db.commit()

    def volume(self, volume_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
        return dict(r) if r else None

    # ---- scanning ----------------------------------------------------------
    def scan(self, volume_id: str, root: Path, should_stop: Callable[[], bool] = lambda: False) -> ScanResult:
        t0 = time.monotonic()
        root = Path(root)
        known = {r["relpath"]: (r["size"], r["mtime"]) for r in self.db.execute(
            "SELECT relpath,size,mtime FROM media WHERE volume_id=?", (volume_id,))}
        present: set[str] = set()
        added = 0
        batch = 0
        for rel, st, kind in walk_media(root):
            if should_stop():
                break
            present.add(rel)
            old = known.get(rel)
            if old and old[0] == st.st_size and abs((old[1] or 0) - st.st_mtime) < 1:
                continue
            meta: dict = {}
            if kind in ("video", "audio") and self.prober:
                meta = self.prober(root / rel)
            self.db.execute(
                "INSERT OR REPLACE INTO media(volume_id,relpath,kind,title,size,mtime,duration,thumb) "
                "VALUES(?,?,?,?,?,?,?,NULL)",
                (volume_id, rel, kind, meta.get("title") or title_from_name(rel),
                 st.st_size, st.st_mtime, meta.get("duration")),
            )
            added += 1
            batch += 1
            if batch >= 500:
                self.db.commit()
                batch = 0
        removed = 0
        if not should_stop():  # only prune on a complete walk
            gone = [rel for rel in known if rel not in present]
            for i in range(0, len(gone), 500):
                chunk = gone[i:i + 500]
                self.db.execute(
                    f"DELETE FROM media WHERE volume_id=? AND relpath IN ({','.join('?' * len(chunk))})",
                    (volume_id, *chunk))
            removed = len(gone)
        self.db.execute("UPDATE volumes SET last_scan=? WHERE id=?", (time.time(), volume_id))
        self.db.commit()
        return ScanResult(volume_id, self.counts(volume_id), added, removed, time.monotonic() - t0)

    def forget_volume(self, volume_id: str) -> None:
        self.db.execute("DELETE FROM media WHERE volume_id=?", (volume_id,))
        self.db.execute("DELETE FROM volumes WHERE id=?", (volume_id,))
        self.db.commit()

    # ---- queries -----------------------------------------------------------
    def counts(self, volume_id: str = "") -> dict:
        q = "SELECT kind, COUNT(*) n FROM media"
        args: tuple = ()
        if volume_id:
            q += " WHERE volume_id=?"
            args = (volume_id,)
        res = {k: 0 for k in kinds.MEDIA_KINDS}
        for r in self.db.execute(q + " GROUP BY kind", args):
            res[r["kind"]] = r["n"]
        return res

    def query(self, kind: str = "all", volume_id: str = "", offset: int = 0, limit: int = 100,
              mounts: dict[str, str] | None = None, search: str = "") -> list[dict]:
        """Return rows shaped per docs/IPC.md. `mounts` maps volume_id -> current mount
        point; rows of volumes that are not mounted are left out (paths would be dead)."""
        where, args = [], []
        if kind and kind != "all":
            where.append("m.kind=?")
            args.append(kind)
        if volume_id:
            where.append("m.volume_id=?")
            args.append(volume_id)
        if search:
            where.append("instr(casefold(m.title), ?) > 0")
            args.append(search.casefold())
        if mounts is not None:
            if not mounts:
                return []
            where.append(f"m.volume_id IN ({','.join('?' * len(mounts))})")
            args.extend(mounts)
        sql = "SELECT m.*, v.mount AS vmount FROM media m JOIN volumes v ON v.id=m.volume_id"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY m.kind, m.title COLLATE NOCASE LIMIT ? OFFSET ?"
        args += [max(1, min(int(limit), 1000)), max(0, int(offset))]
        out = []
        for r in self.db.execute(sql, args):
            mount = (mounts or {}).get(r["volume_id"]) or r["vmount"]
            item = {
                "path": str(Path(mount) / r["relpath"]), "title": r["title"], "kind": r["kind"],
                "size": r["size"], "mtime": r["mtime"], "volume_id": r["volume_id"],
            }
            if r["duration"] is not None:
                item["duration"] = r["duration"]
            if r["thumb"]:
                item["thumb"] = r["thumb"]
            out.append(item)
        return out

    def set_thumb(self, volume_id: str, relpath: str, thumb: str) -> None:
        self.db.execute("UPDATE media SET thumb=? WHERE volume_id=? AND relpath=?",
                        (thumb, volume_id, relpath))
        self.db.commit()

    def close(self) -> None:
        self.db.close()
