"""File classification shared by the indexer, package discovery and the Downloads sorter."""
from __future__ import annotations

from pathlib import PurePath

VIDEO = frozenset("""mp4 m4v mkv webm avi mov wmv flv mpg mpeg m2ts mts ts vob ogv 3gp
    divx rmvb asf""".split())
AUDIO = frozenset("""mp3 flac m4a aac ogg oga opus wav wma aiff aif alac ape mka wv
    mid midi dsf""".split())
IMAGE = frozenset("""jpg jpeg png gif webp bmp tif tiff heic heif avif svg raw cr2 nef
    arw dng orf rw2""".split())
# docs/PACKAGE-FORMAT.md: single-file installers + bundles
PACKAGE = frozenset({"faction", "zip", "flatpak", "flatpakref", "apk"})

# Partial downloads written by browsers / tools. Never touched until renamed.
PARTIAL = frozenset({"crdownload", "part", "partial", "download", "tmp", "opdownload", "!ut"})

MEDIA_KINDS = ("video", "audio", "image")


def ext(path: str | PurePath) -> str:
    suffix = PurePath(path).suffix
    return suffix[1:].lower() if suffix else ""


def classify(path: str | PurePath) -> str:
    """Return 'video' | 'audio' | 'image' | 'package' | 'partial' | 'other'."""
    e = ext(path)
    if e in VIDEO:
        return "video"
    if e in AUDIO:
        return "audio"
    if e in IMAGE:
        return "image"
    if e in PACKAGE:
        return "package"
    if e in PARTIAL:
        return "partial"
    return "other"


def is_hidden(name: str) -> bool:
    return name.startswith(".") or name.startswith("~$")


# Directories never worth indexing on removable drives (OS junk, recycle bins, app caches).
SKIP_DIRS = frozenset(n.lower() for n in (
    "$RECYCLE.BIN", "System Volume Information", "RECYCLER", "lost+found",
    ".Trashes", ".Spotlight-V100", ".fseventsd", ".TemporaryItems",
    "node_modules", "__pycache__", ".git", "Android", "LOST.DIR", ".thumbnails",
    "$WINDOWS.~BT", "Windows", "Program Files", "Program Files (x86)", "ProgramData",
))
