"""Find installable app packages (docs/PACKAGE-FORMAT.md) at USB roots and in Downloads.

This is discovery only: it decides whether a file is *worth offering* to the user.
Full manifest resolution and install are faction-pkg's job (org.faction.Packages.Inspect).
"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path, PurePosixPath

from . import kinds

SINGLE_FILE = {"faction", "flatpak", "flatpakref", "apk"}
BUNDLE_TARGETS = ("faction.json", ".faction", ".flatpak", ".flatpakref", ".apk")
ZIP_MAX_DEPTH = 3
ZIP_MAX_ENTRIES = 20_000


def zip_contains_app(path: Path) -> str | None:
    """Return the first installable member inside a .zip bundle (depth ≤ 3), else None.
    Reads only the central directory, never extracts."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
    except (OSError, zipfile.BadZipFile, ValueError):
        return None
    if len(names) > ZIP_MAX_ENTRIES:
        return None
    # faction.json wins over nested packages (spec: manifest first, then packages)
    for want_manifest in (True, False):
        for n in names:
            p = PurePosixPath(n)
            if n.endswith("/") or len(p.parts) > ZIP_MAX_DEPTH + 1:
                continue
            if want_manifest and p.name == "faction.json":
                return n
            if not want_manifest and p.name.lower().endswith(BUNDLE_TARGETS[1:]):
                return n
    return None


def package_kind(path: Path) -> str | None:
    """'faction' | 'flatpak' | 'flatpakref' | 'apk' | 'zip' (bundle with an app inside) | None."""
    e = kinds.ext(path)
    if e in SINGLE_FILE:
        return e
    if e == "zip" and zip_contains_app(path):
        return "zip"
    return None


def scan_dir(root: Path, source: str, depth: int = 0) -> list[dict]:
    """Packages directly in `root` (and `depth` levels below). USB roots use depth 0."""
    found: list[dict] = []
    stack = [(Path(root), 0)]
    while stack:
        d, lvl = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if kinds.is_hidden(e.name):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if lvl < depth:
                        stack.append((Path(e.path), lvl + 1))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue
            k = package_kind(Path(e.path))
            if k:
                found.append({"path": e.path, "source": source, "kind": k})
    found.sort(key=lambda p: p["path"])
    return found
