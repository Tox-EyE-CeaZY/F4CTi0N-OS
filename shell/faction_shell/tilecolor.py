"""Tile color taken from an app icon's edge, so a tile looks like its icon (Pluto TV yellow, Plex black)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Slot
from PySide6.QtGui import QImage


def edge_color(path: str) -> str:
    """Average of the opaque pixels along the icon's outer border, as #rrggbb. "" when unusable."""
    if path.startswith("file://"):
        path = path[7:]
    img = QImage(path)
    if img.isNull():
        return ""
    img = img.scaled(64, 64).convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    ring = 3
    r = g = b = n = 0
    for y in range(h):
        for x in range(w):
            if ring <= x < w - ring and ring <= y < h - ring:
                continue
            p = img.pixelColor(x, y)
            if p.alpha() < 160:
                continue
            r += p.red(); g += p.green(); b += p.blue(); n += 1
    if n < (w * h - (w - 2 * ring) * (h - 2 * ring)) // 3:   # mostly transparent border: no edge color
        return ""
    return "#%02x%02x%02x" % (r // n, g // n, b // n)


class TileColor(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cache: dict[str, str] = {}

    @Slot(str, result=str)
    def edge(self, path: str) -> str:
        if not path or "://" in path and not path.startswith("file://"):
            return ""
        if path not in self._cache:
            self._cache[path] = edge_color(path)
        return self._cache[path]
