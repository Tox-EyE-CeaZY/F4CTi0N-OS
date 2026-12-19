"""Classify files and find the installable thing inside .zip bundles.

Rules (docs/PACKAGE-FORMAT.md): a .zip is searched to depth <= 3 for a
faction.json (an unpacked app), then *.faction, *.flatpak, *.flatpakref, *.apk.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import manifest as mf

SINGLE_FILE = {".faction": "faction", ".flatpak": "flatpak", ".flatpakref": "flatpakref", ".apk": "apk"}
BUNDLE = {".zip": "zip"}
INSTALLABLE_EXT = tuple(SINGLE_FILE) + tuple(BUNDLE)
MAX_DEPTH = 3
MAX_ZIP_ENTRIES = 20000
MAX_UNCOMPRESSED = 4 * 1024**3  # 4 GiB guard against zip bombs


@dataclass
class Candidate:
    kind: str                 # faction-dir | faction | flatpak | flatpakref | apk
    member: str               # path inside the zip ("" = the zip/file itself)
    manifest: mf.Manifest | None = None
    errors: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        d = {"kind": self.kind, "member": self.member}
        if self.manifest:
            d["manifest"] = self.manifest.to_json()
        if self.errors:
            d["errors"] = self.errors
        return d


def kind_of(path: str | Path) -> str | None:
    """'faction' | 'flatpak' | 'flatpakref' | 'apk' | 'zip' | None, by extension (+ magic for zip)."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in SINGLE_FILE:
        return SINGLE_FILE[ext]
    if ext in BUNDLE:
        return "zip"
    return None


def is_installable_name(name: str) -> bool:
    return name.lower().endswith(INSTALLABLE_EXT)


def _depth(member: str) -> int:
    return len(PurePosixPath(member).parts) - 1


def safe_member(name: str) -> bool:
    """Reject absolute paths, '..', backslash tricks and drive letters (zip-slip)."""
    if not name or "\\" in name or name.startswith("/"):
        return False
    parts = PurePosixPath(name).parts
    return bool(parts) and ".." not in parts and ":" not in parts[0]


def check_zip(zf: zipfile.ZipFile) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise ValueError("archive has too many files")
    if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
        raise ValueError("archive is too large when unpacked")
    for i in infos:
        if not safe_member(i.filename):
            raise ValueError(f"unsafe path in archive: {i.filename}")


def read_faction_manifest(zf: zipfile.ZipFile, prefix: str = "") -> mf.Manifest:
    try:
        raw = zf.read(prefix + mf.MANIFEST_NAME)
    except KeyError as e:
        raise mf.ManifestError([f"no {mf.MANIFEST_NAME} at package root"]) from e
    return mf.loads(raw)


def scan_zip(path: str | Path) -> list[Candidate]:
    """Return installable candidates in a .zip bundle, best first."""
    out: list[Candidate] = []
    with zipfile.ZipFile(path) as zf:
        check_zip(zf)
        names = [n for n in zf.namelist() if not n.endswith("/") and "__MACOSX" not in n]
        manifests = sorted((n for n in names if PurePosixPath(n).name == mf.MANIFEST_NAME
                            and _depth(n) <= MAX_DEPTH), key=_depth)
        for n in manifests:
            prefix = n[: -len(mf.MANIFEST_NAME)]
            # skip manifests nested inside another app dir already found
            if any(prefix.startswith(c.member) and c.member != prefix for c in out if c.kind == "faction-dir"):
                continue
            c = Candidate("faction-dir", prefix)
            try:
                c.manifest = read_faction_manifest(zf, prefix)
            except mf.ManifestError as e:
                c.errors = e.errors
            out.append(c)
        for ext in (".faction", ".flatpak", ".flatpakref", ".apk"):
            for n in sorted(names, key=_depth):
                if n.lower().endswith(ext) and _depth(n) <= MAX_DEPTH:
                    c = Candidate(SINGLE_FILE[ext], n)
                    if ext == ".faction":
                        try:
                            with zipfile.ZipFile(io.BytesIO(zf.read(n))) as inner:
                                check_zip(inner)
                                c.manifest = read_faction_manifest(inner)
                        except (zipfile.BadZipFile, ValueError) as e:
                            c.errors = getattr(e, "errors", [str(e)])
                    out.append(c)
    valid = [c for c in out if not c.errors]
    return valid + [c for c in out if c.errors]


def inspect_file(path: str | Path) -> dict:
    """Describe a local file: {kind, candidates:[...], installable, reason?}."""
    p = Path(path)
    k = kind_of(p)
    res: dict = {"path": str(p), "kind": k, "candidates": [], "installable": False}
    if k is None:
        res["reason"] = "not an installable file type"
        return res
    if not p.is_file():
        res["reason"] = "file not found"
        return res
    try:
        if k == "zip":
            cands = scan_zip(p)
        elif k == "faction":
            with zipfile.ZipFile(p) as zf:
                check_zip(zf)
                c = Candidate("faction", "")
                try:
                    c.manifest = read_faction_manifest(zf)
                except mf.ManifestError as e:
                    c.errors = e.errors
            cands = [c]
        else:
            cands = [Candidate(k, "")]
    except (zipfile.BadZipFile, ValueError, OSError) as e:
        res["reason"] = f"cannot read archive: {e}"
        return res
    res["candidates"] = [c.to_json() for c in cands]
    good = [c for c in cands if not c.errors]
    if good:
        res["installable"] = True
        if good[0].manifest:
            res["manifest"] = good[0].manifest.to_json()
    else:
        res["reason"] = (cands[0].errors[0] if cands and cands[0].errors
                         else "no app found inside the archive")
    return res


def find_installables(root: str | Path, max_depth: int = 0) -> list[Path]:
    """List installable files in a directory (USB root: depth 0; Downloads: depth 1)."""
    root = Path(root)
    found: list[Path] = []

    def walk(d: Path, depth: int):
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for e in entries:
            if e.name.startswith("."):
                continue
            if e.is_file() and is_installable_name(e.name):
                if e.suffix.lower() == ".zip" and not _zip_has_app(e):
                    continue
                found.append(e)
            elif e.is_dir() and depth < max_depth:
                walk(e, depth + 1)

    walk(root, 0)
    return found


def _zip_has_app(p: Path) -> bool:
    try:
        return any(not c.errors for c in scan_zip(p))
    except (zipfile.BadZipFile, ValueError, OSError):
        return False
