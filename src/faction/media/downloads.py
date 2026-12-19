"""Auto-sort ~/Downloads into Videos / Music / Images / Files / Apps.

Only files sitting directly in ~/Downloads are moved. Partial downloads
(.crdownload, .part, …) are ignored until the browser renames them; a file must also
be unchanged for `settle` seconds so we never move something still being written.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from . import kinds
from .packages import package_kind

CATEGORY = {"video": "Videos", "audio": "Music", "image": "Images", "package": "Apps"}
CATEGORIES = ("Videos", "Music", "Images", "Files", "Apps")


def category_for(path: Path) -> str | None:
    """Destination folder for a finished download, or None to leave it alone."""
    k = kinds.classify(path)
    if k == "partial":
        return None
    if k == "package":
        # a plain .zip of photos is a file, not an app
        return "Apps" if package_kind(path) else "Files"
    return CATEGORY.get(k, "Files")


def unique_dest(dest_dir: Path, name: str) -> Path:
    dest = dest_dir / name
    if not dest.exists():
        return dest
    stem, suffix = Path(name).stem, Path(name).suffix
    i = 1
    while True:
        cand = dest_dir / f"{stem} ({i}){suffix}"
        if not cand.exists():
            return cand
        i += 1


class DownloadSorter:
    def __init__(self, root: Path, settle: float = 2.0):
        self.root = Path(root)
        self.settle = settle

    def ensure_dirs(self) -> None:
        for c in CATEGORIES:
            (self.root / c).mkdir(parents=True, exist_ok=True)

    def candidates(self) -> list[Path]:
        try:
            entries = list(os.scandir(self.root))
        except OSError:
            return []
        out = []
        for e in entries:
            if kinds.is_hidden(e.name) or e.name in CATEGORIES:
                continue
            try:
                if e.is_file(follow_symlinks=False):
                    out.append(Path(e.path))
            except OSError:
                pass
        return out

    def is_settled(self, path: Path, now: float | None = None) -> bool:
        try:
            st = path.stat()
        except OSError:
            return False
        return ((now or time.time()) - st.st_mtime) >= self.settle

    def sort_one(self, path: Path) -> tuple[Path, str] | None:
        """Move one file. Returns (dest, category) or None if left in place."""
        path = Path(path)
        if path.parent != self.root or not path.is_file() or not self.is_settled(path):
            return None
        cat = category_for(path)
        if not cat:
            return None
        dest_dir = self.root / cat
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = unique_dest(dest_dir, path.name)
        try:
            os.rename(path, dest)          # same filesystem: atomic
        except OSError:
            try:
                shutil.move(str(path), str(dest))
            except OSError:
                return None
        return dest, cat

    def sort_all(self) -> list[tuple[Path, Path, str]]:
        moved = []
        for p in self.candidates():
            r = self.sort_one(p)
            if r:
                moved.append((p, r[0], r[1]))
        return moved
