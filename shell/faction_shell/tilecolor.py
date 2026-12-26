"""Tile color taken from an app icon's edge, so a tile looks like its icon (Pluto TV yellow, Plex black)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Slot
from PySide6.QtGui import QImage


def edge_color(path: str) -> str:
    """Average color of the icon's outermost solid pixels, as #rrggbb. "" when there is no clear edge.

    Works for square icons and for round or rounded ones (transparent corners): it measures the
    icon's opaque shape and samples a thin band just inside it. A small logo on a transparent
    background (shape much smaller than the picture) has no edge color.
    """
    if path.startswith("file://"):
        path = path[7:]
    img = QImage(path)
    if img.isNull():
        return ""
    img = img.scaled(64, 64).convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    solid = [[img.pixelColor(x, y).alpha() >= 200 for x in range(w)] for y in range(h)]
    xs = [x for y in range(h) for x in range(w) if solid[y][x]]
    ys = [y for y in range(h) for x in range(w) if solid[y][x]]
    if not xs:
        return ""
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if (x1 - x0 + 1) < w * 0.7 or (y1 - y0 + 1) < h * 0.7:
        return ""
    ring = 3
    r = g = b = n = 0
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if x0 + ring <= x <= x1 - ring and y0 + ring <= y <= y1 - ring:
                continue
            if not solid[y][x]:
                continue
            p = img.pixelColor(x, y)
            r += p.red(); g += p.green(); b += p.blue(); n += 1
    if n < 40:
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
